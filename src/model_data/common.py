"""Shared split, prior-history, feature schema and local-output validation."""
from __future__ import annotations
from pathlib import Path
import hashlib

from src.data_pipeline.ith_audit import literal, one, many

# No identifiers, outcomes or timestamps in feature allowlists.
ITH_FEATURES = {
    "cpv_division": "categorical", "contract_type": "categorical",
    "procedure_code": "categorical", "sector": "categorical",
    "lot_amount_source_units": "numeric", "award_amount_source_units": "numeric",
    "award_year": "numeric", "award_month": "numeric", "publication_to_award_days": "numeric",
    "lot_count": "numeric", "supplier_prior_awards": "numeric",
    "supplier_prior_same_cpv_awards": "numeric", "supplier_identified": "numeric",
}
BPI_FEATURES = {
    "workflow": "categorical", "spend_area": "categorical", "sub_spend_area": "categorical",
    "document_type": "categorical", "item_type": "categorical", "document_category": "categorical",
    "gr_based_invoice": "categorical", "goods_receipt_required": "categorical",
    "receipt_month": "numeric", "order_to_receipt_days": "numeric",
    "prior_goods_receipts": "numeric", "prior_goods_receipt_reversals": "numeric",
    "prior_price_changes": "numeric", "prior_quantity_changes": "numeric",
    "prior_payment_blocks_removed": "numeric",
    "supplier_prior_resolutions": "numeric", "supplier_prior_cancellations": "numeric",
    "supplier_prior_cancel_rate": "numeric", "supplier_identified": "numeric",
}

def clean_cat(expr: str) -> str:
    return f"CASE WHEN {expr} IS NULL OR lower(trim({expr}::VARCHAR)) IN ('','nan','null','none','\\n') THEN NULL ELSE trim({expr}::VARCHAR) END"


def positive_number(expr: str, allow_zero: bool = False) -> str:
    op = ">=" if allow_zero else ">"
    n = f"try_cast({expr} as DOUBLE)"
    return f"CASE WHEN isfinite({n}) AND {n}{op}0 THEN {n} END"


def write_splits(conn, table: str, output: Path, features: dict[str, str], labels: tuple[str, ...],
                 validation_start: str, test_start: str, end_exclusive: str) -> dict:
    """Time split with matured labels, group isolation and reserved supplier holdout.

    table contains one row per candidate, group_key and supplier_key pseudonyms,
    decision_at and label_at. Groups spanning decision partitions or reserved
    suppliers in development periods are excluded, never moved backwards in time.
    """
    if set(features)&set(labels).union({"row_key","group_key","supplier_key","decision_at","label_at","partition"}):
        raise ValueError("Feature allowlist includes labels or metadata")
    invalid=one(conn,f"""SELECT count(*) AS n FROM {table}
        WHERE row_key IS NULL OR group_key IS NULL OR decision_at IS NULL OR label_at IS NULL
           OR {labels[0]} IS NULL OR {labels[0]} NOT IN (0,1)""")["n"]
    if invalid:
        raise ValueError("Candidate dataset contains missing group/decision/label or nonbinary primary outcome")
    conn.execute(f"""
        CREATE TEMP TABLE split_source AS
        SELECT *,
            CASE WHEN decision_at < TIMESTAMP {literal(validation_start)} THEN 'train'
                 WHEN decision_at < TIMESTAMP {literal(test_start)} THEN 'validation'
                 WHEN decision_at < TIMESTAMP {literal(end_exclusive)} THEN 'test'
                 ELSE 'out_of_period' END AS time_partition,
            coalesce(left(sha256(supplier_key),1) IN ('0','1'),false) AS reserved_supplier
        FROM {table}
    """)
    conn.execute(f"""
        CREATE TEMP TABLE split_assignments AS
        WITH groups AS (
            SELECT group_key, count(DISTINCT time_partition) AS partitions,
                   bool_or(reserved_supplier) AS reserve_group
            FROM split_source GROUP BY group_key
        )
        SELECT s.*,
           CASE WHEN g.partitions<>1 THEN 'excluded_group_crosses_boundary'
                WHEN time_partition='out_of_period' THEN 'excluded_out_of_period'
                WHEN label_at>=CASE time_partition
                    WHEN 'train' THEN TIMESTAMP {literal(validation_start)}
                    WHEN 'validation' THEN TIMESTAMP {literal(test_start)}
                    ELSE TIMESTAMP {literal(end_exclusive)} END THEN 'excluded_label_not_mature'
                WHEN label_at<=decision_at THEN 'excluded_label_not_after_decision'
                WHEN time_partition IN ('train','validation') AND g.reserve_group THEN 'excluded_reserved_supplier_group'
                WHEN time_partition='test' AND g.reserve_group AND NOT reserved_supplier THEN 'excluded_mixed_holdout_group'
                WHEN time_partition='test' AND g.reserve_group THEN 'test_unseen_supplier'
                ELSE time_partition END AS partition
        FROM split_source s JOIN groups g USING(group_key)
    """)
    included = "'train','validation','test','test_unseen_supplier'"
    counts = many(conn, f"""SELECT partition,count(*) AS rows,
        count(*) FILTER(WHERE {labels[0]}=1) AS positive,
        count(DISTINCT group_key) AS groups, count(DISTINCT supplier_key) AS suppliers,
        min(decision_at) AS first_decision, max(decision_at) AS last_decision,
        max(label_at) AS last_observed_label
        FROM split_assignments GROUP BY 1 ORDER BY 1""")
    if sum(c["rows"] for c in counts) != one(conn,f"SELECT count(*) AS n FROM {table}")["n"]:
        raise ValueError("Split count mismatch")
    bad_group = one(conn, f"""SELECT count(*) AS n FROM (
        SELECT group_key FROM split_assignments WHERE partition IN ({included})
        GROUP BY group_key HAVING count(DISTINCT partition)>1)""")["n"]
    unseen_overlap = one(conn, """SELECT count(*) AS n FROM (
        SELECT DISTINCT supplier_key FROM split_assignments WHERE partition='test_unseen_supplier'
        INTERSECT SELECT DISTINCT supplier_key FROM split_assignments WHERE partition IN ('train','validation','test'))""")["n"]
    if bad_group or unseen_overlap:
        raise ValueError("Split leakage detected")
    # Metadata segregated from features and labels. No raw source IDs exported.
    projection = ", ".join(["row_key","group_key","supplier_key","decision_at","label_at","partition",*labels,*features])
    target = output / f"{table}.parquet"
    conn.execute(f"""COPY (SELECT {projection} FROM split_assignments WHERE partition IN ({included})
        ORDER BY partition,decision_at,row_key) TO {literal(target)} (FORMAT PARQUET,COMPRESSION ZSTD)""")
    total = one(conn,f"SELECT count(*) AS n, count(DISTINCT row_key) AS keys FROM read_parquet({literal(target)})")
    if total["n"] != total["keys"] or total["n"] != sum(c["rows"] for c in counts if not c["partition"].startswith("excluded_")):
        raise ValueError("Output row uniqueness or count failed")
    stats = []
    for name,kind in features.items():
        stats.append(f"count(*) FILTER(WHERE {name} IS NULL) AS {name}_missing")
        if kind=="numeric":
            stats.append(f"count(*) FILTER(WHERE {name} IS NOT NULL AND NOT isfinite({name}::DOUBLE)) AS {name}_nonfinite")
    missing = many(conn, f"SELECT partition,count(*) AS rows,{','.join(stats)} FROM split_assignments WHERE partition IN ({included}) GROUP BY 1 ORDER BY 1")
    if any(v for row in missing for k,v in row.items() if k.endswith("_nonfinite")):
        raise ValueError("Nonfinite numeric model input")
    category_columns = [name for name in ("cpv_division","workflow","spend_area") if name in features]
    cohort_cols = ",".join(["partition","year(decision_at) AS decision_year",*category_columns])
    cohorts = many(conn,f"""SELECT {cohort_cols},count(*) AS rows,
        count(*) FILTER(WHERE {labels[0]}=1) AS positive
        FROM split_assignments WHERE partition IN ({included})
        GROUP BY ALL ORDER BY ALL""")
    if sum(c["rows"] for c in cohorts) != total["n"]:
        raise ValueError("Output cohort counts do not reconcile")
    # Long-term artifact identity; no entire-file read into memory.
    digest=hashlib.sha256()
    with target.open("rb") as handle:
        for block in iter(lambda:handle.read(1024*1024),b""):
            digest.update(block)
    class_support = {}
    for partition in ("train","validation","test","test_unseen_supplier"):
        row=next((x for x in counts if x["partition"]==partition),{"rows":0,"positive":0})
        class_support[partition]={"rows":row["rows"],"positive":row["positive"],
            "negative":row["rows"]-row["positive"],
            "both_classes":0<row["positive"]<row["rows"]}
    return {"partitions": counts, "feature_missingness": missing, "group_overlap": bad_group,
            "reserved_supplier_overlap": unseen_overlap, "output_rows": total["n"], "file": target.name,
            "file_sha256": digest.hexdigest(), "file_bytes": target.stat().st_size,
            "class_support": class_support, "by_partition_cohort": cohorts, "all_dev_test_partitions_have_both_classes": all(class_support[p]["both_classes"] for p in ("train","validation","test")),
            "features": features, "labels": list(labels),
            "metadata_not_features": ["row_key","group_key","supplier_key","decision_at","label_at","partition"],
            "boundaries": {"validation_start":validation_start,"test_start":test_start,"end_exclusive":end_exclusive},
            "holdout_rule":"SHA-256 first hex digit 0 or 1; group excluded from development if any candidate has reserved supplier; reserved test rows only",
            "limitations":["Label maturity based on recorded event timestamp, not verified data-ingestion time.",
                           "Group/label censoring changes the selected sample; report every exclusion.",
                           "Reserved suppliers are absent from training/validation/standard test, but may have prior observed operational history."]}


def prior_counts(conn, decisions: str, histories: str, output: str, *, category: bool=False) -> None:
    """Strictly prior DATE cumulative features, subtract same group.

    Expected inputs: decision row_key, supplier_key, group_key, decision_at, plus
    category_key if requested; history supplier_key/group_key/history_at,
    history_count and history_positive, category_key. Same-day events excluded.
    ASOF joins operate on daily increments and cannot include later rows.
    """
    cat = ",category_key" if category else ""
    cat_join = " AND d.category_key=h.category_key" if category else ""
    def cumulative(name, groups):
        # Aggregate first so same-day ties are never arbitrarily ordered.
        g = ",".join(groups)
        conn.execute(f"""CREATE TEMP TABLE {name} AS
            WITH daily AS (SELECT {g},history_at::DATE AS day,
              sum(history_count)::BIGINT AS n,sum(history_positive)::BIGINT AS p
              FROM {histories} WHERE supplier_key IS NOT NULL GROUP BY {g},day)
            SELECT {g},day,sum(n) OVER(PARTITION BY {g} ORDER BY day)::BIGINT AS n,
             sum(p) OVER(PARTITION BY {g} ORDER BY day)::BIGINT AS p FROM daily""")
    keys = ["supplier_key"] + (["category_key"] if category else [])
    cumulative(output+"_all", keys)
    cumulative(output+"_group",keys+["group_key"])
    conn.execute(f"""CREATE TEMP TABLE {output} AS
        WITH a AS (SELECT d.row_key,coalesce(h.n,0) AS n,coalesce(h.p,0) AS p
            FROM {decisions} d ASOF LEFT JOIN {output}_all h ON d.supplier_key=h.supplier_key
            {cat_join} AND d.decision_at::DATE>h.day),
        g AS (SELECT d.row_key,coalesce(h.n,0) AS n,coalesce(h.p,0) AS p
            FROM {decisions} d ASOF LEFT JOIN {output}_group h ON d.supplier_key=h.supplier_key
            AND d.group_key=h.group_key {cat_join} AND d.decision_at::DATE>h.day)
        SELECT a.row_key,a.n-g.n AS prior_count,a.p-g.p AS prior_positive
        FROM a JOIN g USING(row_key)""")
    if one(conn,f"SELECT count(*) AS n FROM {output} WHERE prior_count<0 OR prior_positive<0 OR prior_positive>prior_count")["n"]:
        raise ValueError("History subtraction produced incoherent values")
    if one(conn,f"SELECT count(*) AS n,count(DISTINCT row_key) AS k FROM {output}") != {
        "n":one(conn,f"SELECT count(*) AS n FROM {decisions}")["n"],
        "k":one(conn,f"SELECT count(*) AS n FROM {decisions}")["n"]}:
        raise ValueError("History join changed decision row count")

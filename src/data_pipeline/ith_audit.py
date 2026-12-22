"""Composite-key audits and duplicate-safe award coverage; no training labels."""
from __future__ import annotations
from pathlib import Path

# The SQL schema identifies AWARDS by (cig, id_aggiudicazione), not id alone.
AWARD_KEY = ("cig", "id_aggiudicazione")
CHILDREN = ("economic_operator", "contract_start", "contract_end", "variants",
            "suspensions", "testing", "economic_frame")


def ident(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def literal(value: str | Path) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def one(conn, query: str) -> dict:
    cur = conn.execute(query)
    return dict(zip((col[0] for col in cur.description), cur.fetchone()))


def many(conn, query: str) -> list[dict]:
    cur = conn.execute(query)
    keys = [col[0] for col in cur.description]
    return [dict(zip(keys, row)) for row in cur.fetchall()]


def valid_key(keys: tuple[str, ...]) -> str:
    # Do not normalize nonmissing identifiers; keep exact values and leading zeros.
    return " AND ".join(
        f"{ident(k)} IS NOT NULL AND trim({ident(k)}) <> '' "
        f"AND lower(trim({ident(k)})) NOT IN ('null','nan','none','\\n')" for k in keys
    )


def key_groups(table: str, keys: tuple[str, ...]) -> str:
    cols = ", ".join(map(ident, keys))
    return (
        f"SELECT {cols}, count(*) AS n FROM {ident(table)} "
        f"WHERE {valid_key(keys)} GROUP BY {cols}"
    )


def key_audit(conn, table: str, keys: tuple[str, ...]) -> dict:
    counts = one(conn, f"""
        WITH g AS ({key_groups(table, keys)})
        SELECT count(*) AS valid_distinct_keys,
               coalesce(sum(n),0)::BIGINT AS valid_key_rows,
               count(*) FILTER(WHERE n>1) AS duplicate_key_groups,
               coalesce(sum(n-1),0)::BIGINT AS duplicate_key_rows
        FROM g
    """)
    total = conn.execute(f"SELECT count(*) FROM {ident(table)}").fetchone()[0]
    return {"primary_key": list(keys), "rows": total,
            "missing_key_rows": total - counts["valid_key_rows"], **counts}


def relationship_audit(conn, child: str, parent: str, keys: tuple[str, ...]) -> dict:
    cols = ", ".join(map(ident, keys))
    counts = one(conn, f"""
        WITH c AS ({key_groups(child, keys)}),
             p AS ({key_groups(parent, keys)}),
             joined AS (SELECT c.n AS cn, p.n AS pn FROM c FULL OUTER JOIN p USING ({cols}))
        SELECT coalesce(sum(cn) FILTER(WHERE pn IS NOT NULL),0)::BIGINT AS matched_child_rows,
               coalesce(sum(cn) FILTER(WHERE pn IS NULL),0)::BIGINT AS orphan_child_rows,
               coalesce(sum(cn) FILTER(WHERE pn>1),0)::BIGINT AS child_rows_with_duplicate_parent_key,
               count(*) FILTER(WHERE cn IS NULL AND pn IS NOT NULL) AS parent_keys_without_children,
               count(*) FILTER(WHERE cn IS NOT NULL AND pn IS NOT NULL) AS matched_distinct_keys,
               count(*) FILTER(WHERE cn IS NOT NULL AND pn IS NULL) AS orphan_distinct_keys
        FROM joined
    """)
    total = conn.execute(f"SELECT count(*) FROM {ident(child)}").fetchone()[0]
    return {"child": child, "parent": parent, "join_keys": list(keys),
            "child_rows": total,
            "missing_child_key_rows": total-counts["matched_child_rows"]-counts["orphan_child_rows"],
            **counts}


def date_expr(col: str) -> str:
    # Conservative date patterns, no locale-ambiguous US parsing.
    # DuckDB try_strptime handles values outside these formats as NULL.
    return (
        f"try_strptime(trim({col}), ['%Y-%m-%d', '%Y-%m-%d %H:%M:%S', "
        "'%Y-%m-%d %H:%M:%S.%f', '%d/%m/%Y', '%d-%m-%Y'])::DATE"
    )


def value_profile(conn, table: str, columns: tuple[str, ...]) -> dict:
    """Coverage and parse ranges only; never emit actual source identifiers."""
    dates = [c for c in columns if c.casefold().startswith("data_") or c.casefold()=="data"]
    amounts = [c for c in columns if c.casefold().startswith("importo_") or c.casefold() in
               ("somme_a_disposizione","ulteriori_oneri_non_soggetti_ribasso")]
    output = {"dates": [], "amounts": []}
    for cols, kind in ((dates, "dates"), (amounts, "amounts")):
        if not cols:
            continue
        expressions = []
        for i, col in enumerate(cols):
            field = ident(col)
            present = f"{field} IS NOT NULL AND trim({field})<>'' AND lower(trim({field})) NOT IN ('null','nan','none','\\n')"
            value = date_expr(field) if kind == "dates" else f"try_cast({field} AS DOUBLE)"
            valid = f"{value} IS NOT NULL" if kind == "dates" else f"isfinite({value})"
            expressions.extend([
                f"count(*) FILTER(WHERE {present}) AS n{i}",
                f"count(*) FILTER(WHERE {present} AND {valid}) AS parsed{i}",
                f"min({value}) FILTER(WHERE {present} AND {valid}) AS min{i}",
                f"max({value}) FILTER(WHERE {present} AND {valid}) AS max{i}",
            ])
            if kind == "amounts":
                expressions.append(f"count(*) FILTER(WHERE {present} AND {valid} AND {value}<0) AS negative{i}")
        counts = one(conn, f"SELECT {', '.join(expressions)} FROM {ident(table)}")
        for i, col in enumerate(cols):
            entry = {"column": col, "nonmissing": counts[f"n{i}"],
                     "parsed": counts[f"parsed{i}"], "unparsed": counts[f"n{i}"]-counts[f"parsed{i}"],
                     "minimum": counts[f"min{i}"], "maximum": counts[f"max{i}"]}
            if kind == "amounts":
                entry["negative"] = counts[f"negative{i}"]
            output[kind].append(entry)
    return output


def audit_ith(conn, tables: dict, output: Path) -> dict:
    """Audit only documented source keys. Aggregate children before award joining."""
    audits = {name: key_audit(conn, name, schema.primary_key)
              for name, schema in tables.items()}
    required = {"tender_notice", "awards", *CHILDREN}
    if not required <= set(tables):
        return {"join_status": "pending full set of nine source tables", "key_audit": audits}
    if tables["tender_notice"].primary_key != ("cig",) or tables["awards"].primary_key != AWARD_KEY:
        raise ValueError("Unexpected ITH primary-key definition")
    for child in CHILDREN:
        if not set(AWARD_KEY) <= set(tables[child].columns):
            raise ValueError(f"Missing award-join columns in {child}")
    relations = [relationship_audit(conn, "awards", "tender_notice", ("cig",))]
    for child in CHILDREN:
        relations.append(relationship_audit(conn, child, "awards", AWARD_KEY))
    # Each group is exactly one key; duplicate parent rows are excluded from
    # the award spine and counted separately. For start/end duplicates expose
    # no date, because choosing an arbitrary revision would bias outcomes.
    ctes = [
        "a AS (SELECT cig,id_aggiudicazione,max(data_aggiudicazione_definitiva) AS award_date,"
        "max(importo_aggiudicazione) AS award_amount FROM awards "
        f"WHERE {valid_key(AWARD_KEY)} GROUP BY cig,id_aggiudicazione HAVING count(*)=1)",
        "t AS (SELECT cig,max(anno_pubblicazione) AS publication_year,"
        "max(cod_cpv) AS cpv,max(oggetto_principale_contratto) AS contract_type "
        f"FROM tender_notice WHERE {valid_key(('cig',))} GROUP BY cig HAVING count(*)=1)",
        f"s AS (SELECT cig,id_aggiudicazione,count(*) AS n, CASE WHEN count(*)=1 THEN max(data_termine_contrattuale) END AS deadline, "
        f"CASE WHEN count(*)=1 THEN max(data_inizio_effettiva) END AS actual_start "
        f"FROM contract_start WHERE {valid_key(AWARD_KEY)} GROUP BY cig,id_aggiudicazione)",
        f"e AS (SELECT cig,id_aggiudicazione,count(*) AS n,CASE WHEN count(*)=1 THEN max(data_effettiva_ultimazione) END AS actual_end,"
        f"CASE WHEN count(*)=1 THEN max(giorni_proroga) END AS extension_days "
        f"FROM contract_end WHERE {valid_key(AWARD_KEY)} GROUP BY cig,id_aggiudicazione)",
    ]
    children = [name for name in CHILDREN if name not in ("contract_start", "contract_end")]
    for name in children:
        ctes.append(f"{name}_g AS ({key_groups(name, AWARD_KEY)})")
    child_select = ", ".join(f"coalesce({name}_g.n,0) AS {name}_rows" for name in children)
    child_joins = " ".join(f"LEFT JOIN {name}_g ON a.cig={name}_g.cig AND a.id_aggiudicazione={name}_g.id_aggiudicazione" for name in children)
    query = f"""
        WITH {','.join(ctes)}
        SELECT a.cig,a.id_aggiudicazione,
            t.cig IS NOT NULL AS unique_tender_match,
            try_cast(t.publication_year AS INTEGER) AS publication_year,
            CASE WHEN regexp_matches(trim(t.cpv),'^[0-9]{{2}}') THEN left(trim(t.cpv),2) END AS cpv_division,
            {date_expr('a.award_date')} AS award_date,
            try_cast(a.award_amount AS DOUBLE) AS award_amount,
            coalesce(s.n,0) AS start_rows,coalesce(e.n,0) AS end_rows,
            {date_expr('s.deadline')} AS recorded_deadline,
            {date_expr('s.actual_start')} AS actual_start,
            {date_expr('e.actual_end')} AS actual_end,
            try_cast(e.extension_days AS DOUBLE) AS recorded_extension_days,
            {child_select}
        FROM a
        LEFT JOIN t ON a.cig=t.cig
        LEFT JOIN s ON a.cig=s.cig AND a.id_aggiudicazione=s.id_aggiudicazione
        LEFT JOIN e ON a.cig=e.cig AND a.id_aggiudicazione=e.id_aggiudicazione
        {child_joins}
    """
    conn.execute(f"COPY ({query}) TO {literal(output)} (FORMAT PARQUET, COMPRESSION ZSTD)")
    conn.execute(f"CREATE VIEW ith_award_audit AS SELECT * FROM read_parquet({literal(output)})")
    counts = one(conn, """
        SELECT count(*) AS unique_awards,
            count(*) FILTER(WHERE unique_tender_match) AS matched_unique_tender,
            count(*) FILTER(WHERE economic_operator_rows>0) AS observed_supplier_rows,
            count(*) FILTER(WHERE start_rows=1) AS one_start_row,
            count(*) FILTER(WHERE end_rows=1) AS one_end_row,
            count(*) FILTER(WHERE recorded_deadline IS NOT NULL) AS parsed_deadline,
            count(*) FILTER(WHERE actual_end IS NOT NULL) AS parsed_actual_end,
            count(*) FILTER(WHERE actual_start IS NOT NULL AND actual_end<actual_start) AS end_before_start,
            count(*) FILTER(WHERE unique_tender_match AND recorded_deadline IS NOT NULL AND actual_end IS NOT NULL
              AND (actual_start IS NULL OR actual_end>=actual_start)) AS comparable_recorded_dates,
            count(*) FILTER(WHERE unique_tender_match AND recorded_deadline IS NOT NULL AND actual_end>recorded_deadline
              AND (actual_start IS NULL OR actual_end>=actual_start)) AS later_than_recorded_deadline,
            count(*) FILTER(WHERE variants_rows>0) AS observed_variant_rows,
            count(*) FILTER(WHERE suspensions_rows>0) AS observed_suspension_rows,
            count(*) FILTER(WHERE testing_rows>0) AS observed_testing_rows,
            count(*) FILTER(WHERE economic_frame_rows>0) AS observed_economic_frame_rows,
            count(*) FILTER(WHERE award_amount IS NOT NULL AND isfinite(award_amount) AND award_amount>0) AS valid_positive_award_amount
        FROM ith_award_audit
    """)
    expected = audits["awards"]["valid_distinct_keys"] - audits["awards"]["duplicate_key_groups"]
    if counts["unique_awards"] != expected:
        raise ValueError("Award join changed the expected unique-key count")
    cohorts = many(conn, """
        SELECT publication_year, cpv_division, count(*) AS awards,
            count(*) FILTER(WHERE unique_tender_match AND recorded_deadline IS NOT NULL AND actual_end IS NOT NULL
                AND (actual_start IS NULL OR actual_end>=actual_start)) AS comparable_recorded_dates,
            count(*) FILTER(WHERE unique_tender_match AND recorded_deadline IS NOT NULL AND actual_end>recorded_deadline
                AND (actual_start IS NULL OR actual_end>=actual_start)) AS later_than_recorded_deadline,
            count(*) FILTER(WHERE variants_rows>0) AS observed_variant_rows,
            count(*) FILTER(WHERE suspensions_rows>0) AS observed_suspension_rows
        FROM ith_award_audit GROUP BY ALL ORDER BY publication_year,cpv_division
    """)
    return {"join_status": "audited unique award spine (not training-ready)",
            "key_audit": audits, "relationship_audit": relations, "award_coverage": counts,
            "coverage_by_year_cpv": cohorts,
            "audit_limitations": [
                "Exact textual identifiers are used; whitespace and numeric formatting differences are not coerced.",
                "Duplicate award keys are excluded from the spine; duplicate start/end keys supply no dates.",
                "Observed row counts are evidence coverage, not confirmed risk labels. Missing outcome records are not negative outcomes.",
                "Recorded deadline may include revisions/extensions; later-than-recorded-deadline is descriptive, not a validated prediction target.",
                "Economic frame snapshots are not assumed to be final spend, and testing rows alone are not proof of failed quality."
            ]}

"""Disk-backed acquisition and profiling. ITH schema/joins remain validation-gated."""
from __future__ import annotations

import csv
from datetime import datetime, timezone
import json
import shutil
from pathlib import Path
from uuid import uuid4

import duckdb

from .sources import BPI, ITH, digest_file, extract_bpi, fetch, verify
from .ith_schema import parse_schema, detect_delimiter
from .ith_audit import audit_ith, value_profile


BPI_EXPECTED = {"events": 1_595_923, "items": 251_734, "documents": 76_349}
BPI_FIELDS = {
    "eventID ": "event_id",
    "case concept:name": "case_id",
    "case Purchasing Document": "purchase_document",
    "case Item": "item_id",
    "case Company": "company",
    "case Vendor": "vendor",
    "case Document Type": "document_type",
    "case Item Type": "item_type",
    "case Item Category": "workflow",
    "case Spend area text": "spend_area",
    "case Sub spend area text": "sub_spend_area",
    "case Spend classification text": "spend_classification",
    "case Source": "source_system",
    "case Purch. Doc. Category name": "document_category",
    "case GR-Based Inv. Verif.": "gr_based_invoice",
    "case Goods Receipt": "goods_receipt_required",
    "event concept:name": "activity",
    "event Cumulative net worth (EUR)": "cumulative_anonymized_eur",
    "event time:timestamp": "timestamp_raw",
}


def literal(value: str | Path) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str, allow_nan=False) + "\n", encoding="utf-8")


def header(path: Path, delimiter: str = ",") -> list[str]:
    with path.open(encoding="utf-8-sig", newline="") as f:
        cols = next(csv.reader(f, delimiter=delimiter, strict=True))
    if not cols or any(not x.strip() for x in cols) or len(set(x.strip().casefold() for x in cols)) != len(cols):
        raise ValueError(f"Missing or duplicate column names in {path.name}")
    return cols


def csv_sql(path: Path, delimiter: str = ",") -> str:
    # Explicit column count prevents dialect sniffing from treating malformed
    # records as a different schema. Keep all values as strings.
    cols = header(path, delimiter)
    schema = "{" + ", ".join(f"{literal(col.strip())}: 'VARCHAR'" for col in cols) + "}"
    return (
        f"read_csv({literal(path)}, header=true, auto_detect=false, columns={schema}, "
        f"delim={literal(delimiter)}, quote='\"', escape='\"', strict_mode=true, ignore_errors=false, "
        "max_line_size=16777216)"
    )


def validate_records(path: Path, delimiter: str = ",") -> int:
    """Independent logical record count and width check (including quoted newlines)."""
    csv.field_size_limit(16 * 1024 * 1024)
    cols = header(path, delimiter)
    count = 0
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f, delimiter=delimiter, strict=True)
        next(reader)
        for i, row in enumerate(reader, start=2):
            if len(row) != len(cols):
                raise ValueError(f"Malformed CSV record {i} in {path.name}: expected {len(cols)} fields, got {len(row)}")
            count += 1
    return count


def results(conn: duckdb.DuckDBPyConnection, sql: str) -> list[dict]:
    cursor = conn.execute(sql)
    cols = [item[0] for item in cursor.description]
    return [dict(zip(cols, row)) for row in cursor.fetchall()]


def column_profile(conn, relation: str, cols: list[str]) -> list[dict]:
    # One scan for row count and missingness. No raw values or IDs in the report.
    row = conn.execute(
        "SELECT count(*), " + ", ".join(
            f"count(*) FILTER (WHERE {identifier(col)} IS NULL OR trim({identifier(col)}::VARCHAR) = '')"
            for col in cols
        ) + f" FROM {relation}"
    ).fetchone()
    n = row[0]
    return [{"column": col, "rows": n, "missing": missing,
             "missing_pct": round(100 * missing / n, 3) if n else None}
            for col, missing in zip(cols, row[1:])]


def make_connection(run: Path, gb: int, threads: int):
    run.mkdir(parents=True)
    conn = duckdb.connect()
    conn.execute(f"SET memory_limit='{gb}GB'")
    conn.execute(f"SET threads={threads}")
    conn.execute(f"SET temp_directory={literal(run / 'spill')}")
    conn.execute("SET preserve_insertion_order=false")
    return conn


def manifest_entry(path: Path, source) -> dict:
    return {
        "filename": path.name, "source_url": source.url, "bytes": path.stat().st_size,
        "sha256": digest_file(path), "verified_at_utc": now(), "local_file_mtime_utc": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(),
        "checksum_algorithm": source.algorithm, "expected_checksum": source.digest,
    }


def get_source(source, raw: Path, offline: bool) -> Path:
    path = raw / source.filename
    if offline:
        if not path.is_file():
            raise FileNotFoundError(f"Missing {path}")
        verify(path, source)
        return path
    return fetch(source, raw)


def normalize_bpi_encoding(source: Path, output: Path) -> None:
    # Official file has Windows-1252 0x96 en-dashes in text labels.
    # Strict conversion, retain record delimiters, never mutate source.
    with source.open(encoding="cp1252", newline="") as inp, output.open("w", encoding="utf-8", newline="") as out:
        shutil.copyfileobj(inp, out, 1024 * 1024)


def create_bpi_events(conn, csv_path: Path, output: Path):
    cols = header(csv_path)
    absent = sorted(set(BPI_FIELDS) - set(cols))
    if absent:
        raise ValueError(f"BPI schema differs from verified release; missing {absent}")
    projection = ", ".join(
        f"{identifier(original.strip())} AS {identifier(canonical)}"
        for original, canonical in BPI_FIELDS.items()
    )
    conn.execute(f"""
        COPY (
            SELECT *, try_strptime(timestamp_raw, '%d-%m-%Y %H:%M:%S.%f') AS event_timestamp,
                try_cast(cumulative_anonymized_eur AS DOUBLE) AS cumulative_anonymized_eur_value
            FROM (SELECT {projection} FROM {csv_sql(csv_path)})
        ) TO {literal(output)} (FORMAT PARQUET, COMPRESSION ZSTD)
    """)
    conn.execute(f"CREATE VIEW bpi_events AS SELECT * FROM read_parquet({literal(output)})")
    return cols


def create_bpi_items(conn, output: Path):
    # No forced matching or fabricated due dates. Tied timestamps are not ordered.
    conn.execute(f"""
        COPY (
            SELECT case_id,
                min(purchase_document) FILTER(WHERE activity='Create Purchase Order Item') AS purchase_document,
                min(item_id) FILTER(WHERE activity='Create Purchase Order Item') AS item_id,
                min(company) FILTER(WHERE activity='Create Purchase Order Item') AS company,
                min(vendor) FILTER(WHERE activity='Create Purchase Order Item') AS vendor,
                min(workflow) FILTER(WHERE activity='Create Purchase Order Item') AS workflow,
                min(spend_area) FILTER(WHERE activity='Create Purchase Order Item') AS spend_area,
                min(gr_based_invoice) FILTER(WHERE activity='Create Purchase Order Item') AS gr_based_invoice,
                min(goods_receipt_required) FILTER(WHERE activity='Create Purchase Order Item') AS goods_receipt_required,
                count(*) AS event_count,
                count(DISTINCT purchase_document) AS distinct_documents,
                count(DISTINCT item_id) AS distinct_item_ids,
                count(DISTINCT company) AS distinct_companies,
                count(DISTINCT vendor) AS distinct_vendors,
                count(DISTINCT workflow) AS distinct_workflows,
                count(DISTINCT spend_area) AS distinct_spend_areas,
                count(DISTINCT gr_based_invoice) AS distinct_gr_based_flags,
                count(DISTINCT goods_receipt_required) AS distinct_goods_receipt_flags,
                count(*) FILTER(WHERE event_timestamp IS NULL) AS invalid_timestamps,
                count(*) FILTER(WHERE event_timestamp < TIMESTAMP '2018-01-01') AS pre_2018_events,
                min(event_timestamp) AS first_event,
                max(event_timestamp) AS last_event,
                min(event_timestamp) FILTER(WHERE activity='Create Purchase Order Item') AS created_at,
                count(*) FILTER(WHERE activity='Create Purchase Order Item') AS creation_count,
                min(event_timestamp) FILTER(WHERE activity='Record Goods Receipt') AS first_gr,
                min(event_timestamp) FILTER(WHERE activity='Record Invoice Receipt') AS first_ir,
                min(event_timestamp) FILTER(WHERE activity='Clear Invoice') AS first_clear,
                count(*) FILTER(WHERE activity='Record Goods Receipt') AS goods_receipts,
                count(*) FILTER(WHERE activity='Record Invoice Receipt') AS invoice_receipts,
                count(*) FILTER(WHERE activity='Clear Invoice') AS clear_invoices,
                count(*) FILTER(WHERE activity='Cancel Goods Receipt') AS cancelled_goods_receipts,
                count(*) FILTER(WHERE activity IN ('Cancel Invoice Receipt','Cancel Subsequent Invoice')) AS cancelled_invoices,
                count(*) FILTER(WHERE activity='Delete Purchase Order Item') AS item_deletions
            FROM bpi_events
            WHERE case_id IS NOT NULL AND trim(case_id) <> ''
            GROUP BY case_id
        ) TO {literal(output)} (FORMAT PARQUET, COMPRESSION ZSTD)
    """)
    conn.execute(f"CREATE VIEW bpi_items AS SELECT * FROM read_parquet({literal(output)})")


def create_bpi_documents(conn, output: Path):
    conn.execute(f"""
        COPY (
            SELECT purchase_document, count(*) AS item_count, sum(event_count) AS event_count,
                min(created_at) AS first_item_creation, max(last_event) AS last_event,
                count(*) FILTER(WHERE cancelled_invoices>0) AS invoice_cancellation_items,
                count(*) FILTER(WHERE cancelled_goods_receipts>0) AS goods_receipt_reversal_items,
                count(*) FILTER(WHERE pre_2018_events>0) AS items_needing_date_review
            FROM bpi_items
            WHERE purchase_document IS NOT NULL
            GROUP BY purchase_document
        ) TO {literal(output)} (FORMAT PARQUET, COMPRESSION ZSTD)
    """)
    conn.execute(f"CREATE VIEW bpi_documents AS SELECT * FROM read_parquet({literal(output)})")


def bpi_report(conn) -> dict:
    totals = results(conn, """
        SELECT count(*) AS events, count(DISTINCT case_id) AS items,
            count(DISTINCT purchase_document) AS documents,
            count(DISTINCT activity) AS activity_types,
            count(*) FILTER(WHERE case_id IS NULL OR trim(case_id)='') AS missing_case_id,
            count(*) FILTER(WHERE event_id IS NULL OR trim(event_id)='') AS missing_event_id,
            count(event_id)-count(DISTINCT event_id) AS duplicate_event_ids,
            count(*) FILTER(WHERE event_timestamp IS NULL) AS unparsable_timestamps,
            count(*) FILTER(WHERE event_timestamp < TIMESTAMP '2018-01-01') AS before_2018,
            count(*) FILTER(WHERE cumulative_anonymized_eur IS NOT NULL AND cumulative_anonymized_eur_value IS NULL) AS invalid_amounts,
            count(*) FILTER(WHERE cumulative_anonymized_eur_value < 0) AS negative_amounts,
            min(event_timestamp) AS earliest_timestamp, max(event_timestamp) AS latest_timestamp
        FROM bpi_events
    """)[0]
    if any(totals[k] != v for k, v in BPI_EXPECTED.items()):
        raise ValueError(f"BPI published totals differ: {totals}")
    item_total = conn.execute("SELECT count(*) FROM bpi_items").fetchone()[0]
    if item_total != totals["items"]:
        raise ValueError("Item aggregation count does not reconcile")
    document_totals = results(conn, "SELECT count(*) AS documents, sum(item_count) AS items, sum(event_count) AS events FROM bpi_documents")[0]
    if any(document_totals[k] != totals[k] for k in BPI_EXPECTED):
        raise ValueError(f"Document aggregation does not reconcile: {document_totals}")
    consistency = results(conn, """
        SELECT count(*) AS items,
            count(*) FILTER(WHERE distinct_documents<>1 OR distinct_item_ids<>1 OR distinct_companies<>1
                OR distinct_vendors<>1 OR distinct_workflows<>1 OR distinct_spend_areas<>1
                OR distinct_gr_based_flags<>1 OR distinct_goods_receipt_flags<>1) AS inconsistent_case_attributes,
            count(*) FILTER(WHERE creation_count<>1 OR created_at IS NULL) AS missing_or_ambiguous_creation,
            count(*) FILTER(WHERE pre_2018_events>0) AS items_with_pre_2018_events,
            count(*) FILTER(WHERE first_event<created_at) AS item_with_events_before_creation,
            count(*) FILTER(WHERE first_gr<created_at OR first_ir<created_at OR first_clear<created_at) AS receipt_or_clear_before_creation,
            count(*) FILTER(WHERE goods_receipts>1) AS multiple_goods_receipts,
            count(*) FILTER(WHERE invoice_receipts>1) AS multiple_invoice_receipts,
            count(*) FILTER(WHERE cancelled_goods_receipts>0) AS goods_receipt_reversal_cases,
            count(*) FILTER(WHERE cancelled_invoices>0) AS explicit_invoice_cancellation_cases,
            count(*) FILTER(WHERE item_deletions>0) AS item_deletion_cases,
            count(*) FILTER(WHERE invoice_receipts>0 AND clear_invoices=0) AS receipt_without_observed_clear
        FROM bpi_items
    """)[0]
    cohorts = results(conn, """
        SELECT year(created_at) AS creation_year, workflow, spend_area,
            count(*) AS items,
            count(*) FILTER(WHERE cancelled_invoices>0) AS invoice_cancellation_cases,
            count(*) FILTER(WHERE cancelled_goods_receipts>0) AS goods_receipt_reversal_cases,
            count(*) FILTER(WHERE goods_receipts>1) AS multiple_goods_receipt_cases,
            count(*) FILTER(WHERE invoice_receipts>0 AND clear_invoices=0) AS invoice_without_observed_clear,
            count(*) FILTER(WHERE first_ir<first_gr) AS first_invoice_before_first_goods_receipt,
            count(*) FILTER(WHERE first_ir=first_gr) AS invoice_goods_receipt_timestamp_ties
        FROM bpi_items GROUP BY ALL ORDER BY creation_year, workflow, spend_area
    """)
    # Compare observed flags and category rather than classifying all invoices before GR as deviations.
    workflows = results(conn, """
        SELECT workflow, gr_based_invoice, goods_receipt_required, count(*) AS items,
            count(*) FILTER(WHERE first_ir<first_gr) AS first_invoice_before_first_gr,
            count(*) FILTER(WHERE first_clear<first_gr) AS first_clear_before_first_gr,
            count(*) FILTER(WHERE invoice_receipts>0 AND goods_receipts=0) AS invoice_with_no_observed_gr
        FROM bpi_items GROUP BY ALL ORDER BY items DESC
    """)
    return {
        "published_expected_counts": BPI_EXPECTED, "observed": totals,
        "document_aggregation": document_totals, "case_quality": consistency, "workflow_audit": workflows,
        "by_year_workflow_spend_area": cohorts,
        "activity_counts": results(conn, "SELECT activity, count(*) AS events FROM bpi_events GROUP BY 1 ORDER BY 2 DESC"),
        "columns": column_profile(conn, "bpi_events", list(BPI_FIELDS.values())),
        "limitations": [
            "Cumulative net worth has anonymized scaling; not actual paid amounts. No invoice-to-receipt monetary reconciliation attempted.",
            "Invoice before GR is permitted in some workflows. Repeated receipts are not necessarily errors.",
            "A missing clear event is incomplete observation, not confirmed nonpayment. Tied event timestamps have no established ordering.",
            "Workflow and spend cohorts use creation-event attributes; flagged case attribute variation needs review. Pre-creation events can include legitimate requisitions.",
            "Case-level counts are descriptive candidate outcomes, not labeled training examples; censoring, decision time and exclusions belong to Phase 3.",
            "No contractual delivery deadline is supplied. Do not call these procurement shipment delays.",
            "Derived events remove vendor name and user/resource identifiers. Anonymized case/vendor IDs retained only for local audit and future grouping.",
            "These results represent the source company only, not all private-sector procurement."
        ],
    }


def run_bpi(root: Path, offline: bool, gb: int, threads: int) -> Path:
    raw = root / "data" / "raw" / "bpi"
    archive = get_source(BPI, raw, offline)
    csv_path = extract_bpi(archive, raw / "BPI_Challenge_2019.csv")
    run = root / "data" / "processed" / "bpi" / uuid4().hex[:12]
    print(f"Converting official BPI CSV into Parquet: {run}", flush=True)
    conn = make_connection(run, gb, threads)
    try:
        normalized = run / "normalized_bpi.csv"
        normalize_bpi_encoding(csv_path, normalized)
        record_count = validate_records(normalized)
        fields = create_bpi_events(conn, normalized, run / "events.parquet")
        normalized.unlink()
        create_bpi_items(conn, run / "items.parquet")
        create_bpi_documents(conn, run / "documents.parquet")
        report = bpi_report(conn)
        if record_count != report["observed"]["events"]:
            raise ValueError("BPI independent CSV count does not reconcile")
        report |= {"independent_csv_records": record_count, "malformed_csv_records": 0}
        report |= {"dataset": "BPI Challenge 2019", "release": "official 2019 challenge CSV",
                   "doi": "10.4121/uuid:d06aff4b-79f0-45e6-8ec8-e19730c248f1",
                   "license": "CC BY 4.0", "processed_at_utc": now(),
                   "source": manifest_entry(archive, BPI), "extracted_csv_sha256": digest_file(csv_path),
                   "raw_column_names": fields, "source_encoding": "Windows-1252", "memory_limit_gb": gb, "threads": threads}
        write_json(run / "report.json", report)
    finally:
        conn.close()
    print("BPI profile complete:", run / "report.json", flush=True)
    print(json.dumps(report["observed"], indent=2, default=str), flush=True)
    return run


def run_ith(root: Path, offline: bool, gb: int, threads: int) -> Path:
    raw = root / "data" / "raw" / "ith"
    raw.mkdir(parents=True, exist_ok=True)
    paths = [(source, get_source(source, raw, offline)) for source in ITH]
    run = root / "data" / "processed" / "ith" / uuid4().hex[:12]
    conn = make_connection(run, gb, threads)
    profiles = {}
    tables = {}
    try:
        schema_path = next((path for _, path in paths if path.name == "ITH_db_catalogue.sql"), None)
        if schema_path is None:
            raise ValueError("Verified ITH SQL catalogue is required")
        schemas = parse_schema(schema_path)
        for source, path in paths:
            print(f"Profiling {path.name}", flush=True)
            if path.suffix.lower() != ".csv":
                continue
            schema = schemas.get(path.stem.upper())
            if schema is None:
                raise ValueError(f"No verified catalogue schema for {path.name}")
            delimiter = detect_delimiter(path, schema.columns)
            print(f"  Validated header: {len(schema.columns)} columns, delimiter {delimiter!r}", flush=True)
            cols = header(path, delimiter)
            record_count = validate_records(path, delimiter)
            # Restricted-to-local staging: retain original textual values for schema
            # inspection. Do not share Parquet or raw records; minimize later join output.
            output = run / (path.stem.lower() + ".parquet")
            conn.execute(f"COPY (SELECT * FROM {csv_sql(path, delimiter)}) TO {literal(output)} (FORMAT PARQUET, COMPRESSION ZSTD)")
            relation = f"read_parquet({literal(output)})"
            profiles[path.stem] = {"columns": column_profile(conn, relation, [col.strip() for col in cols])}
            profiles[path.stem]["rows"] = profiles[path.stem]["columns"][0]["rows"]
            if profiles[path.stem]["rows"] != record_count:
                raise ValueError(f"CSV count mismatch for {path.name}")
            profiles[path.stem]["independent_csv_records"] = record_count
            profiles[path.stem]["malformed_csv_records"] = 0
            profiles[path.stem]["delimiter"] = delimiter
            profiles[path.stem]["catalogue_primary_key"] = list(schema.primary_key)
            # Canonical names are taken from the catalogue, with actual CSV header case preserved by DuckDB lookup.
            view = path.stem.lower()
            conn.execute(f"CREATE VIEW {identifier(view)} AS SELECT * FROM {relation}")
            tables[view] = schema
            profiles[path.stem]["value_profile"] = value_profile(conn, view, schema.columns)
        print("Auditing relational keys and award coverage", flush=True)
        relational = audit_ith(conn, tables, run / "award_audit.parquet")
        report = {"dataset": "Italian Tender Hub", "release": "Zenodo v1", "doi": "10.5281/zenodo.12179651",
                  "license": "CC BY 4.0", "processed_at_utc": now(), "memory_limit_gb": gb, "threads": threads,
                  "files": [manifest_entry(path, source) for source, path in paths],
                  "tables": profiles, **relational,
                  "limitations": ["Initial nine outcome-relevant CSV tables, not all 22 tables.",
                                  "Local staging contains source fields including potentially identifying values; do not redistribute.",
                                  "The audit checks candidate relationships and outcome coverage only; actual label semantics and prediction time remain unverified."]}
        write_json(run / "report.json", report)
    finally:
        conn.close()
    print("ITH initial schema profile complete:", run / "report.json", flush=True)
    return run

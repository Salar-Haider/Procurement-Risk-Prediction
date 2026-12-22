"""Small deterministic data pipeline fixtures; not model or real-data outcomes."""
import csv
import hashlib
import json
from pathlib import Path

import duckdb
import pytest

from src.data_pipeline import pipeline
from src.data_pipeline.sources import Source, digest_file, verify, fetch


def test_digest_and_verified_existing(tmp_path):
    path = tmp_path / "x.csv"
    path.write_bytes(b"cig\n001\n")
    src = Source(path.name, "https://example.invalid/x.csv", hashlib.sha256(path.read_bytes()).hexdigest())
    assert fetch(src, tmp_path) == path
    assert digest_file(path) == src.digest


def test_bad_checksum_refuses_to_replace(tmp_path):
    path = tmp_path / "x.csv"
    path.write_bytes(b"bad")
    src = Source(path.name, "https://example.invalid/x.csv", "0" * 64)
    with pytest.raises(ValueError, match="Checksum mismatch"):
        fetch(src, tmp_path)
    assert path.read_bytes() == b"bad"


def test_offline_missing(tmp_path):
    with pytest.raises(FileNotFoundError):
        pipeline.get_source(Source("x.csv", "https://example.invalid", "0" * 64), tmp_path, True)


def test_encoding_conversion(tmp_path):
    source, output = tmp_path / "raw.csv", tmp_path / "utf8.csv"
    source.write_bytes(b"header\r\nA\x96B\r\n")
    pipeline.normalize_bpi_encoding(source, output)
    assert output.read_bytes() == "header\r\nA–B\r\n".encode()
    assert b"\x96" in source.read_bytes()


def test_header_rejects_duplicate_trimmed_names(tmp_path):
    p = tmp_path / "bad.csv"
    p.write_text("ID, ID \n1,2\n")
    with pytest.raises(ValueError, match="duplicate"):
        pipeline.header(p)


def test_sql_literal_and_identifier():
    assert pipeline.literal("a'b") == "'a''b'"
    assert pipeline.identifier('a"b') == '"a""b"'


def test_ith_offline_profile_fixture(tmp_path, monkeypatch):
    raw = tmp_path / "data/raw/ith"
    raw.mkdir(parents=True)
    sample = raw / "TENDER_NOTICE.csv"
    sample.write_text('cig,description\n001,"goods, services"\n002,\n', encoding="utf-8")
    source = Source(sample.name, "https://example.invalid", digest_file(sample))
    ddl = raw / "ITH_db_catalogue.sql"
    ddl.write_text("""CREATE TABLE bando (
  `cig` VARCHAR(255) NOT NULL,
  `description` VARCHAR(255),
  PRIMARY KEY (`cig`)
);
RENAME TABLE bando TO TENDER_NOTICE;
""", encoding="utf-8")
    ddl_source = Source(ddl.name, "https://example.invalid", digest_file(ddl))
    monkeypatch.setattr(pipeline, "ITH", (source, ddl_source))
    run = pipeline.run_ith(tmp_path, True, 1, 1)
    report = json.loads((run / "report.json").read_text())
    assert report["tables"]["TENDER_NOTICE"]["rows"] == 2
    assert report["tables"]["TENDER_NOTICE"]["columns"][1]["missing"] == 1
    assert report["join_status"].startswith("pending")
    with duckdb.connect() as conn:
        assert conn.execute("select cig from read_parquet(?) order by cig", [str(run / "tender_notice.parquet")]).fetchall() == [("001",), ("002",)]


def test_malformed_csv_fails(tmp_path):
    p = tmp_path / "bad.csv"
    p.write_text("a,b\nx,y\nz,y,w\n")
    with duckdb.connect() as conn:
        with pytest.raises(duckdb.Error):
            conn.execute("SELECT * FROM " + pipeline.csv_sql(p)).fetchall()


def test_bpi_creation_attributes_reversals_and_document_aggregation(tmp_path, monkeypatch):
    p = tmp_path / "bpi.csv"
    template = {k: "X" for k in pipeline.BPI_FIELDS}
    template.update({
        "case Purchasing Document": "0001", "case Item": "0010",
        "case concept:name": "0001_0010", "case Item Category": "3-way match, invoice before GR",
        "case Spend area text": "A", "case GR-Based Inv. Verif.": "false",
        "case Goods Receipt": "true", "event Cumulative net worth (EUR)": "10",
    })
    activities = [
        ("Create Purchase Order Item", "01-01-2018 09:00:00.000", "A"),
        ("Record Invoice Receipt", "01-01-2018 10:00:00.000", "B"),
        ("Record Goods Receipt", "01-01-2018 11:00:00.000", "B"),
        ("Cancel Invoice Receipt", "01-01-2018 12:00:00.000", "B"),
    ]
    with p.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(pipeline.BPI_FIELDS))
        writer.writeheader()
        for i, (activity, timestamp, area) in enumerate(activities):
            writer.writerow(template | {"eventID ": str(i), "event concept:name": activity,
                                        "event time:timestamp": timestamp, "case Spend area text": area})
    monkeypatch.setattr(pipeline, "BPI_EXPECTED", {"events": 4, "items": 1, "documents": 1})
    with duckdb.connect() as conn:
        pipeline.create_bpi_events(conn, p, tmp_path / "events.parquet")
        pipeline.create_bpi_items(conn, tmp_path / "items.parquet")
        pipeline.create_bpi_documents(conn, tmp_path / "documents.parquet")
        report = pipeline.bpi_report(conn)
        assert report["observed"]["events"] == 4
        assert report["document_aggregation"] == {"documents": 1, "items": 1, "events": 4}
        assert report["case_quality"]["explicit_invoice_cancellation_cases"] == 1
        assert report["case_quality"]["inconsistent_case_attributes"] == 1
        assert report["workflow_audit"][0]["first_invoice_before_first_gr"] == 1
        assert report["by_year_workflow_spend_area"][0]["spend_area"] == "A"
        assert conn.execute("select purchase_document from bpi_items").fetchone()[0] == "0001"

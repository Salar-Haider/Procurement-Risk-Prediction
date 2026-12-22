"""ITH v1 dialect and composite-key audit regressions."""
import csv
from pathlib import Path
import duckdb
import pytest
from src.data_pipeline import pipeline
from src.data_pipeline.ith_schema import parse_schema, detect_delimiter
from src.data_pipeline.ith_audit import key_audit, relationship_audit


def test_schema_renames_and_composite_key(tmp_path):
    p = tmp_path / "schema.sql"
    p.write_text("""DROP DATABASE IF EXISTS anac_db_catalogue;
CREATE TABLE aggiudicatari (
  `cig` VARCHAR(255) NOT NULL,
  `id_aggiudicazione` BIGINT NOT NULL,
  `codice_fiscale` VARCHAR(255) NOT NULL,
  PRIMARY KEY (`cig`, `id_aggiudicazione`, `codice_fiscale`)
);
RENAME TABLE aggiudicatari TO ECONOMIC_OPERATOR;
""")
    schema = parse_schema(p)
    assert schema["ECONOMIC_OPERATOR"].columns == ("cig","id_aggiudicazione","codice_fiscale")
    assert schema["ECONOMIC_OPERATOR"].primary_key == schema["ECONOMIC_OPERATOR"].columns


@pytest.mark.parametrize("delimiter", [";", ",", "\t", "|"])
def test_detect_and_ingest_multiline_fields(tmp_path, delimiter):
    p = tmp_path / "TENDER_NOTICE.csv"
    columns = ("cig","oggetto_lotto","importo_lotto")
    with p.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter=delimiter)
        w.writerow(columns)
        w.writerow(["001", 'goods, services; with "quotes"\ncontinued', "10.2"])
    assert detect_delimiter(p, columns) == delimiter
    assert pipeline.validate_records(p, delimiter) == 1
    with duckdb.connect() as c:
        actual = c.execute("select * from " + pipeline.csv_sql(p, delimiter)).fetchall()
    assert actual == [("001", 'goods, services; with "quotes"\ncontinued', "10.2")]


def test_rejects_header_mismatch(tmp_path):
    p = tmp_path / "TENDER_NOTICE.csv"
    p.write_text("cig;unknown\n001;foo\n")
    with pytest.raises(ValueError, match="schema"):
        detect_delimiter(p, ("cig", "oggetto_lotto"))


def test_rejects_malformed_semicolon_record(tmp_path):
    p = tmp_path / "x.csv"
    p.write_text("cig;description\n001;goods\n002;foo;bar\n")
    with pytest.raises(ValueError, match="Malformed CSV record 3"):
        pipeline.validate_records(p, ";")


def test_key_and_relationship_audit_uses_composite_no_inflation():
    with duckdb.connect() as c:
        c.execute("CREATE TABLE awards(cig VARCHAR,id_aggiudicazione VARCHAR)")
        c.execute("INSERT INTO awards VALUES ('A','1'), ('A','1'), ('B','1'), ('C','2')")
        c.execute("CREATE TABLE extra(cig VARCHAR,id_aggiudicazione VARCHAR, item VARCHAR)")
        c.execute("INSERT INTO extra VALUES ('A','1','x'),('A','1','y'), ('B','1','z'), ('X','1','w'), ('C',NULL,'q')")
        keys = ("cig","id_aggiudicazione")
        audit = key_audit(c, "awards", keys)
        assert audit["valid_distinct_keys"] == 3
        assert audit["duplicate_key_rows"] == 1
        assert audit["duplicate_key_groups"] == 1
        rel = relationship_audit(c, "extra", "awards", keys)
        assert rel["matched_child_rows"] == 3
        assert rel["orphan_child_rows"] == 1
        assert rel["missing_child_key_rows"] == 1
        assert rel["child_rows_with_duplicate_parent_key"] == 2
        assert rel["parent_keys_without_children"] == 1


def test_full_nine_table_ith_profile_no_cartesian_expansion(tmp_path, monkeypatch):
    from src.data_pipeline.sources import Source, digest_file
    # Minimal schema faithful to the published join keys; deliberately fictional rows.
    tables = {
        "TENDER_NOTICE": (("cig","anno_pubblicazione","cod_cpv","oggetto_principale_contratto"), ("cig",), [("A","2019","01234567","goods"), ("B","2020","45123456","works")]),
        "AWARDS": (("cig","id_aggiudicazione","data_aggiudicazione_definitiva","importo_aggiudicazione"), ("cig","id_aggiudicazione"),
                   [("A","1","2019-01-01","100"),("B","1","2020-01-01","200"),("B","2","2020-02-01","300"),("B","2","2020-02-01","300")]),
        "ECONOMIC_OPERATOR": (("cig","id_aggiudicazione","codice_fiscale"), ("cig","id_aggiudicazione","codice_fiscale"), [("A","1","S1"),("A","1","S2"),("B","1","S3")]),
        "CONTRACT_START": (("cig","id_aggiudicazione","data_termine_contrattuale","data_inizio_effettiva"), ("cig","id_aggiudicazione"), [("A","1","2019-06-01","2019-01-10"),("B","1","2020-06-01","2020-01-10"),("B","1","2020-06-02","2020-01-10")]),
        "CONTRACT_END": (("cig","id_aggiudicazione","data_effettiva_ultimazione","giorni_proroga"), ("cig","id_aggiudicazione"), [("A","1","2019-06-11","0"),("B","1","2020-06-03","0")]),
        "VARIANTS": (("cig","id_aggiudicazione","id_variante"), ("cig","id_aggiudicazione","id_variante"), [("A","1","11"),("A","1","12"),("X","1","13")]),
        "SUSPENSIONS": (("cig","id_aggiudicazione","data_sospensione"), ("cig","id_aggiudicazione","data_sospensione"), [("A","1","2019-03-01"),("A","1","2019-04-01")]),
        "TESTING": (("cig","id_aggiudicazione"), ("cig","id_aggiudicazione"), [("A","1")]),
        "ECONOMIC_FRAME": (("cig","id_aggiudicazione","dettaglio_evento"), ("cig","id_aggiudicazione","dettaglio_evento"), [("A","1","1"),("A","1","2"),("A","1","3")])
    }
    raw = tmp_path / "data/raw/ith"
    raw.mkdir(parents=True)
    sources, ddl = [], []
    for i, (name, (cols, pk, rows)) in enumerate(tables.items()):
        p = raw / (name + ".csv")
        with p.open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f, delimiter=";" if i%2==0 else ",")
            w.writerow(cols)
            w.writerows(rows)
        sources.append(Source(p.name,"https://example.invalid",digest_file(p)))
        ddl.append("CREATE TABLE original_"+name.lower()+" (\n" + ",\n".join(f"  `{c}` VARCHAR(255)" for c in cols) + ",\n  PRIMARY KEY ("+", ".join(f"`{c}`" for c in pk)+")\n);\nRENAME TABLE original_"+name.lower()+" TO "+name+";")
    sql = raw / "ITH_db_catalogue.sql"
    sql.write_text("\n".join(ddl), encoding="utf-8")
    sources.append(Source(sql.name,"https://example.invalid",digest_file(sql)))
    monkeypatch.setattr(pipeline, "ITH", sources)
    run = pipeline.run_ith(tmp_path, True, 1, 1)
    import json
    report = json.loads((run / "report.json").read_text())
    assert report["tables"]["TENDER_NOTICE"]["delimiter"] == ";"
    assert report["tables"]["AWARDS"]["delimiter"] == ","
    assert report["award_coverage"]["unique_awards"] == 2
    assert report["award_coverage"]["comparable_recorded_dates"] == 1
    assert report["award_coverage"]["later_than_recorded_deadline"] == 1
    assert report["key_audit"]["awards"]["duplicate_key_groups"] == 1
    assert report["key_audit"]["contract_start"]["duplicate_key_groups"] == 1
    variants = next(r for r in report["relationship_audit"] if r["child"]=="variants")
    assert variants["orphan_child_rows"] == 1
    with duckdb.connect() as conn:
        rows = conn.execute("SELECT cig,id_aggiudicazione,economic_operator_rows,variants_rows,suspensions_rows,economic_frame_rows,recorded_deadline FROM read_parquet(?) ORDER BY cig",[str(run/"award_audit.parquet")]).fetchall()
        assert len(rows) == 2
        assert rows[0][:6] == ("A","1",2,2,2,3)
        assert rows[1][6] is None

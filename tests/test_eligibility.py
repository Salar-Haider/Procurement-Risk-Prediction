"""Deterministic eligibility screens; all cases fictional."""
import json

import duckdb
import pytest

from src.data_pipeline.eligibility import ith_screen, bpi_screen, open_run
from src.data_pipeline.pipeline import create_bpi_items
from src.data_pipeline.ith_audit import literal


def test_ith_screen_reconciles_and_keeps_unknown_out_of_negative(tmp_path):
    with duckdb.connect() as conn:
        conn.execute("""CREATE TABLE spine(cig VARCHAR,id_aggiudicazione VARCHAR,
            unique_tender_match BOOLEAN, publication_year INTEGER, cpv_division VARCHAR,
            start_rows INTEGER,end_rows INTEGER,award_date DATE,actual_start DATE,
            recorded_deadline DATE,actual_end DATE,award_amount DOUBLE,
            economic_operator_rows INTEGER, variants_rows INTEGER,suspensions_rows INTEGER,
            testing_rows INTEGER,economic_frame_rows INTEGER)""")
        def insert(key, *, tender=True, start=1, end=1, date='2019-03-02', award='2019-01-01',
                   started='2019-01-02', deadline='2019-02-01'):
            conn.execute("INSERT INTO spine VALUES (?,?,?,2019,'45',?,?,?,?,?,?,1,1,1,0,0,1)",
                         [key,'01',tender,start,end,award,started,deadline,date])
        insert('late')
        insert('on', date='2019-02-01')
        insert('future', date='2050-01-01')
        insert('unknown', date=None)
        insert('no_tender', tender=False)
        insert('duplicate_start', start=2)
        insert('early_completion', date='2019-01-01')
        insert('late31', date='2019-03-04')
        conn.execute(f"COPY spine TO {literal(tmp_path/'award_audit.parquet')} (FORMAT PARQUET)")
        report = ith_screen(conn, tmp_path, {'award_coverage':{'unique_awards':8}})
        assert report['candidate_observations']['candidate_awards']==3
        assert report['candidate_observations']['after_recorded_deadline']==2
        assert report['candidate_observations']['on_or_before_recorded_deadline']==1
        assert report['candidate_observations']['more_than_30_days_after']==1
        assert sum(c['awards'] for c in report['first_failed_screen'])==8
        assert len(report['by_publication_year_cpv'])==1


def test_bpi_horizon_boundary_ties_and_immaturity(tmp_path):
    with duckdb.connect() as conn:
        conn.execute("""CREATE TABLE input(event_id VARCHAR,case_id VARCHAR,purchase_document VARCHAR,item_id VARCHAR,
            company VARCHAR,vendor VARCHAR,workflow VARCHAR,spend_area VARCHAR,
            gr_based_invoice VARCHAR,goods_receipt_required VARCHAR,activity VARCHAR,event_timestamp TIMESTAMP)""")
        seq=0
        def ev(case, act, when, spend='A'):
            nonlocal seq
            seq+=1
            conn.execute("INSERT INTO input VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                         [str(seq),case,'doc'+case,'01','co','v','2-way match',spend,'false','false',act,when])
        create='Create Purchase Order Item'
        cancel='Cancel Invoice Receipt'
        for case in ('A','B','C','D','F','G','H'):
            ev(case,create,'2018-01-01')
        ev('A',cancel,'2018-03-31')
        ev('B',cancel,'2018-04-02')
        ev('C','Record Invoice Receipt','2018-01-10')
        ev('D',cancel,'2018-01-01')
        ev('F',cancel,'2018-04-01')
        ev('G',cancel,'2017-12-31')
        ev('H','Record Invoice Receipt','2018-04-05',spend='B')
        ev('E',create,'2019-12-27')
        ev('E','Record Invoice Receipt','2019-12-31')
        conn.execute(f"COPY input TO {literal(tmp_path/'events.parquet')} (FORMAT PARQUET)")
        conn.execute("CREATE VIEW bpi_events AS SELECT * FROM input")
        create_bpi_items(conn,tmp_path/'items.parquet')
        result=bpi_screen(conn,tmp_path,{"observed":{"items":8,"events":seq}})
        first=result['horizon_sensitivity'][0]
        assert first['days']==90
        assert first['screened_items']==5
        assert first['within_log_window']==4
        assert first['administratively_immature']==1
        assert first['cancellation_observed']==2
        assert first['no_cancellation_observed']==2
        assert first['noncancelled_with_event_at_or_after_window']==1
        assert first['noncancelled_last_event_before_window']==1
        assert result['horizon_sensitivity'][1]['cancellation_observed']==3


def test_open_run_refuses_missing_and_mismatched_report(tmp_path):
    with pytest.raises(ValueError,match='Invalid'):
        open_run(tmp_path,"ith","../bad","x",("a.parquet",))
    path=tmp_path/"data/processed/ith/abcdef012345"
    path.mkdir(parents=True)
    (path/"report.json").write_text(json.dumps({"dataset":"test","doi":"wrong"}))
    with pytest.raises(ValueError,match="expected dataset"):
        open_run(tmp_path,"ith","abcdef012345","x",("a.parquet",))
    with pytest.raises(FileNotFoundError,match="missing"):
        open_run(tmp_path,"ith","abcdef012345","wrong",("a.parquet",))

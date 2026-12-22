"""Fictional event/award fixtures; no real model results."""
import hashlib
from pathlib import Path

import duckdb
import pytest

from src.data_pipeline.eligibility import ith_screen
from src.data_pipeline.ith_audit import literal
from src.data_pipeline.pipeline import create_bpi_items
from src.model_data.common import prior_counts, write_splits, ITH_FEATURES, BPI_FEATURES
from src.model_data.ith import build_ith, assess_secondary
from src.model_data.bpi import build_bpi


def reserved(key):
    return hashlib.sha256(key.encode()).hexdigest()[0] in "01"


def choose_key(wanted):
    return next(str(n) for n in range(1000) if reserved(str(n))==wanted)


def export(conn, table, path):
    conn.execute(f"COPY {table} TO {literal(path)} (FORMAT PARQUET)")


def test_prior_history_excludes_same_day_future_and_same_group():
    with duckdb.connect() as c:
        c.execute("""CREATE TABLE decisions AS SELECT * FROM (VALUES
          ('r','s','g',TIMESTAMP '2018-03-10 12:00:00','A'),
          ('cold','u','g',TIMESTAMP '2018-03-10','A')) t(row_key,supplier_key,group_key,decision_at,category_key)""")
        c.execute("""CREATE TABLE histories AS SELECT * FROM (VALUES
          ('s','other',TIMESTAMP '2018-03-09 10:00:00',1,1,'A'),
          ('s','g',TIMESTAMP '2018-03-09 10:00:00',1,1,'A'),
          ('s','other',TIMESTAMP '2018-03-10 09:00:00',1,1,'A'),
          ('s','other',TIMESTAMP '2018-03-11 10:00:00',1,1,'A'),
          ('s','other',TIMESTAMP '2018-03-08 10:00:00',1,0,'B')
          ) t(supplier_key,group_key,history_at,history_count,history_positive,category_key)""")
        prior_counts(c,"decisions","histories","p")
        prior_counts(c,"decisions","histories","pc",category=True)
        assert c.execute("SELECT row_key,prior_count,prior_positive FROM p ORDER BY row_key").fetchall()==[('cold',0,0),('r',2,1)]
        assert c.execute("SELECT row_key,prior_count,prior_positive FROM pc ORDER BY row_key").fetchall()==[('cold',0,0),('r',1,1)]


def test_time_group_holdout_and_maturity(tmp_path):
    with duckdb.connect() as c:
        c.execute("""CREATE TABLE candidate(row_key VARCHAR,group_key VARCHAR,supplier_key VARCHAR,
            decision_at TIMESTAMP,label_at TIMESTAMP,target INTEGER,feature DOUBLE)""")
        regular,unseen=choose_key(False),choose_key(True)
        def add(row,g,s,dec,end):
            c.execute("INSERT INTO candidate VALUES (?,?,?,?,?,1,1)",[row,g,s,dec,end])
        add('train','g1',regular,'2018-01-01','2018-02-01')
        add('badmaturity','g2',regular,'2018-06-30','2018-07-01')
        add('cross1','gc',regular,'2018-02-01','2018-03-01')
        add('cross2','gc',regular,'2018-08-01','2018-09-01')
        add('unseen_train','gu',unseen,'2018-02-01','2018-03-01')
        add('validation','gv',regular,'2018-07-01','2018-07-02')
        add('test','gt',regular,'2018-10-01','2018-10-02')
        add('unseen_test','gtu',unseen,'2018-10-01','2018-10-02')
        add('mixed','gtu',regular,'2018-10-01','2018-10-02')
        r=write_splits(c,'candidate',tmp_path,{'feature':'numeric'},('target',),'2018-07-01','2018-10-01','2019-04-01')
        actual=c.execute(f"SELECT row_key,partition FROM read_parquet({literal(tmp_path/'candidate.parquet')}) ORDER BY row_key").fetchall()
        assert actual==[('test','test'),('train','train'),('unseen_test','test_unseen_supplier'),('validation','validation')]
        assert r['group_overlap']==r['reserved_supplier_overlap']==0
        assert sum(x['rows'] for x in r['partitions'])==9


def test_ith_build_real_schema_fixture(tmp_path):
    with duckdb.connect() as c:
        c.execute("""CREATE TABLE spine(cig VARCHAR,id_aggiudicazione VARCHAR,
            unique_tender_match BOOLEAN, publication_year INTEGER, cpv_division VARCHAR,
            start_rows INTEGER,end_rows INTEGER,award_date DATE,actual_start DATE,
            recorded_deadline DATE,actual_end DATE,award_amount DOUBLE,
            economic_operator_rows INTEGER, variants_rows INTEGER,suspensions_rows INTEGER,
            testing_rows INTEGER,economic_frame_rows INTEGER)""")
        c.execute("""INSERT INTO spine VALUES
            ('A','01',true,2018,'45',1,1,'2018-01-02','2018-01-03','2018-02-01','2018-02-05',100,1,1,1,1,1),
            ('B','01',true,2019,'45',1,1,'2019-01-02','2019-01-03','2019-02-01','2019-02-01',200,1,0,0,0,0),
            ('C','01',true,2021,'45',1,1,'2021-01-02','2021-01-03','2021-02-01','2021-02-02',300,1,0,0,0,0),
            ('D','01',true,2022,'45',1,1,'2022-01-02','2022-01-03','2022-02-01','2022-02-02',400,1,0,0,0,0)""")
        c.execute("""CREATE TABLE tenders(cig VARCHAR,data_pubblicazione VARCHAR,oggetto_principale_contratto VARCHAR,
           cod_tipo_scelta_contraente VARCHAR,settore VARCHAR,importo_lotto VARCHAR,n_lotti_componenti VARCHAR)""")
        for k,y in [('A',2018),('B',2019),('C',2021),('D',2022)]:
            c.execute("INSERT INTO tenders VALUES (?,?,'WORKS','P','S','150','1')",[k,f'{y}-01-01'])
        c.execute("CREATE TABLE ops(cig VARCHAR,id_aggiudicazione VARCHAR,codice_fiscale VARCHAR)")
        supplier=next(str(n) for n in range(1000) if not reserved(hashlib.sha256(('ith-supplier:'+str(n)).encode()).hexdigest()))
        for k in "ABCD": c.execute("INSERT INTO ops VALUES (?,'01',?)",[k,supplier])
        export(c,'spine',tmp_path/'award_audit.parquet');export(c,'tenders',tmp_path/'tender_notice.parquet');export(c,'ops',tmp_path/'economic_operator.parquet')
        source={'award_coverage':{'unique_awards':4}}
        expected=ith_screen(c,tmp_path,source)
    with duckdb.connect() as c:
        r=build_ith(c,tmp_path,source,expected,tmp_path)
        assert r['before_partition_rows']==4 and r['split']['output_rows']==4
        rows=c.execute(f"""SELECT target_recorded_deadline_overrun,supplier_prior_awards
                   FROM read_parquet({literal(tmp_path/'ith_experimental.parquet')}) ORDER BY decision_at""").fetchall()
        assert rows==[(1,0),(0,1),(1,2),(1,3)]
        assert 'recorded_deadline' not in ITH_FEATURES
        for table,cols,row in [
            ('variants','data_approvazione_variante VARCHAR',"'2018-01-05'"),
            ('suspensions','data_sospensione VARCHAR',"'2018-01-06'"),
            ('economic_frame','data VARCHAR,descrizione_evento VARCHAR',"'2018-02-05','final'"),
            ('testing','data_cert_collaudo VARCHAR,esito_collaudo VARCHAR',"'2018-03-01','x'")]:
            c.execute(f"CREATE TABLE temp_input(cig VARCHAR,id_aggiudicazione VARCHAR,{cols})")
            c.execute(f"INSERT INTO temp_input VALUES ('A','01',{row})")
            export(c,'temp_input',tmp_path/(table+'.parquet'));c.execute("DROP TABLE temp_input")
        audit=assess_secondary(c,tmp_path)
        assert audit['variants']['with_event_after_award_through_completion']==1
        assert audit['testing']['with_event_after_completion']==1


def test_bpi_build_first_resolution_and_strict_prior(tmp_path):
    with duckdb.connect() as c:
        c.execute("""CREATE TABLE e(event_id VARCHAR,case_id VARCHAR,purchase_document VARCHAR,item_id VARCHAR,
          company VARCHAR,vendor VARCHAR,workflow VARCHAR,spend_area VARCHAR,sub_spend_area VARCHAR,
          document_type VARCHAR,item_type VARCHAR,document_category VARCHAR,gr_based_invoice VARCHAR,
          goods_receipt_required VARCHAR,activity VARCHAR,event_timestamp TIMESTAMP)""")
        vendor=next(str(n) for n in range(1000) if not reserved(hashlib.sha256(('bpi-vendor:'+str(n)).encode()).hexdigest()))
        N=0
        def ev(case,act,when,workflow='2-way match'):
            nonlocal N
            N+=1;c.execute("INSERT INTO e VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                [str(N),case,'doc'+case,'1','co',vendor,workflow,'A','sub','doc','item','cat','false','false',act,when])
        def order(case,created,receipt,workflow='2-way match'):
            ev(case,'Create Purchase Order Item',created,workflow)
            ev(case,'Record Invoice Receipt',receipt,workflow)
        order('a','2018-01-01','2018-01-02');ev('a','Cancel Invoice Receipt','2018-01-03')
        order('b','2018-01-01','2018-01-04');ev('b','Clear Invoice','2018-01-05')
        order('c','2018-02-01','2018-02-02');ev('c','Clear Invoice','2018-02-03');ev('c','Cancel Invoice Receipt','2018-02-03')
        order('d','2018-02-01','2018-02-02');ev('d','Record Invoice Receipt','2018-02-03');ev('d','Clear Invoice','2018-02-04')
        order('f','2018-02-01','2018-02-02');ev('f','Clear Invoice','2018-02-02')
        order('g','2018-02-01','2018-02-02')
        order('h','2018-06-30','2018-07-02');ev('h','Cancel Invoice Receipt','2018-07-03')
        order('i','2018-10-01','2018-10-02');ev('i','Clear Invoice','2018-10-03')
        export(c,'e',tmp_path/'events.parquet');c.execute('CREATE VIEW bpi_events AS SELECT * FROM e')
        create_bpi_items(c,tmp_path/'items.parquet')
    with duckdb.connect() as c:
        report=build_bpi(c,tmp_path,{'observed':{'items':8,'events':N}},tmp_path)
        assert report['before_partition']=={'candidates':4,'cancellation':2,'clearance':2}
        rows=c.execute(f"""SELECT target_first_resolution_cancelled,supplier_prior_resolutions,supplier_prior_cancellations
            FROM read_parquet({literal(tmp_path/'bpi_experimental.parquet')}) ORDER BY decision_at""").fetchall()
        assert rows==[(1,0,0),(0,1,1),(1,2,1),(0,3,2)]
        assert 'target_first_resolution_cancelled' not in BPI_FEATURES
        assert report['split']['output_rows']==4


def test_run_validates_input_hash_and_separate_output_directories(tmp_path, monkeypatch):
    import json
    from src.model_data import __main__ as cli
    def setup(dataset,run_id,doi,files):
        path=tmp_path/'data'/'processed'/dataset/run_id
        path.mkdir(parents=True)
        (path/'report.json').write_text(json.dumps({'dataset':dataset,'doi':doi}))
        for f in files: (path/f).touch()
        return hashlib.sha256((path/'report.json').read_bytes()).hexdigest()
    ith=setup('ith','abcdef012345','10.5281/zenodo.12179651',('award_audit.parquet','tender_notice.parquet','economic_operator.parquet','variants.parquet','suspensions.parquet','economic_frame.parquet','testing.parquet'))
    bpi=setup('bpi','abcdef012346','10.4121/uuid:d06aff4b-79f0-45e6-8ec8-e19730c248f1',('events.parquet','items.parquet'))
    path=tmp_path/'data/processed/eligibility/abcdef012347'
    path.mkdir(parents=True)
    report={'status':'candidate feasibility only; no model labels or training','ith_run':'abcdef012345','bpi_run':'abcdef012346',
            'ith_input_report_sha256':ith,'bpi_input_report_sha256':bpi,'ith':{}}
    (path/'eligibility_report.json').write_text(json.dumps(report))
    monkeypatch.setattr(cli,'build_ith',lambda *a:{'split':{'partitions':[]}})
    monkeypatch.setattr(cli,'build_bpi',lambda *a:{'split':{'partitions':[]}})
    monkeypatch.setattr(cli,'assess_secondary',lambda *a:{})
    out=cli.run(tmp_path,'abcdef012347',1,1)
    assert out.is_file() and (out.parent/'bpi_work').is_dir()
    report['ith_input_report_sha256']='bad'
    (path/'eligibility_report.json').write_text(json.dumps(report))
    with pytest.raises(ValueError,match="hash mismatch"): cli.run(tmp_path,'abcdef012347',1,1)

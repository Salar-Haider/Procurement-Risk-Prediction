"""Phase 4D synthetic logic checks, not performance claims."""
from hashlib import sha256

import duckdb
import numpy as np
import pandas as pd
import pytest

from src.receipt_models.data import build_creation_and_outcomes, partition, history
from src.receipt_models.experiment import apply_temperature,fit_temperature,baselines,check_p,document_bootstrap

def h(s):return sha256(s.encode()).hexdigest()

def vendor(reserved=False):
    return next(f'v{i}' for i in range(100) if (h(h('bpi-vendor:'+f'v{i}'))[0] in '01')==reserved)

def setup():
    conn=duckdb.connect()
    conn.execute("""CREATE TABLE rd_e (
       event_id VARCHAR, case_id VARCHAR, activity VARCHAR,event_timestamp TIMESTAMP,
       purchase_document VARCHAR,vendor VARCHAR,company VARCHAR,goods_receipt_required VARCHAR,
       workflow VARCHAR,spend_area VARCHAR,sub_spend_area VARCHAR,document_type VARCHAR,item_type VARCHAR,
       document_category VARCHAR,gr_based_invoice VARCHAR)""")
    counter=0
    def add(case,doc,day,activity='Create Purchase Order Item',supplier=None):
        nonlocal counter
        counter+=1
        conn.execute('INSERT INTO rd_e VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
            [str(counter),case,activity,day,doc,supplier or vendor(),'company','true',
             'workflow','packaging','sub','type','item','category','true'])
    return conn,add

def test_history_excludes_same_document_same_day_and_future():
    conn,add=setup()
    try:
        # Three other prior orders and one earlier item in the current document.
        add('past','other','2018-01-01')
        add('past','other','2018-01-05','Record Goods Receipt')
        add('own','current','2018-01-02')
        add('own','current','2018-01-04','Record Goods Receipt')
        add('same','same','2018-01-03')
        add('same','same','2018-01-12 00:01:00','Record Goods Receipt')
        add('future','future','2018-01-04')
        add('future','future','2018-01-13','Record Goods Receipt')
        add('current','current','2018-01-12 12:00:00')
        add('current','current','2018-01-20','Record Goods Receipt')
        # A reversal AFTER the past receipt does not erase that posting.
        add('past','other','2018-01-18','Cancel Goods Receipt')
        build_creation_and_outcomes(conn);partition(conn);history(conn)
        hist=conn.execute("""SELECT prior_orders,prior_receipts_90,prior_mean_days_90,
          prior_late30_rate_90,prior_late60_rate_90 FROM rd_history_features WHERE row_key=?""",
          [h('bpi-case:current')]).fetchone()
        assert hist==(3,1,4.,0.,0.)
    finally:conn.close()


def test_unknown_competing_late_and_exact_boundary():
    conn,add=setup()
    try:
        for case in ('unknown','deleted','reversed','late','exact','valid'):
            add(case,case,'2018-01-01')
        add('deleted','deleted','2018-01-02','Delete Purchase Order Item')
        add('deleted','deleted','2018-01-03','Record Goods Receipt')
        add('reversed','reversed','2018-01-03','Cancel Goods Receipt')
        add('reversed','reversed','2018-01-03','Record Goods Receipt')
        add('late','late','2018-04-02','Record Goods Receipt')
        add('exact','exact','2018-04-01','Record Goods Receipt')
        add('valid','valid','2018-01-31','Record Goods Receipt')
        add('valid','valid','2018-02-01','Cancel Goods Receipt')
        build_creation_and_outcomes(conn);partition(conn)
        stages=dict(conn.execute('SELECT case_id,outcome FROM rd_all').fetchall())
        assert stages=={'unknown':'no_confirmed_receipt_within_90','deleted':'competing_deletion',
            'reversed':'competing_reversal','late':'no_confirmed_receipt_within_90',
            'exact':'confirmed_receipt_within_90','valid':'confirmed_receipt_within_90'}
        assert set(conn.execute('SELECT receipt_bin FROM rd_selected').fetchnumpy()['receipt_bin'])=={0,2}
    finally:conn.close()

def test_document_and_supplier_holdout_even_for_unknown_and_gap_items():
    conn,add=setup()
    try:
        for case,doc,day,supplier in [('a','shared','2018-01-01',vendor()),('b','shared','2018-04-01',vendor()),
          ('c','reserved','2018-01-01',vendor(True)),('d','reservedtest','2018-11-01',vendor(True)),
          ('e','normaltest','2018-11-01',vendor())]:
            add(case,doc,day,supplier=supplier)
        # Gap item has no receipt but still prevents shared document entering train.
        add('a','shared','2018-01-03','Record Goods Receipt')
        add('c','reserved','2018-01-03','Record Goods Receipt',vendor(True))
        add('d','reservedtest','2018-11-03','Record Goods Receipt',vendor(True))
        add('e','normaltest','2018-11-03','Record Goods Receipt',vendor())
        build_creation_and_outcomes(conn);partition(conn)
        got=dict(conn.execute('SELECT case_id,partition FROM rd_partition').fetchall())
        assert got['a']=='excluded_cross_window_document'
        assert got['c']=='excluded_reserved_development'
        assert got['d']=='test_unseen_supplier' and got['e']=='test'
    finally:conn.close()

def test_calibrated_ordered_probs_and_baselines():
    p=np.array([[.8,.15,.05],[.2,.4,.4],[.5,.3,.2]])
    y=np.array([0,1,2])
    t=fit_temperature(y,p)
    q=apply_temperature(p,t)
    assert np.allclose(q.sum(axis=1),1)
    assert (q[:,1]+q[:,2]>=q[:,2]).all()
    with pytest.raises(ValueError):check_p(np.array([[.2,.2,.2]]))
    train=pd.DataFrame({'duration_days':[5,35,70],'receipt_bin':[0,1,2]})
    frame=pd.DataFrame({'prior_receipts_90':[0,10],'prior_mean_days_90':[np.nan,20],
                         'prior_late30_rate_90':[np.nan,.2],'prior_late60_rate_90':[np.nan,.1]})
    b=baselines(train,frame)
    assert np.allclose(b['supplier_history'][1][0],b['global'][1][0])
    assert b['supplier_history'][0][0]==b['global'][0][0]

def test_bootstrap_paired_groups_and_constant_delta():
    f=pd.DataFrame({'group_key':['a','a','b']})
    r=document_bootstrap(f,np.array([-2.,-2.,-2.]),100)
    assert r['groups']==2 and r['interval_95']==[-2.,-2.]

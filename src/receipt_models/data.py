"""Prepare fixed-follow-up BPI conditional receipt data and causal histories.

Training decisions: recorded PO item creation. The observation window is 90 days
for every retained row, not an assumed contractual deadline. No absence-of-event
labels, raw supplier IDs, money, or quantity-complete delivery labels.
"""
from __future__ import annotations
from pathlib import Path

from src.data_pipeline.pipeline import literal, results
from src.model_data.common import clean_cat

FOLLOWUP = 90
CUTOFF = '2019-04-01'
# 90 days after last training decision precedes July 1; both July validation
# cohorts mature before the November test. All dates are exclusive upper bounds.
WINDOWS = {'train': ('2018-01-01','2018-04-01'),
           'selection': ('2018-07-01','2018-07-16'),
           'calibration': ('2018-07-16','2018-08-01'),
           'test': ('2018-11-01','2019-01-01')}
PARTITIONS = ('train','selection','calibration','test','test_unseen_supplier')
CATS = ('workflow','spend_area','sub_spend_area','document_type','item_type','document_category','gr_based_invoice')
HISTORY = {'prior_orders':'numeric','prior_receipts_90':'numeric',
           'prior_mean_days_90':'numeric','prior_late30_rate_90':'numeric',
           'prior_late60_rate_90':'numeric'}
FEATURES = {**HISTORY,**{c:'categorical' for c in CATS}}
META = ('row_key','group_key','supplier_key','decision_at','label_at','maturity_at','partition')
TARGETS = ('duration_days','receipt_bin')


def scalar(conn,q):
    return conn.execute(q).fetchone()[0]


def input_views(conn,source,expected):
    conn.execute(f"CREATE VIEW rd_i AS SELECT * FROM read_parquet({literal(source/'items.parquet')})")
    conn.execute(f"CREATE VIEW rd_e AS SELECT * FROM read_parquet({literal(source/'events.parquet')})")
    for rel,key,n in [('rd_i','case_id',expected['items']),('rd_e','event_id',expected['events'])]:
        if conn.execute(f'SELECT count(*),count(DISTINCT {key}) FROM {rel}').fetchone()!=(n,n):
            raise ValueError(f'Source count/identity mismatch: {rel}')


def build_creation_and_outcomes(conn):
    # Read fields from the first creation event itself. Case attributes in this
    # retrospective export may still be copied snapshots; evaluate history-only.
    cats=', '.join(f"min({clean_cat('e.'+col)}) AS {col}" for col in CATS)
    conn.execute(f"""CREATE TEMP TABLE rd_creation AS
       WITH firsts AS (
          SELECT case_id,min(event_timestamp) AS decision_at
          FROM rd_e WHERE activity='Create Purchase Order Item'
            AND event_timestamp IS NOT NULL GROUP BY case_id
       )
       SELECT f.case_id,f.decision_at,count(e.event_id) AS creation_ties,
          min({clean_cat('e.purchase_document')}) AS purchase_document,
          min({clean_cat('e.vendor')}) AS vendor,
          min({clean_cat('e.company')}) AS company,
          min(lower({clean_cat('e.goods_receipt_required')})) AS gr_required,
          {cats}
       FROM firsts f JOIN rd_e e ON e.case_id=f.case_id AND e.event_timestamp=f.decision_at
         AND e.activity='Create Purchase Order Item'
       GROUP BY f.case_id,f.decision_at""")
    conn.execute(f"""CREATE TEMP TABLE rd_spine AS
        WITH outcomes AS (
          SELECT case_id,
            min(event_timestamp) FILTER(WHERE activity='Record Goods Receipt') AS first_receipt,
            min(event_timestamp) FILTER(WHERE activity='Delete Purchase Order Item') AS first_delete,
            min(event_timestamp) FILTER(WHERE activity='Cancel Goods Receipt') AS first_reversal
          FROM rd_e WHERE event_timestamp<TIMESTAMP '{CUTOFF}'
          GROUP BY case_id
        )
        SELECT c.*,o.first_receipt,o.first_delete,o.first_reversal,
          sha256('bpi-case:'||c.case_id) AS row_key,
          sha256('bpi-document:'||c.purchase_document) AS group_key,
          sha256('bpi-vendor:'||c.vendor) AS supplier_key,
          c.decision_at + INTERVAL '{FOLLOWUP} days' AS maturity_at,
          date_diff('microsecond',c.decision_at,o.first_receipt)/86400000000.0 AS duration_days
        FROM rd_creation c LEFT JOIN outcomes o USING(case_id)""")
    conn.execute("""CREATE TEMP TABLE rd_receipt_identity AS
        SELECT s.case_id, count(e.event_id) AS postings,
          count(*) FILTER(WHERE e.event_id IS NOT NULL AND
            (e.purchase_document IS DISTINCT FROM s.purchase_document OR
             e.vendor IS DISTINCT FROM s.vendor OR e.company IS DISTINCT FROM s.company)) AS conflicting
        FROM rd_spine s LEFT JOIN rd_e e ON s.case_id=e.case_id
          AND s.first_receipt=e.event_timestamp AND e.activity='Record Goods Receipt'
        GROUP BY s.case_id""")
    conn.execute(f"""CREATE TEMP TABLE rd_all AS
        SELECT s.*, CASE
          WHEN creation_ties<>1 OR group_key IS NULL OR supplier_key IS NULL OR company IS NULL
            THEN 'ambiguous_creation'
          WHEN decision_at<TIMESTAMP '2018-01-01' OR decision_at>=TIMESTAMP '2019-01-01'
            THEN 'outside_year'
          WHEN coalesce(gr_required,'')<>'true' THEN 'receipt_not_required'
          WHEN maturity_at>=TIMESTAMP '{CUTOFF}' THEN 'immature'
          WHEN first_receipt<=decision_at OR first_delete<=decision_at OR first_reversal<=decision_at
            THEN 'prior_or_tied_outcome'
          WHEN (first_delete IS NOT NULL AND first_delete<=maturity_at
                    AND (first_receipt IS NULL OR first_delete<=first_receipt))
            THEN 'competing_deletion'
          WHEN (first_reversal IS NOT NULL AND first_reversal<=maturity_at
                    AND (first_receipt IS NULL OR first_reversal<=first_receipt))
            THEN 'competing_reversal'
          WHEN first_receipt IS NULL OR first_receipt>maturity_at THEN 'no_confirmed_receipt_within_90'
          WHEN z.postings<>1 OR z.conflicting<>0 THEN 'ambiguous_receipt'
          ELSE 'confirmed_receipt_within_90' END AS outcome,
          CASE WHEN duration_days<=30 THEN 0 WHEN duration_days<=60 THEN 1 ELSE 2 END AS receipt_bin,
          CASE {' '.join(f"WHEN decision_at>=TIMESTAMP '{a}' AND decision_at<TIMESTAMP '{b}' THEN '{p}'" for p,(a,b) in WINDOWS.items())}
               ELSE 'gap' END AS time_role,
          coalesce(left(sha256(s.supplier_key),1) IN ('0','1'),false) AS reserved
        FROM rd_spine s JOIN rd_receipt_identity z USING(case_id)""")
    # Record receipt at exact first posting; *later* reversals do not change the
    # historical first ERP posting. These counts are explicit sensitivity data.
    if scalar(conn,'SELECT count(*) FROM rd_all')!=scalar(conn,'SELECT count(DISTINCT case_id) FROM rd_all'):
        raise ValueError('Creation spine changed item identity')


def history(conn):
    """Use only event facts observable before each prediction day.

    Construct creation increments from first unique event, and receipt increments
    from explicitly observed first posting. No dependence on later case screening,
    eventual reversal or the training/validation/test labels chosen for modeling.
    """
    conn.execute("""CREATE TEMP TABLE rd_h AS
        SELECT supplier_key,group_key,decision_at AS history_at,
          1::BIGINT AS n_order,0::BIGINT AS n_receipt,0.0 AS days,
          0::BIGINT AS n_late30,0::BIGINT AS n_late60
        FROM rd_spine
        WHERE creation_ties=1 AND supplier_key IS NOT NULL AND group_key IS NOT NULL
          AND company IS NOT NULL AND gr_required='true' AND decision_at>=TIMESTAMP '2018-01-01'
        UNION ALL
        SELECT s.supplier_key,s.group_key,s.first_receipt AS history_at,
          0::BIGINT,1::BIGINT,s.duration_days,(s.duration_days>30)::BIGINT,(s.duration_days>60)::BIGINT
        FROM rd_spine s JOIN rd_receipt_identity z USING(case_id)
        WHERE s.creation_ties=1 AND s.supplier_key IS NOT NULL AND s.group_key IS NOT NULL
          AND s.company IS NOT NULL AND s.gr_required='true' AND s.decision_at>=TIMESTAMP '2018-01-01'
          AND s.first_receipt>s.decision_at AND s.duration_days<=90
          AND (s.first_delete IS NULL OR s.first_delete>s.first_receipt)
          AND (s.first_reversal IS NULL OR s.first_reversal>s.first_receipt)
          AND z.postings=1 AND z.conflicting=0""")
    metrics=('n_order','n_receipt','days','n_late30','n_late60')
    for table,keys in [('rd_h_vendor','supplier_key'),('rd_h_group','supplier_key,group_key')]:
        sums=', '.join(f'sum({m}) AS {m}' for m in metrics)
        cum=', '.join(f'sum({m}) OVER(PARTITION BY {keys} ORDER BY day) AS {m}' for m in metrics)
        conn.execute(f"""CREATE TEMP TABLE {table} AS
            WITH daily AS (SELECT {keys},history_at::DATE AS day,{sums} FROM rd_h GROUP BY {keys},day)
            SELECT {keys},day,{cum} FROM daily""")
    # Using date not timestamp excludes *all* same-day events. Subtract all
    # events from the current document, including those with earlier timestamps.
    hcols=', '.join(f'coalesce(h.{m},0) AS {m}' for m in metrics)
    diff=', '.join(f'a.{m}-g.{m} AS {m}' for m in metrics)
    conn.execute(f"""CREATE TEMP TABLE rd_history_features AS
       WITH a AS (SELECT d.row_key,{hcols}
         FROM rd_selected d ASOF LEFT JOIN rd_h_vendor h
         ON d.supplier_key=h.supplier_key AND d.decision_at::DATE>h.day),
       g AS (SELECT d.row_key,{hcols}
         FROM rd_selected d ASOF LEFT JOIN rd_h_group h
         ON d.supplier_key=h.supplier_key AND d.group_key=h.group_key
           AND d.decision_at::DATE>h.day),
       counts AS (SELECT a.row_key,{diff} FROM a JOIN g USING(row_key))
       SELECT row_key,n_order::BIGINT AS prior_orders,n_receipt::BIGINT AS prior_receipts_90,
         CASE WHEN n_receipt>0 THEN days/n_receipt END AS prior_mean_days_90,
         CASE WHEN n_receipt>0 THEN n_late30::DOUBLE/n_receipt END AS prior_late30_rate_90,
         CASE WHEN n_receipt>0 THEN n_late60::DOUBLE/n_receipt END AS prior_late60_rate_90
       FROM counts""")
    if scalar(conn,"""SELECT count(*) FROM rd_history_features
        WHERE prior_orders<0 OR prior_receipts_90<0 OR prior_receipts_90>prior_orders
        OR prior_mean_days_90<0 OR prior_mean_days_90>90
        OR prior_late30_rate_90 NOT BETWEEN 0 AND 1 OR prior_late60_rate_90 NOT BETWEEN 0 AND 1
        OR prior_late60_rate_90>prior_late30_rate_90"""):
        raise ValueError('Incoherent past history')
    if conn.execute('SELECT count(*),count(DISTINCT row_key) FROM rd_history_features').fetchone() != (scalar(conn,'SELECT count(*) FROM rd_selected'),)*2:
        raise ValueError('History row count changed')


def partition(conn):
    # Consider all creation spine rows, including unknown outcomes and gap
    # decisions, when detecting documents shared across time or reserved groups.
    conn.execute("""CREATE TEMP TABLE rd_partition AS
        WITH groups AS (SELECT group_key,count(DISTINCT time_role) AS roles,
           bool_or(reserved) AS any_reserved,bool_and(reserved) AS all_reserved
           FROM rd_all WHERE group_key IS NOT NULL GROUP BY group_key)
        SELECT s.*, CASE
          WHEN s.group_key IS NULL THEN 'excluded_identity'
          WHEN time_role='gap' THEN 'excluded_gap'
          WHEN g.roles<>1 THEN 'excluded_cross_window_document'
          WHEN g.any_reserved AND NOT g.all_reserved THEN 'excluded_mixed_supplier_document'
          WHEN g.any_reserved AND time_role<>'test' THEN 'excluded_reserved_development'
          WHEN g.any_reserved THEN 'test_unseen_supplier'
          ELSE time_role END AS partition
        FROM rd_all s LEFT JOIN groups g USING(group_key)""")
    conn.execute("""CREATE TEMP TABLE rd_selected AS
        SELECT row_key,group_key,supplier_key,decision_at,first_receipt AS label_at,maturity_at,partition,
        duration_days,receipt_bin,workflow,spend_area,sub_spend_area,document_type,item_type,
        document_category,gr_based_invoice
        FROM rd_partition WHERE outcome='confirmed_receipt_within_90'
          AND partition IN ('train','selection','calibration','test','test_unseen_supplier')""")


def build(conn,source,expected,out):
    input_views(conn,source,expected)
    build_creation_and_outcomes(conn)
    partition(conn)
    history(conn)
    fields=','.join('s.'+x for x in (*META,*TARGETS,*CATS))
    hfields=','.join('h.'+x for x in HISTORY)
    conn.execute(f"CREATE TEMP VIEW rd_final AS SELECT {fields},{hfields} FROM rd_selected s JOIN rd_history_features h USING(row_key)")
    n=scalar(conn,'SELECT count(*) FROM rd_final')
    if not n or n!=scalar(conn,'SELECT count(DISTINCT row_key) FROM rd_final'):
        raise ValueError('Empty or duplicate modeling dataset')
    if scalar(conn,"""SELECT count(*) FROM rd_final WHERE NOT (decision_at<label_at AND label_at<=maturity_at)
        OR duration_days<=0 OR duration_days>90 OR receipt_bin NOT IN (0,1,2)"""):
        raise ValueError('Target consistency failed')
    if scalar(conn,"SELECT count(*) FROM (SELECT group_key FROM rd_final GROUP BY 1 HAVING count(DISTINCT partition)>1)"):
        raise ValueError('Document overlap')
    if scalar(conn,"""SELECT count(*) FROM (SELECT supplier_key FROM rd_final WHERE partition='test_unseen_supplier'
       INTERSECT SELECT supplier_key FROM rd_final WHERE partition<>'test_unseen_supplier')"""):
        raise ValueError('Unseen-supplier overlap')
    bounds={'train':'2018-07-01','selection':'2018-11-01','calibration':'2018-11-01',
            'test':CUTOFF,'test_unseen_supplier':CUTOFF}
    for p,end in bounds.items():
        if scalar(conn,f"SELECT count(*) FROM rd_final WHERE partition='{p}' AND maturity_at>=TIMESTAMP '{end}'"):
            raise ValueError(f'Outcome maturity violation: {p}')
    path=out/'receipt_model_data.parquet'
    conn.execute(f"COPY (SELECT * FROM rd_final ORDER BY partition,decision_at,row_key) TO {literal(path)} (FORMAT PARQUET,COMPRESSION ZSTD)")
    return {
        'input_items':expected['items'],'input_events':expected['events'],
        'creation_spine_items':scalar(conn,'SELECT count(*) FROM rd_all'),
        'items_without_creation_spine':expected['items']-scalar(conn,'SELECT count(*) FROM rd_all'),
        'outcomes':results(conn,"SELECT outcome,count(*) AS items FROM rd_all GROUP BY 1 ORDER BY 1"),
        'partition_coverage':results(conn,"SELECT partition,outcome,count(*) AS items FROM rd_partition GROUP BY 1,2 ORDER BY 1,2"),
        'model_rows':n,'partitions':results(conn,"""SELECT partition,count(*) AS items,
             count(DISTINCT group_key) AS documents,count(DISTINCT supplier_key) AS vendors,
             count(*) FILTER(WHERE receipt_bin=0) AS within30,
             count(*) FILTER(WHERE receipt_bin=1) AS after30_within60,
             count(*) FILTER(WHERE receipt_bin=2) AS after60_within90,
             count(*) FILTER(WHERE prior_receipts_90=0) AS no_prior_90_receipts,
             min(decision_at) AS first_decision,max(decision_at) AS last_decision,max(maturity_at) AS last_maturity
             FROM rd_final GROUP BY 1 ORDER BY 1"""),
        'later_reversal_sensitivity':results(conn,"""SELECT partition,count(*) AS confirmed,
             count(*) FILTER(WHERE first_reversal>first_receipt AND first_reversal<=maturity_at) AS later_reversal
             FROM rd_partition WHERE outcome='confirmed_receipt_within_90'
             GROUP BY 1 ORDER BY 1"""),
        'feature_schema':FEATURES,'history_only_schema':HISTORY,'targets':list(TARGETS),
        'windows':WINDOWS,'fixed_followup_days':FOLLOWUP,'cutoff_exclusive':CUTOFF,
        'file':path.name,
        'definition':'Conditional on a uniquely observed first recorded ERP goods receipt within 90 days, no prior/tied competing deletion/reversal; not physical delivery or contractual delay.',
        'limitations':['Conditioning on observed receipt within 90 days selects future outcomes. No unconditional risk or 90-day miss probability is identifiable.',
                       'Later reversals do not erase the first posting; their coverage is reported separately.',
                       'Receipt event capture and creation field point-in-time availability unverified in this retrospective log.',
                       'No receipt/late beyond fixed followup are not negative labels; unknown stays unknown.',
                       'Supplier history uses strictly earlier dates, excludes current document, no identifiers as model features. Reserved model suppliers can have prior operational history.',
                       'Existing BPI release, not new independent external data; one corporate group in 2018.']
    }

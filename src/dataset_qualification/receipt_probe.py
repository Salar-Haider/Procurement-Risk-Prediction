"""Goal-aligned BPI purchase-item first recorded receipt qualification.

Audit only. No training rows or risk probabilities. Unknown outcomes remain
unknown. Receipt postings do not establish actual delivery or promised dates.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import sys
from uuid import uuid4

from src.data_pipeline.eligibility import open_run
from src.data_pipeline.pipeline import make_connection, literal, now, results, write_json
from src.data_pipeline.sources import BPI, digest_file

DOI = '10.4121/uuid:d06aff4b-79f0-45e6-8ec8-e19730c248f1'
START = '2018-01-01'
END = '2019-01-01'  # decision cohort, official release
CUTOFF = '2019-04-01'  # conservative audit endpoint, not proven capture completeness
HORIZONS = (30, 60, 90)


def audit(conn, items, events, expected):
    conn.execute(f"CREATE VIEW receipt_items AS SELECT * FROM read_parquet({literal(items)})")
    conn.execute(f"CREATE VIEW receipt_events AS SELECT * FROM read_parquet({literal(events)})")
    total = results(conn, """SELECT count(*) AS items, count(DISTINCT case_id) AS keys
                             FROM receipt_items""")[0]
    event_total = results(conn, """SELECT count(*) AS events, count(DISTINCT event_id) AS keys
                                  FROM receipt_events""")[0]
    if total['items'] != total['keys'] or total['items'] != expected['items']:
        raise ValueError('Item count or identity does not reconcile')
    if event_total['events'] != event_total['keys'] or event_total['events'] != expected['events']:
        raise ValueError('Event count or identity does not reconcile')
    conn.execute(f"""
        CREATE TEMP TABLE receipt_screen AS
        WITH outcomes AS (
          SELECT case_id,
             min(event_timestamp) FILTER(WHERE activity='Record Goods Receipt' AND
                 event_timestamp<TIMESTAMP '{CUTOFF}') AS first_receipt,
             min(event_timestamp) FILTER(WHERE activity='Delete Purchase Order Item' AND
                 event_timestamp<TIMESTAMP '{CUTOFF}') AS first_deletion,
             min(event_timestamp) FILTER(WHERE activity='Cancel Goods Receipt' AND
                 event_timestamp<TIMESTAMP '{CUTOFF}') AS first_reversal
          FROM receipt_events GROUP BY case_id
        )
        SELECT i.case_id,i.created_at,i.purchase_document,i.vendor,i.company,i.workflow,i.spend_area,
          o.first_receipt,o.first_deletion,o.first_reversal,
          CASE
            WHEN creation_count<>1 OR created_at IS NULL THEN '01_ambiguous_creation'
            WHEN invalid_timestamps>0 OR pre_2018_events>0 OR
                 created_at<TIMESTAMP '{START}' OR created_at>=TIMESTAMP '{END}'
                 THEN '02_timestamp_review'
            WHEN distinct_documents<>1 OR distinct_item_ids<>1 OR distinct_companies<>1 OR
                 distinct_vendors<>1 OR distinct_workflows<>1 OR distinct_spend_areas<>1 OR
                 distinct_gr_based_flags<>1 OR distinct_goods_receipt_flags<>1 OR
                 nullif(trim(vendor),'') IS NULL OR nullif(trim(purchase_document),'') IS NULL
                 THEN '03_inconsistent_attributes'
            WHEN lower(coalesce(goods_receipt_required,''))<>'true' THEN '04_receipt_not_required'
            WHEN first_receipt<=created_at OR first_reversal<=created_at OR first_deletion<=created_at
                 THEN '05_outcome_before_or_at_creation'
            ELSE '06_screen_pass' END AS stage
        FROM receipt_items i LEFT JOIN outcomes o USING(case_id)
    """)
    stages = results(conn, "SELECT stage,count(*) AS items FROM receipt_screen GROUP BY stage ORDER BY stage")
    if sum(x['items'] for x in stages) != total['items']:
        raise ValueError('Screen counts do not reconcile')
    n_screen = sum(x['items'] for x in stages if x['stage']=='06_screen_pass')
    out = {}
    for days in HORIZONS:
        query = f"""
        SELECT *, CASE
            WHEN created_at + INTERVAL '{days} days'>=TIMESTAMP '{CUTOFF}'
                THEN 'immature'
            WHEN first_deletion IS NOT NULL AND (first_receipt IS NULL OR first_deletion<=first_receipt)
                THEN 'deletion_before_or_tied_receipt'
            WHEN first_reversal IS NOT NULL
                THEN 'reversal_observed'
            WHEN first_receipt IS NULL
                THEN 'no_recorded_receipt_unknown'
            WHEN first_receipt<=created_at+INTERVAL '{days} days'
                THEN 'receipt_within_horizon'
            ELSE 'observed_receipt_after_horizon'
          END AS outcome
        FROM receipt_screen WHERE stage='06_screen_pass'
        """
        summary = results(conn, f"""
            SELECT outcome,count(*) AS items,count(DISTINCT purchase_document) AS documents,
                count(DISTINCT vendor) AS vendors FROM ({query}) GROUP BY outcome ORDER BY outcome
        """)
        by_quarter = results(conn, f"""
            SELECT year(created_at) AS year,quarter(created_at) AS quarter,outcome,
                count(*) AS items FROM ({query}) GROUP BY ALL ORDER BY 1,2,3
        """)
        if sum(x['items'] for x in summary)!=n_screen or sum(x['items'] for x in by_quarter)!=n_screen:
            raise ValueError('Outcome counts do not reconcile')
        out[str(days)]={'outcomes':summary,'by_quarter':by_quarter}
    duration = results(conn, """SELECT count(*) AS items,
        count(DISTINCT purchase_document) AS documents,count(DISTINCT vendor) AS vendors,
        count(DISTINCT company) AS companies,
        round(quantile_cont(date_diff('second',created_at,first_receipt)/86400.0,0.5),2) AS median_days,
        round(quantile_cont(date_diff('second',created_at,first_receipt)/86400.0,0.9),2) AS p90_days
        FROM receipt_screen WHERE stage='06_screen_pass' AND first_receipt IS NOT NULL
        AND (first_deletion IS NULL OR first_deletion>first_receipt) AND first_reversal IS NULL
    """)[0]
    categories = results(conn, """SELECT spend_area,count(*) AS items FROM receipt_screen
        WHERE stage='06_screen_pass' GROUP BY spend_area ORDER BY items DESC""")
    return {'items':total['items'],'events':event_total['events'],'screen':stages,
            'horizons':out,'conditional_observed_receipt_duration':duration,
            'screened_spend_areas':categories,'decision_window':[START,END],
            'audit_cutoff_exclusive':CUTOFF,
            'limitations':[
                'Decision is recorded item creation, not an earlier supplier selection.',
                'Goods receipt is an ERP posting, not necessarily physical arrival or completion of the ordered quantity.',
                'No original contractual due date or quantity-complete outcome. User deadlines can only define future model questions about first posting.',
                'No receipt is unknown; log cutoff does not prove complete capture.',
                'Reversals and deletion before or tied with receipt are separate ambiguous/competing cases; excluding them creates a selected cohort.',
                'A receipt after the horizon establishes only a later first observed posting. No negative inference for unobserved receipts.',
                'Creation-time features and strictly prior history still need a new leakage and temporal maturity audit; anonymized values are not USD.',
                'One company and 2018 orders; all results are descriptive, not independent performance or production readiness.'
            ]}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,required=True)
    p.add_argument('--bpi-run',required=True)
    p.add_argument('--memory-gb',type=int,choices=range(1,9),default=3)
    p.add_argument('--threads',type=int,choices=range(1,9),default=2)
    args=p.parse_args()
    root=args.root.resolve()
    try:
        source, report, report_hash = open_run(root,'bpi',args.bpi_run,DOI,('events.parquet','items.parquet'))
        if report.get('source',{}).get('sha256')!=BPI.digest:
            raise ValueError('Official source fingerprint mismatch')
        run=root/'data'/'processed'/'receipt_qualification'/uuid4().hex[:12]
        conn=make_connection(run,args.memory_gb,args.threads)
        try:
            output=audit(conn,source/'items.parquet',source/'events.parquet',report['observed'])
            output |= {'status':'qualification only, no training','bpi_run':args.bpi_run,
                       'source_sha256':BPI.digest,'input_report_sha256':report_hash,
                       'code_sha256':digest_file(Path(__file__)),'created_at_utc':now()}
            write_json(run/'receipt_qualification_report.json',output)
        finally:
            conn.close()
        print('Receipt qualification:',run/'receipt_qualification_report.json')
        print('Observed conditional durations:',output['conditional_observed_receipt_duration'])
        for days, result in output['horizons'].items():
            print(days,'days:',{x['outcome']:x['items'] for x in result['outcomes']})
    except Exception as exc:
        print('Receipt qualification stopped:',exc,file=sys.stderr)
        return 1
    return 0


if __name__=='__main__':
    raise SystemExit(main())

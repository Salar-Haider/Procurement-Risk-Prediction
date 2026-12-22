"""Synthetic fixtures verify audit logic, not model performance."""
import duckdb
import pytest
from src.dataset_qualification.receipt_probe import audit


def fixture(conn, tmp_path):
    conn.execute("""CREATE TABLE items AS
       SELECT case_id, TIMESTAMP '2018-01-01' AS created_at,
         case_id AS purchase_document, 'vendor' AS vendor, 'company' AS company,
         'workflow' AS workflow, 'area' AS spend_area, 1 AS creation_count,
         0 AS invalid_timestamps, 0 AS pre_2018_events, 1 AS distinct_documents,
         1 AS distinct_item_ids, 1 AS distinct_companies, 1 AS distinct_vendors,
         1 AS distinct_workflows, 1 AS distinct_spend_areas, 1 AS distinct_gr_based_flags,
         1 AS distinct_goods_receipt_flags, 'true' AS goods_receipt_required
       FROM (VALUES ('early'),('late'),('missing'),('deleted'),('reversed'),
                    ('same'),('nonrequired'),('late_after_cutoff')) t(case_id)
    """)
    conn.execute("UPDATE items SET goods_receipt_required='false' WHERE case_id='nonrequired'")
    conn.execute("""CREATE TABLE events AS SELECT row_number() OVER() AS event_id,
        case_id,activity,CAST(stamp AS TIMESTAMP) AS event_timestamp
        FROM (VALUES
          ('early','Record Goods Receipt','2018-01-31'),
          ('late','Record Goods Receipt','2018-02-01'),
          ('deleted','Delete Purchase Order Item','2018-01-03'),
          ('deleted','Record Goods Receipt','2018-01-05'),
          ('reversed','Record Goods Receipt','2018-01-05'),
          ('reversed','Cancel Goods Receipt','2018-01-06'),
          ('same','Record Goods Receipt','2018-01-01'),
          ('nonrequired','Record Goods Receipt','2018-01-03'),
          ('late_after_cutoff','Record Goods Receipt','2019-04-01')
        ) t(case_id,activity,stamp)""")
    items=tmp_path/'items.parquet'
    events=tmp_path/'events.parquet'
    conn.execute("COPY items TO ?", [str(items)])
    conn.execute("COPY events TO ?", [str(events)])
    return items, events


def test_separate_competing_unknown_and_exact_horizon(tmp_path):
    conn=duckdb.connect()
    try:
        items,events=fixture(conn,tmp_path)
        result=audit(conn,items,events,{'items':8,'events':9})
        counts={x['outcome']:x['items'] for x in result['horizons']['30']['outcomes']}
        assert counts=={'deletion_before_or_tied_receipt':1,
                        'no_recorded_receipt_unknown':2,
                        'observed_receipt_after_horizon':1,
                        'receipt_within_horizon':1,'reversal_observed':1}
        screen={x['stage']:x['items'] for x in result['screen']}
        assert screen=={'04_receipt_not_required':1,'05_outcome_before_or_at_creation':1,
                        '06_screen_pass':6}
        assert result['conditional_observed_receipt_duration']['items']==2
        assert {x['outcome']:x['items'] for x in result['horizons']['60']['outcomes']}['receipt_within_horizon']==2
    finally:
        conn.close()


def test_fails_on_nonreconciling_manifest(tmp_path):
    conn=duckdb.connect()
    try:
        items,events=fixture(conn,tmp_path)
        with pytest.raises(ValueError,match='Item count'):
            audit(conn,items,events,{'items':9,'events':9})
    finally:
        conn.close()

"""BPI item-level first explicit invoice resolution experimental target."""
from pathlib import Path
from src.data_pipeline.ith_audit import literal, one, many
from .common import BPI_FEATURES, clean_cat, prior_counts, write_splits

FEATURE_CATS=("workflow","spend_area","sub_spend_area","document_type","item_type","document_category",
              "gr_based_invoice","goods_receipt_required")
SUPPORTED = """((workflow='3-way match, invoice before GR' AND lower(gr_based_invoice)='false' AND lower(goods_receipt_required)='true')
    OR (workflow='3-way match, invoice after GR' AND lower(gr_based_invoice)='true' AND lower(goods_receipt_required)='true')
    OR (workflow='2-way match' AND lower(gr_based_invoice)='false' AND lower(goods_receipt_required)='false'))"""
RESOLUTION = "'Cancel Invoice Receipt','Clear Invoice'"
COMPETING = "'Record Invoice Receipt','Record Subsequent Invoice','Cancel Subsequent Invoice','Delete Purchase Order Item'"


def build_bpi(conn, path: Path, source: dict, out: Path) -> dict:
    conn.execute(f"CREATE VIEW bpi_items_src AS SELECT * FROM read_parquet({literal(path/'items.parquet')})")
    conn.execute(f"CREATE VIEW bpi_events_src AS SELECT * FROM read_parquet({literal(path/'events.parquet')})")
    ni=one(conn,"SELECT count(*) AS n,count(DISTINCT case_id) AS k FROM bpi_items_src")
    ne=one(conn,"SELECT count(*) AS n,count(DISTINCT event_id) AS k FROM bpi_events_src")
    if ni["n"]!=ni["k"] or ni["n"]!=source["observed"]["items"] or ne["n"]!=ne["k"] or ne["n"]!=source["observed"]["events"]:
        raise ValueError("BPI input report does not reconcile")
    # Earliest invoice receipt is an observable decision event. Count all
    # candidate events at that timestamp and never use ordering within a tie.
    cats=", ".join(f"min({clean_cat('e.'+c)}) AS {c}" for c in FEATURE_CATS)
    conn.execute(f"""CREATE TEMP TABLE bpi_at_receipt AS
        SELECT i.case_id, i.created_at, i.first_ir AS decision_at,
            i.creation_count,i.invalid_timestamps,i.first_event,
            count(e.event_id) AS receipt_rows,
            min({clean_cat('e.purchase_document')}) AS document_at_receipt,
            min({clean_cat('e.vendor')}) AS vendor_at_receipt,
            min({clean_cat('e.company')}) AS company_at_receipt,
            i.purchase_document AS creation_document,i.vendor AS creation_vendor,i.company AS creation_company,
            {cats}
        FROM bpi_items_src i LEFT JOIN bpi_events_src e
          ON i.case_id=e.case_id AND e.activity='Record Invoice Receipt' AND i.first_ir=e.event_timestamp
        GROUP BY i.case_id,i.created_at,i.first_ir,i.creation_count,i.invalid_timestamps,i.first_event,
             i.purchase_document,i.vendor,i.company""")
    conn.execute(f"""CREATE TEMP TABLE bpi_sequence AS
        SELECT r.case_id, count(*) FILTER(WHERE e.event_timestamp<=r.decision_at AND
          e.activity IN ({RESOLUTION},'Record Subsequent Invoice','Cancel Subsequent Invoice','Delete Purchase Order Item')) AS early_outcome_or_competitor,
          min(e.event_timestamp) FILTER(WHERE e.event_timestamp>r.decision_at AND e.activity IN ({RESOLUTION})) AS first_resolution,
          min(e.event_timestamp) FILTER(WHERE e.event_timestamp>r.decision_at AND e.activity IN ({COMPETING})) AS first_competing,
          count(*) FILTER(WHERE e.event_timestamp<r.decision_at AND e.activity='Record Goods Receipt') AS prior_goods_receipts,
          count(*) FILTER(WHERE e.event_timestamp<r.decision_at AND e.activity='Cancel Goods Receipt') AS prior_goods_receipt_reversals,
          count(*) FILTER(WHERE e.event_timestamp<r.decision_at AND e.activity='Change Price') AS prior_price_changes,
          count(*) FILTER(WHERE e.event_timestamp<r.decision_at AND e.activity='Change Quantity') AS prior_quantity_changes,
          count(*) FILTER(WHERE e.event_timestamp<r.decision_at AND e.activity='Remove Payment Block') AS prior_payment_blocks_removed,
          count(*) FILTER(WHERE e.event_timestamp<=r.decision_at AND (
             e.purchase_document IS DISTINCT FROM r.document_at_receipt OR
             e.vendor IS DISTINCT FROM r.vendor_at_receipt OR e.company IS DISTINCT FROM r.company_at_receipt)) AS inconsistent_prior_id
        FROM bpi_at_receipt r LEFT JOIN bpi_events_src e USING(case_id)
        GROUP BY r.case_id""")
    conn.execute(f"""CREATE TEMP TABLE bpi_resolution AS
        SELECT s.case_id,count(e.event_id) AS resolution_rows,
           count(e.event_id) FILTER(WHERE e.activity='Cancel Invoice Receipt') AS cancellation_rows,
           count(e.event_id) FILTER(WHERE e.activity='Clear Invoice') AS clearance_rows,
           count(e.event_id) FILTER(WHERE e.purchase_document IS DISTINCT FROM r.document_at_receipt
             OR e.vendor IS DISTINCT FROM r.vendor_at_receipt OR e.company IS DISTINCT FROM r.company_at_receipt) AS inconsistent_resolution_id
        FROM bpi_sequence s JOIN bpi_at_receipt r USING(case_id)
        LEFT JOIN bpi_events_src e ON s.case_id=e.case_id AND s.first_resolution=e.event_timestamp
              AND e.activity IN ({RESOLUTION})
        GROUP BY s.case_id""")
    # Eligibility rules use a strictly defined endpoint; no cancellation absence
    # is a negative label. A later cancellation following clearance is outside this task.
    conn.execute(f"""CREATE TEMP TABLE bpi_screen3 AS
       SELECT r.*,s.first_resolution AS label_at,
          s.prior_goods_receipts,s.prior_goods_receipt_reversals,s.prior_price_changes,
          s.prior_quantity_changes,s.prior_payment_blocks_removed,
          (z.cancellation_rows=1)::INTEGER AS target_first_resolution_cancelled,
          CASE WHEN r.creation_count<>1 OR r.created_at IS NULL OR r.invalid_timestamps>0
              OR r.first_event<TIMESTAMP '2018-01-01' THEN '01_creation_or_timestamp_review'
             WHEN r.decision_at IS NULL THEN '02_no_invoice_receipt'
             WHEN r.receipt_rows<>1 OR r.decision_at<=r.created_at THEN '03_ambiguous_receipt'
             WHEN r.decision_at<TIMESTAMP '2018-01-01' OR r.decision_at>=TIMESTAMP '2019-01-01'
               THEN '04_outside_2018_decisions'
             WHEN NOT coalesce(({SUPPORTED}),false) THEN '05_unsupported_workflow'
             WHEN r.document_at_receipt IS NULL OR r.vendor_at_receipt IS NULL OR r.company_at_receipt IS NULL
               OR r.creation_document IS DISTINCT FROM r.document_at_receipt
               OR r.creation_vendor IS DISTINCT FROM r.vendor_at_receipt
               OR r.creation_company IS DISTINCT FROM r.company_at_receipt
               OR s.inconsistent_prior_id>0 THEN '06_ambiguous_identity'
             WHEN s.early_outcome_or_competitor>0 THEN '07_prior_resolution_or_competitor'
             WHEN s.first_resolution IS NULL OR s.first_resolution>r.decision_at+INTERVAL '90 days'
               OR s.first_resolution>=TIMESTAMP '2019-04-01' THEN '08_unobserved_or_outside_resolution_window'
             WHEN z.resolution_rows<>1 OR z.inconsistent_resolution_id>0
                OR s.first_competing<=s.first_resolution THEN '09_ambiguous_resolution_or_competing_event'
             ELSE '10_resolved' END AS screen_stage
       FROM bpi_at_receipt r JOIN bpi_sequence s USING(case_id) JOIN bpi_resolution z USING(case_id)""")
    stages=many(conn,"SELECT screen_stage,count(*) AS items FROM bpi_screen3 GROUP BY 1 ORDER BY 1")
    if sum(c["items"] for c in stages)!=ni["n"]:
        raise ValueError("BPI Phase 3 screen does not reconcile")
    conn.execute("""CREATE TEMP TABLE bpi_decisions AS
        SELECT sha256('bpi-case:'||case_id) AS row_key,
          sha256('bpi-document:'||document_at_receipt) AS group_key,
          sha256('bpi-vendor:'||vendor_at_receipt) AS supplier_key,
          decision_at,label_at,target_first_resolution_cancelled,workflow,spend_area,sub_spend_area,
          document_type,item_type,document_category,gr_based_invoice,goods_receipt_required,
          month(decision_at) AS receipt_month,date_diff('day',created_at,decision_at) AS order_to_receipt_days,
          prior_goods_receipts,prior_goods_receipt_reversals,prior_price_changes,prior_quantity_changes,
          prior_payment_blocks_removed
        FROM bpi_screen3 WHERE screen_stage='10_resolved'""")
    # Only resolved outcomes with resolution before the next decision day enter
    # history. Eligibility before/at that resolution depends on no later events.
    # No blanket future case attribute consistency criterion is used.
    conn.execute("""CREATE TEMP TABLE bpi_history AS
        SELECT supplier_key,group_key,label_at AS history_at,1 AS history_count,
          target_first_resolution_cancelled AS history_positive FROM bpi_decisions""")
    prior_counts(conn,"bpi_decisions","bpi_history","bpi_prior")
    conn.execute("""CREATE TEMP TABLE bpi_experimental AS
       SELECT d.*,h.prior_count AS supplier_prior_resolutions,h.prior_positive AS supplier_prior_cancellations,
          CASE WHEN h.prior_count>0 THEN h.prior_positive::DOUBLE/h.prior_count END AS supplier_prior_cancel_rate,
          1 AS supplier_identified
       FROM bpi_decisions d JOIN bpi_prior h USING(row_key)""")
    observed=one(conn,"""SELECT count(*) AS candidates,
           count(*) FILTER(WHERE target_first_resolution_cancelled=1) AS cancellation,
           count(*) FILTER(WHERE target_first_resolution_cancelled=0) AS clearance FROM bpi_experimental""")
    if observed["cancellation"]+observed["clearance"]!=observed["candidates"]:
        raise ValueError("BPI resolution label count mismatch")
    result=write_splits(conn,"bpi_experimental",out,BPI_FEATURES,("target_first_resolution_cancelled",),
           "2018-07-01","2018-10-01","2019-04-01")
    return {"status":"experimental - conditional on a uniquely observed first item resolution within 90 days",
            "all_input_items":ni["n"],"first_failed_screen":stages,"before_partition":observed,
            "target_contract":{"prediction_time":"first unique recorded invoice receipt",
             "decision_cohort":"2018 (calendar year), three invoice receipt workflows only",
             "positive":"first unambiguous subsequent resolution is Cancel Invoice Receipt within 90 days",
             "negative":"first unambiguous subsequent resolution is Clear Invoice within 90 days",
             "horizon_days":90,"exclude":"no resolution, competing repeat/subsequent invoice, deletion, identity conflict, tied resolution before or at decision or resolution",
             "label_available_proxy":"recorded resolution timestamp"},
            "split":result,
            "limitations":["Conditional on resolving within 90 days with no earlier competing event, not risk for all orders or all invoices.",
                           "Item-level event endpoint; no invoice identifier permits financial pairing.",
                           "Excludes consignment (no invoice at PO level), pre-creation/tied or ambiguous resolution, and unresolved cases. Future selection changes cohort.",
                           "Supplier history uses prior recorded selected resolutions, same-day and same document excluded; source is a single company's event log.",
                           "No monetary fields; anonymized cumulative worth is not actual spend. No future same-time event order inferred."]}

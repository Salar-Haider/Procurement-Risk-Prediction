"""Phase 2.6 feasibility screens over completed local runs; not model labels."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
from uuid import uuid4

from .ith_audit import literal, one, many
from .pipeline import make_connection, now, write_json

ITH_LOW = "2016-01-01"
ITH_CUTOFF = "2023-12-31"  # conservative common window, not a verified reporting cutoff
BPI_LOW = "2018-01-01"
BPI_HORIZONS = (90, 180, 365)


def open_run(root: Path, dataset: str, run_id: str, expected_doi: str,
             required: tuple[str, ...]) -> tuple[Path, dict, str]:
    if not re.fullmatch(r"[0-9a-f]{12}", run_id):
        raise ValueError(f"Invalid {dataset} run ID: expected 12 lowercase hex digits")
    path = root / "data" / "processed" / dataset / run_id
    raw = (path / "report.json").read_bytes()
    report = json.loads(raw)
    if report.get("doi") != expected_doi or report.get("dataset") is None:
        raise ValueError(f"{dataset} report does not identify the expected dataset")
    for name in required:
        if not (path / name).is_file():
            raise FileNotFoundError(f"Completed {dataset} run missing {name}")
    return path, report, hashlib.sha256(raw).hexdigest()


def ith_screen(conn, path: Path, report: dict) -> dict:
    conn.execute(f"CREATE VIEW ith_input AS SELECT * FROM read_parquet({literal(path / 'award_audit.parquet')})")
    total = one(conn, "SELECT count(*) AS n, count(DISTINCT (cig,id_aggiudicazione)) AS keys FROM ith_input")
    if total["n"] != total["keys"] or total["n"] != report["award_coverage"]["unique_awards"]:
        raise ValueError("ITH award spine does not reconcile to prior report")
    # Mutually exclusive stages; no post-decision child columns are predictors.
    conn.execute(f"""
        CREATE VIEW ith_screen AS
        SELECT *, CASE
            WHEN NOT coalesce(unique_tender_match,false) THEN '01_no_unique_tender'
            WHEN publication_year IS NULL OR publication_year NOT BETWEEN 2016 AND 2023 THEN '02_publication_year'
            WHEN start_rows<>1 OR end_rows<>1 THEN '03_no_unique_start_or_end'
            WHEN award_date IS NULL OR actual_start IS NULL OR recorded_deadline IS NULL OR actual_end IS NULL THEN '04_missing_dates'
            WHEN award_date < DATE '{ITH_LOW}' OR award_date > DATE '{ITH_CUTOFF}'
              OR actual_start < DATE '{ITH_LOW}' OR actual_start > DATE '{ITH_CUTOFF}'
              OR recorded_deadline < DATE '{ITH_LOW}' OR recorded_deadline > DATE '{ITH_CUTOFF}'
              OR actual_end < DATE '{ITH_LOW}' OR actual_end > DATE '{ITH_CUTOFF}'
              THEN '05_outside_screen_window'
            WHEN year(award_date)<publication_year OR actual_start<award_date
              OR recorded_deadline<actual_start OR actual_end<actual_start THEN '06_inconsistent_chronology'
            ELSE '07_screen_pass'
        END AS screen_stage,
        date_diff('day', recorded_deadline, actual_end) AS days_relative_to_recorded_deadline
        FROM ith_input
    """)
    stages = many(conn, "SELECT screen_stage, count(*) AS awards FROM ith_screen GROUP BY 1 ORDER BY 1")
    metrics = """count(*) AS candidate_awards,
        count(*) FILTER(WHERE days_relative_to_recorded_deadline>0) AS after_recorded_deadline,
        count(*) FILTER(WHERE days_relative_to_recorded_deadline<=0) AS on_or_before_recorded_deadline,
        count(*) FILTER(WHERE days_relative_to_recorded_deadline>30) AS more_than_30_days_after,
        count(*) FILTER(WHERE days_relative_to_recorded_deadline>90) AS more_than_90_days_after,
        count(*) FILTER(WHERE award_amount>0 AND isfinite(award_amount)) AS positive_finite_award_amount,
        count(*) FILTER(WHERE economic_operator_rows>0) AS observed_operator,
        count(*) FILTER(WHERE variants_rows>0) AS observed_modification,
        count(*) FILTER(WHERE suspensions_rows>0) AS observed_suspension,
        count(*) FILTER(WHERE testing_rows>0) AS observed_testing,
        count(*) FILTER(WHERE economic_frame_rows>0) AS observed_economic_frame"""
    passed = one(conn, f"SELECT {metrics} FROM ith_screen WHERE screen_stage='07_screen_pass'")
    cohorts = many(conn, f"""SELECT publication_year, cpv_division, {metrics}
        FROM ith_screen WHERE screen_stage='07_screen_pass'
        GROUP BY 1,2 ORDER BY 1,2""")
    if sum(x["awards"] for x in stages) != total["n"] or (
        passed["after_recorded_deadline"] + passed["on_or_before_recorded_deadline"] != passed["candidate_awards"]
    ) or sum(x["candidate_awards"] for x in cohorts) != passed["candidate_awards"]:
        raise ValueError("ITH eligibility counts do not reconcile")
    return {"input_awards": total["n"], "first_failed_screen": stages,
            "window": [ITH_LOW, ITH_CUTOFF], "candidate_observations": passed,
            "by_publication_year_cpv": cohorts,
            "limitations": [
                "This conservative 2016–2023 screen requires completed contracts with recorded award, start, deadline and end dates; it is not an unbiased population.",
                "The recorded deadline may be revised; the original award-time deadline and historical feature availability are not proven.",
                "Unknown completion, missing child observations and out-of-window data are excluded, not assigned negative labels.",
                "Modification, suspension and testing row presence are coverage only; cost/quality labels remain unsupported until semantics and observation completeness are validated."
            ]}


def bpi_screen(conn, path: Path, report: dict) -> dict:
    conn.execute(f"CREATE VIEW bpi_input_items AS SELECT * FROM read_parquet({literal(path / 'items.parquet')})")
    conn.execute(f"CREATE VIEW bpi_input_events AS SELECT * FROM read_parquet({literal(path / 'events.parquet')})")
    totals = one(conn, """SELECT count(*) AS n, count(DISTINCT case_id) AS keys FROM bpi_input_items""")
    event_totals = one(conn, """SELECT count(*) AS events, count(DISTINCT event_id) AS keys,
        max(event_timestamp) AS last_recorded_event FROM bpi_input_events""")
    if (totals["keys"] != totals["n"] or totals["n"] != report["observed"]["items"] or
        event_totals["events"] != event_totals["keys"] or
        event_totals["events"] != report["observed"]["events"]):
        raise ValueError("BPI input Parquet counts do not reconcile to prior report")
    # Use explicit event names only. Preserve ties at creation as ambiguous.
    conn.execute(f"""
        CREATE TEMP TABLE bpi_screen AS
        WITH outcomes AS (
            SELECT i.case_id,
                count(*) FILTER(WHERE e.activity IN ('Cancel Invoice Receipt','Cancel Subsequent Invoice')
                    AND e.event_timestamp<=i.created_at) AS at_or_before_creation,
                min(e.event_timestamp) FILTER(WHERE e.activity IN ('Cancel Invoice Receipt','Cancel Subsequent Invoice')
                    AND e.event_timestamp>i.created_at) AS first_cancel_after_creation
            FROM bpi_input_items i LEFT JOIN bpi_input_events e USING(case_id)
            GROUP BY i.case_id
        )
        SELECT i.created_at,i.last_event,i.workflow,i.spend_area,o.first_cancel_after_creation,
            CASE
                WHEN creation_count<>1 OR created_at IS NULL THEN '01_ambiguous_creation'
                WHEN invalid_timestamps>0 OR pre_2018_events>0 OR created_at<TIMESTAMP '{BPI_LOW}' THEN '02_timestamp_review'
                WHEN distinct_documents<>1 OR distinct_item_ids<>1 OR distinct_companies<>1
                  OR distinct_vendors<>1 OR distinct_workflows<>1 OR distinct_spend_areas<>1
                  OR distinct_gr_based_flags<>1 OR distinct_goods_receipt_flags<>1 THEN '03_inconsistent_attributes'
                WHEN first_gr<created_at OR first_ir<created_at OR first_clear<created_at
                  OR o.at_or_before_creation>0 THEN '04_outcome_before_or_at_creation'
                ELSE '05_screen_pass'
            END AS screen_stage
        FROM bpi_input_items i JOIN outcomes o USING(case_id)
    """)
    stages = many(conn, "SELECT screen_stage,count(*) AS items FROM bpi_screen GROUP BY 1 ORDER BY 1")
    if sum(x["items"] for x in stages) != totals["n"]:
        raise ValueError("BPI item screen changed the number of items")
    cutoff = event_totals["last_recorded_event"]
    if cutoff is None:
        raise ValueError("BPI has no observed event timestamp")
    horizons = []
    for days in BPI_HORIZONS:
        query = f"""
            WITH eligible AS (
                SELECT *, created_at + INTERVAL '{days} days' AS window_end
                FROM bpi_screen WHERE screen_stage='05_screen_pass'
            )
            SELECT count(*) AS screened_items,
                count(*) FILTER(WHERE window_end<=TIMESTAMP {literal(str(cutoff))}) AS within_log_window,
                count(*) FILTER(WHERE window_end>TIMESTAMP {literal(str(cutoff))}) AS administratively_immature,
                count(*) FILTER(WHERE window_end<=TIMESTAMP {literal(str(cutoff))}
                    AND first_cancel_after_creation<=window_end) AS cancellation_observed,
                count(*) FILTER(WHERE window_end<=TIMESTAMP {literal(str(cutoff))}
                    AND (first_cancel_after_creation IS NULL OR first_cancel_after_creation>window_end)) AS no_cancellation_observed,
                count(*) FILTER(WHERE window_end<=TIMESTAMP {literal(str(cutoff))}
                    AND (first_cancel_after_creation IS NULL OR first_cancel_after_creation>window_end)
                    AND last_event>=window_end) AS noncancelled_with_event_at_or_after_window,
                count(*) FILTER(WHERE window_end<=TIMESTAMP {literal(str(cutoff))}
                    AND (first_cancel_after_creation IS NULL OR first_cancel_after_creation>window_end)
                    AND last_event<window_end) AS noncancelled_last_event_before_window
            FROM eligible
        """
        counts = one(conn, query)
        if (counts["screened_items"] != counts["within_log_window"]+counts["administratively_immature"]
            or counts["within_log_window"] != counts["cancellation_observed"]+counts["no_cancellation_observed"]
            or counts["no_cancellation_observed"] != counts["noncancelled_with_event_at_or_after_window"]+counts["noncancelled_last_event_before_window"]):
            raise ValueError("BPI horizon counts do not reconcile")
        # Fixed horizons are sensitivity checks, not chosen targets.
        cohorts = many(conn, f"""
            WITH eligible AS (
                SELECT *, created_at + INTERVAL '{days} days' AS window_end
                FROM bpi_screen WHERE screen_stage='05_screen_pass'
            )
            SELECT year(created_at) AS creation_year, workflow, spend_area,
                count(*) AS screened_items,
                count(*) FILTER(WHERE window_end<=TIMESTAMP {literal(str(cutoff))}) AS within_log_window,
                count(*) FILTER(WHERE window_end<=TIMESTAMP {literal(str(cutoff))}
                    AND first_cancel_after_creation<=window_end) AS cancellation_observed
            FROM eligible GROUP BY 1,2,3 ORDER BY 1,2,3
        """)
        if any(sum(c[k] for c in cohorts) != counts[k] for k in
               ("screened_items", "within_log_window", "cancellation_observed")):
            raise ValueError("BPI horizon cohort counts do not reconcile")
        horizons.append({"days": days, **counts, "by_year_workflow_spend_area": cohorts})
    return {"input_items": totals["n"], "input_events": event_totals["events"],
            "latest_log_event": cutoff, "first_failed_screen": stages, "horizon_sensitivity": horizons,
            "limitations": [
                "Cancellation means an explicitly recorded Cancel Invoice Receipt or Cancel Subsequent Invoice activity strictly after creation; it is not proven fraud, nonpayment or monetary loss.",
                "The latest recorded event bounds the administrative window but does not prove uninterrupted observation for every case.",
                "Absence of a cancellation is only absence in the log; the last-event diagnostic is not a rule to select future-known features or establish true negatives.",
                "Selected cases exclude ambiguous timestamps and varying attributes; resulting counts may reflect selection bias. Pre-creation requisitions alone do not trigger exclusion.",
                "The 90/180/365-day windows are feasibility scenarios, not approved prediction horizons. No contractual deadline is supplied."
            ]}


def run(root: Path, ith_run: str, bpi_run: str, memory_gb: int = 3, threads: int = 2) -> Path:
    ith_path, ith_report, ith_hash = open_run(root, "ith", ith_run, "10.5281/zenodo.12179651", ("award_audit.parquet",))
    bpi_path, bpi_report, bpi_hash = open_run(root, "bpi", bpi_run, "10.4121/uuid:d06aff4b-79f0-45e6-8ec8-e19730c248f1",
                                             ("events.parquet", "items.parquet"))
    out = root / "data" / "processed" / "eligibility" / uuid4().hex[:12]
    conn = make_connection(out, memory_gb, threads)
    try:
        print("Auditing ITH candidate contract completion dates (existing Parquet)...", flush=True)
        ith = ith_screen(conn, ith_path, ith_report)
        print("Auditing BPI candidate invoice cancellation horizons (existing Parquet)...", flush=True)
        bpi = bpi_screen(conn, bpi_path, bpi_report)
        report = {"status": "candidate feasibility only; no model labels or training",
                  "created_at_utc": now(), "ith_run": ith_run, "bpi_run": bpi_run,
                  "ith_input_report_sha256": ith_hash, "bpi_input_report_sha256": bpi_hash,
                  "memory_gb": memory_gb, "threads": threads, "ith": ith, "bpi": bpi}
        result = out / "eligibility_report.json"
        write_json(result, report)
        print(f"ITH candidate completed awards: {ith['candidate_observations']['candidate_awards']:,}")
        for h in bpi["horizon_sensitivity"]:
            print(f"BPI {h['days']} days: {h['within_log_window']:,} within log window, {h['cancellation_observed']:,} observed cancellations")
        print(f"Eligibility audit complete: {result}", flush=True)
        return result
    finally:
        conn.close()


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--ith-run", required=True)
    p.add_argument("--bpi-run", required=True)
    p.add_argument("--memory-gb", type=int, choices=range(1, 9), default=3)
    p.add_argument("--threads", type=int, choices=range(1, 9), default=2)
    args = p.parse_args()
    try:
        run(args.root.resolve(), args.ith_run, args.bpi_run, args.memory_gb, args.threads)
    except Exception as exc:
        print(f"Eligibility audit stopped: {exc}", file=sys.stderr)
        print("Existing source data were not modified. No model was trained.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

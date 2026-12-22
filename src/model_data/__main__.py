"""Build Phase 3 candidate feature datasets from explicit completed run IDs."""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
from uuid import uuid4

from src.data_pipeline.eligibility import open_run
from src.data_pipeline.pipeline import make_connection, write_json, now
from .ith import build_ith, assess_secondary
from .bpi import build_bpi


def run(root: Path, eligibility_run: str, memory_gb: int=3, threads: int=2) -> Path:
    if not re.fullmatch("[0-9a-f]{12}",eligibility_run):
        raise ValueError("Eligibility run ID must be 12 hex digits")
    evidence=(root/"data/processed/eligibility"/eligibility_run/"eligibility_report.json").read_bytes()
    verified=json.loads(evidence)
    ith_path,ith_report,ith_hash=open_run(root,"ith",verified["ith_run"],"10.5281/zenodo.12179651",
        ("award_audit.parquet","tender_notice.parquet","economic_operator.parquet","variants.parquet",
         "suspensions.parquet","economic_frame.parquet","testing.parquet"))
    bpi_path,bpi_report,bpi_hash=open_run(root,"bpi",verified["bpi_run"],"10.4121/uuid:d06aff4b-79f0-45e6-8ec8-e19730c248f1",
        ("events.parquet","items.parquet"))
    if ith_hash!=verified["ith_input_report_sha256"] or bpi_hash!=verified["bpi_input_report_sha256"]:
        raise ValueError("Input report hash mismatch; do not mix data runs")
    if verified["status"]!="candidate feasibility only; no model labels or training":
        raise ValueError("Expected a completed Phase 2 eligibility report")
    out=root/"data/processed/model_data"/uuid4().hex[:12]
    # Separate connections avoid name collisions and release spill files/memory.
    conn=make_connection(out,memory_gb,threads)
    try:
        print("Building ITH recorded-deadline candidate features and temporal splits...",flush=True)
        ith=build_ith(conn,ith_path,ith_report,verified["ith"],out)
        print("Auditing secondary contract outcomes...",flush=True)
        ith["secondary_outcomes"]=assess_secondary(conn,ith_path)
    finally:
        conn.close()
    conn=make_connection(out/"bpi_work",memory_gb,threads)
    try:
        print("Building BPI first-invoice-resolution candidate and strictly prior supplier history...",flush=True)
        bpi=build_bpi(conn,bpi_path,bpi_report,out)
    finally:
        conn.close()
    report={"status":"experimental prepared datasets; no training or deployment approval",
            "created_at_utc":now(),"eligibility_run":eligibility_run,
            "eligibility_report_sha256":hashlib.sha256(evidence).hexdigest(),
            "ith_run":verified["ith_run"],"bpi_run":verified["bpi_run"],
            "ith_input_report_sha256":ith_hash,"bpi_input_report_sha256":bpi_hash,
            "memory_gb":memory_gb,"threads":threads,"ith":ith,"bpi":bpi}
    for k in ("ith","bpi"):
        print(k.upper(),flush=True)
        for c in report[k]["split"]["partitions"]:
            print(f"  {c['partition']}: {c['rows']:,} rows, {c['positive']:,} positives",flush=True)
    # Report is the completion marker; do not train from partial directories.
    target=out/"phase3_report.json"
    write_json(target,report)
    print(f"Phase 3 preparation complete: {target}",flush=True)
    print("No model trained. Share only phase3_report.json; keep local Parquet private.",flush=True)
    return target


def main() -> int:
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--eligibility-run",required=True)
    p.add_argument("--memory-gb",type=int,choices=range(1,9),default=3)
    p.add_argument("--threads",type=int,choices=range(1,9),default=2)
    a=p.parse_args()
    try:
        run(a.root.resolve(),a.eligibility_run,a.memory_gb,a.threads)
    except Exception as exc:
        print(f"Phase 3 preparation stopped: {exc}",file=sys.stderr)
        print("Source data unchanged. A directory without phase3_report.json is incomplete. No model trained.",file=sys.stderr)
        return 1
    return 0

if __name__=="__main__":
    raise SystemExit(main())

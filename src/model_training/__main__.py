"""Phase 4 CPU-only experiment runner. No production promotion."""
from __future__ import annotations
import argparse
import importlib.metadata
import os
from pathlib import Path
import platform
import sys
import time
from datetime import datetime, timezone
from threading import Event, Thread
from uuid import uuid4

def parse(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--model-data-run",required=True)
    p.add_argument("--threads",type=int,choices=range(1,9),default=2)
    p.add_argument("--seed",type=int,default=42)
    p.add_argument("--high-review",type=float,default=.10)
    p.add_argument("--total-review",type=float,default=.30)
    p.add_argument("--bootstrap",type=int,choices=range(20,501),default=100)
    p.add_argument("--skip-learning-curves",action="store_true")
    a=p.parse_args(argv)
    if not 0<a.high_review<a.total_review<1 or not 0<=a.seed<2**31:
        p.error("Require 0 < high-review < total-review < 1 and nonnegative seed < 2^31")
    return a

def run(args, *, smoke=False):
    # Override remote trackers and parallelism before importing model libraries.
    for key in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS","NUMEXPR_NUM_THREADS"):
        os.environ[key]=str(args.threads)
    os.environ["MLFLOW_ENABLE_TELEMETRY"]="false"
    os.environ["CUDA_VISIBLE_DEVICES"]="-1"
    import mlflow
    import psutil
    from threadpoolctl import threadpool_limits
    from .data import load_source,sha256
    from .experiment import develop,evaluate,write_json
    root=args.root.resolve()
    started=time.perf_counter()
    process=psutil.Process()
    peak=[process.memory_info().rss]
    stop=Event()
    def monitor():
        while not stop.wait(.25):
            peak[0]=max(peak[0],process.memory_info().rss)
    watcher=Thread(target=monitor,daemon=True)
    watcher.start()
    try:
        with threadpool_limits(limits=args.threads):
            source,source_hash,frames=load_source(root,args.model_data_run,args.threads)
            out=root/"data/processed/experiments"/uuid4().hex[:12]
            out.mkdir(parents=True,exist_ok=False)
            print(f"Experimental run: {out}",flush=True)
            mlflow.set_tracking_uri("sqlite:///"+(out/"mlflow.db").as_posix())
            exp=mlflow.create_experiment("procurement_phase4",artifact_location=(out/"mlflow_artifacts").as_uri())
            mlflow.set_experiment(experiment_id=exp)
            # Explicit local file tracking URI and artifact location. No server needed.
            package_versions={}
            for pkg in ("numpy","pandas","scipy","scikit-learn","duckdb","joblib","catboost","xgboost-cpu","xgboost","lightgbm","mlflow","psutil","threadpoolctl","SQLAlchemy"):
                try:
                    package_versions[pkg]=importlib.metadata.version(pkg)
                except importlib.metadata.PackageNotFoundError:
                    pass
            code={p.name:sha256(p) for p in sorted(Path(__file__).parent.glob("*.py"))}
            code["phase3_common.py"]=sha256(Path(__file__).parent.parent/"model_data/common.py")
            report={"status":"experimental evaluation only; no approval","fixture_smoke":smoke,
                    "created_at_utc":datetime.now(timezone.utc).isoformat(),
                    "run_id":out.name,"model_data_run":args.model_data_run,"phase3_report_sha256":source_hash,
                    "input_files":{k:source[k]["split"]["file_sha256"] for k in frames},
                    "target_contracts":{k:source[k]["target_contract"] for k in frames},
                    "phase3_limitations":{k:source[k]["limitations"] for k in frames},
                    "packages":package_versions,"code_sha256":code,
                    "hardware":{"platform":platform.platform(),"processor":platform.processor(),
                                "logical_cpus":os.cpu_count(),"ram_gib":round(psutil.virtual_memory().total/2**30,2),"gpu_used":False},
                    "settings":{"threads":args.threads,"seed":args.seed,"high_review":args.high_review,
                                "total_review":args.total_review,"bootstrap":args.bootstrap,
                                "learning_curves":not args.skip_learning_curves},
                    "policy_limitation":"Capacity scenario only, no approved business costs; thresholds are not production risk bands.",
                    "rollback":"Original application artifacts unchanged; previous experiment folders retained. No automatic promotion."}
            with mlflow.start_run(run_name=out.name) as parent:
                report["mlflow_run_id"]=parent.info.run_id
                mlflow.log_params({"source_run":args.model_data_run,"source_sha256":source_hash,**report["settings"]})
                development={}
                for name in ("ith","bpi"):
                    development[name]=develop(name,frames[name],out,args,smoke=smoke)
                # Freeze every candidate, calibration, and threshold decision before test prediction.
                frozen=out/"frozen_development.json"
                write_json(frozen,development)
                frozen_hash=sha256(frozen)
                mlflow.log_artifact(str(frozen))
                report["frozen_development_sha256"]=frozen_hash
                report["development"]=development
                print("Development frozen. Evaluating the two independent holdouts per dataset.",flush=True)
                report["evaluation"]={name:evaluate(name,frames[name],out,development[name],args) for name in ("ith","bpi")}
                if sha256(frozen)!=frozen_hash:
                    raise ValueError("Frozen development record changed")
                report["runtime_seconds"]=time.perf_counter()-started
                report["sampled_process_peak_rss_mib"]=round(max(peak[0],process.memory_info().rss)/2**20,2)
                mlflow.log_metric("runtime_seconds",report["runtime_seconds"])
                mlflow.log_metric("sampled_process_peak_rss_mib",report["sampled_process_peak_rss_mib"])
                # Temporary report for MLflow, then publish completion marker only after tracking succeeds.
                pending=out/"report_pending.json"
                write_json(pending,report)
                mlflow.log_artifact(str(pending),"evaluation")
            target=out/"phase4_report.json"
            pending.replace(target)
            return target
    finally:
        stop.set()
        watcher.join()

def main():
    args=parse()
    try:
        path=run(args)
    except Exception as exc:
        print(f"Phase 4 stopped: {type(exc).__name__}: {exc}",file=sys.stderr)
        print("No model promoted. A run without phase4_report.json is incomplete. Do not delete or modify Phase 3 data.",file=sys.stderr)
        return 1
    print(f"Phase 4 experimental evaluation complete: {path}",flush=True)
    print("Share only phase4_report.json; keep Parquet, model bundles and MLflow database local.",flush=True)
    return 0

if __name__=="__main__":
    raise SystemExit(main())

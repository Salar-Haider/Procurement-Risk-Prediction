"""Run Phase 4B development-only ML refinement on Windows/local CPU."""
from __future__ import annotations
import argparse
from datetime import datetime,timezone
import importlib.metadata
import os
from pathlib import Path
import platform
import sys
import time
from threading import Event,Thread
from uuid import uuid4

def parse(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--model-data-run",required=True)
    p.add_argument("--phase4-run",required=True)
    p.add_argument("--threads",type=int,choices=range(1,9),default=2)
    p.add_argument("--seed",type=int,default=42)
    p.add_argument("--bootstrap",type=int,choices=range(20,501),default=100)
    p.add_argument("--high-review",type=float,default=.10)
    p.add_argument("--total-review",type=float,default=.30)
    a=p.parse_args(argv)
    if not 0<a.high_review<a.total_review<1 or not 0<=a.seed<2**31: p.error("Invalid review capacities or seed")
    return a

def run(args,*,smoke=False):
    for key in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS","NUMEXPR_NUM_THREADS"):
        os.environ[key]=str(args.threads)
    os.environ["MLFLOW_ENABLE_TELEMETRY"]="false"; os.environ["CUDA_VISIBLE_DEVICES"]="-1"
    import mlflow
    import psutil
    import pandas as pd
    from threadpoolctl import threadpool_limits
    from src.model_training.data import LABELS,sha256
    from src.model_training.experiment import write_json
    from .data import load_development,temporal_folds,validation_roles,feature_availability
    from .experiment import develop_target,evaluate_diagnostic
    root=args.root.resolve(); started=time.perf_counter(); proc=psutil.Process()
    peak=[proc.memory_info().rss]; stop=Event()
    def monitor():
        while not stop.wait(.25): peak[0]=max(peak[0],proc.memory_info().rss)
    watcher=Thread(target=monitor,daemon=True); watcher.start()
    try:
        with threadpool_limits(limits=args.threads):
            source,provenance,frames=load_development(root,args.model_data_run,args.phase4_run,args.threads,smoke=smoke)
            out=root/"data/processed/refinements"/uuid4().hex[:12]; out.mkdir(parents=True,exist_ok=False)
            print(f"Refinement run: {out}",flush=True)
            mlflow.set_tracking_uri("sqlite:///"+(out/"mlflow.db").as_posix())
            exp=mlflow.create_experiment("procurement_phase4b",artifact_location=(out/"mlflow_artifacts").as_uri())
            mlflow.set_experiment(experiment_id=exp)
            packages={}
            for k in ("numpy","pandas","scipy","scikit-learn","duckdb","joblib","catboost","xgboost-cpu","lightgbm","mlflow","SQLAlchemy","psutil","threadpoolctl"):
                try: packages[k]=importlib.metadata.version(k)
                except importlib.metadata.PackageNotFoundError: pass
            folder=Path(__file__).parent
            code={str(p.relative_to(folder.parent)):sha256(p) for p in [*folder.glob("*.py"),*(folder.parent/"model_training").glob("*.py"),folder.parent/"model_data/common.py"]}
            report={"status":"development refinement only; no fresh independent test or approval","fixture_smoke":smoke,
                    "created_at_utc":datetime.now(timezone.utc).isoformat(),"run_id":out.name,"model_data_run":args.model_data_run,
                    "provenance":provenance,"packages":packages,"code_sha256":code,
                    "settings":{"seed":args.seed,"threads":args.threads,"bootstrap":args.bootstrap,
                                "high_review":args.high_review,"total_review":args.total_review},
                    "hardware":{"platform":platform.platform(),"processor":platform.processor(),"logical_cpus":os.cpu_count(),
                                "ram_gib":round(psutil.virtual_memory().total/2**30,2),"gpu_used":False},
                    "feature_availability":feature_availability(),
                    "test_policy":"Original test/test_unseen_supplier rows excluded at SQL projection; prior test metrics not used by selection code; reused validation is diagnostic only.",
                    "fresh_holdout":{"status":"not available or verified","promotion":"blocked","requirements":"Independent later source with compatible prediction-time schema/outcome, verified original deadline/history, no shared row/group, preregistered acceptance; source acquisition separately audited."},
                    "target_contracts":{k:source[k]["target_contract"] for k in frames},
                    "source_limitations":{k:source[k]["limitations"] for k in frames}}
            with mlflow.start_run(run_name=out.name) as parent:
                report["mlflow_run_id"]=parent.info.run_id
                mlflow.log_params({"source_run":args.model_data_run,"phase4_run":args.phase4_run,"phase3_sha256":provenance["phase3_sha256"],**report["settings"]})
                development={}; role_map={}
                for name,frame in frames.items():
                    label=LABELS[name][0]; spec=source[name]["split"]; train=frame[frame.partition=="train"]
                    folds,fold_audit=temporal_folds(train,label,spec["boundaries"]["validation_start"])
                    roles,role_audit=validation_roles(frame[frame.partition=="validation"],label,spec["boundaries"]["test_start"])
                    role_map[name]=roles
                    dev={"fold_audit":fold_audit,"validation_audit":role_audit,"folds_used":len(folds),"targets":{}}
                    development[name]=dev
                    print(f"{name.upper()}: {len(folds)} usable maturity-purged rolling folds; validation {[(k,len(v)) for k,v in roles.items()]}",flush=True)
                    if len(folds)<2:
                        dev["status"]="blocked: fewer than two usable rolling folds; no fitting"
                        continue
                    # Severity is a separate, positive-only research task; no all-row severity replacement.
                    specs=[("classification",label,False)]
                    if name=="ith": specs += [("regression",LABELS[name][2],False),("regression",LABELS[name][1],True)]
                    for task,target,conditional in specs:
                        if conditional and any(min(int(f[label].sum()),int(c[label].sum()))<10 for f,c in folds):
                            dev["targets"][target]={"status":"blocked: insufficient positive severity support"}
                            continue
                        dev["targets"][target]=develop_target(name,task,target,train,folds,roles,out,args,conditional=conditional,smoke=smoke)
                report["development"]=development; frozen=out/"frozen_development.json"
                write_json(frozen,development); fingerprint=sha256(frozen)
                report["frozen_development_sha256"]=fingerprint; mlflow.log_artifact(str(frozen))
                print("Development choices frozen. Evaluating reused development diagnostic windows only.",flush=True)
                report["diagnostics"]={name:{label:evaluate_diagnostic(name,label,dev,role_map[name],out,args)
                                               for label,dev in d["targets"].items() if "bundle" in dev} for name,d in development.items()}
                if sha256(frozen)!=fingerprint: raise ValueError("Frozen record changed")
                report["runtime_seconds"]=time.perf_counter()-started
                report["sampled_process_peak_rss_mib"]=round(max(peak[0],proc.memory_info().rss)/2**20,2)
                mlflow.log_metrics({"runtime_seconds":report["runtime_seconds"],"sampled_process_peak_rss_mib":report["sampled_process_peak_rss_mib"]})
                pending=out/"report_pending.json"; write_json(pending,report); mlflow.log_artifact(str(pending),"diagnostics")
            target=out/"phase4b_report.json"; pending.replace(target)
            return target
    finally:
        stop.set(); watcher.join()

def main():
    args=parse()
    try: path=run(args)
    except Exception as exc:
        print(f"Phase 4B stopped: {type(exc).__name__}: {exc}",file=sys.stderr)
        print("No model promoted. Existing Phase 3 / 4 artifacts unchanged. A directory without phase4b_report.json is incomplete.",file=sys.stderr)
        return 1
    print(f"Phase 4B development refinement complete: {path}",flush=True)
    print("Share only phase4b_report.json. No fresh holdout or deployment approved.",flush=True)
    return 0
if __name__=="__main__": raise SystemExit(main())

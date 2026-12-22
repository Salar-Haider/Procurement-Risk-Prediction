"""Phase 5: local experimental explanations and evidence-based procurement review."""
import argparse
import os
from datetime import datetime, timezone
from pathlib import Path
import sys
import time
from uuid import uuid4



def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--model-run",required=True)
    p.add_argument("--trust-local-model",action="store_true",help="Only for your own locally trained Phase 4D joblib")
    p.add_argument("--threads",type=int,choices=range(1,5),default=2)
    p.add_argument("--input",type=Path,help="Complete verified 12-field JSON profile; omitted uses training demonstration")
    p.add_argument("--scenario",type=Path,help="Complete alternative JSON profile; requires --input")
    a=p.parse_args()
    started=time.perf_counter()
    try:
        if a.scenario and not a.input:
            raise ValueError("--scenario requires --input")
        # Set native thread limits before importing numerical libraries.
        for key in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS","NUMEXPR_NUM_THREADS"):
            os.environ[key]=str(a.threads)
        from src.data_pipeline.sources import digest_file
        from src.data_pipeline.pipeline import write_json
        from .artifacts import load_engine_inputs, read_json
        from .engine import Intelligence
        from .policy import POLICY_VERSION, CONDITION, LIMITATIONS, UNAVAILABLE
        from threadpoolctl import threadpool_limits
        with threadpool_limits(limits=a.threads):
            print("Checking frozen Phase 4D artifacts and sample provenance...",flush=True)
            train,bundle,provenance,previous=load_engine_inputs(a.root,a.model_run,a.trust_local_model,a.threads)
            provenance["phase5_code_sha256"]={f.name:digest_file(f) for f in sorted(Path(__file__).parent.glob("*.py"))}
            engine=Intelligence(train,bundle,provenance,a.threads)
            if a.input:
                base=read_json(a.input)
                scenario=read_json(a.scenario) if a.scenario else None
                if a.scenario and scenario is None:
                    raise ValueError("Scenario must contain a valid profile object")
            else:
                base,scenario=engine.demo_profiles()
            print("Calculating grouped probability contributions and native TreeSHAP...",flush=True)
            result=engine.compare(base,scenario) if scenario is not None else engine.assess(base)
            assessment=result["baseline"] if scenario is not None else result
            overall=engine.global_summary()
            # Verify a deliberate insufficient-history case without generating a score.
            incomplete={**assessment["input"],"prior_orders":0,"prior_receipts_90":0,
                        "prior_mean_days_90":None,"prior_late30_rate_90":None,"prior_late60_rate_90":None}
            abstain=engine.assess(incomplete)
            if abstain["conditional_after30_probability"] is not None or abstain["conditional_receipt_duration"] is not None:
                raise ValueError("Insufficient-evidence score suppression failed")
        out=a.root.resolve()/"data"/"processed"/"receipt_intelligence"/uuid4().hex[:12]
        out.mkdir(parents=True,exist_ok=False)
        write_json(out/"assessment_private.json",result)
        if not a.input:
            write_json(out/"demo_profile_private.json",base)
            write_json(out/"demo_scenario_private.json",scenario)
        # Aggregate report deliberately excludes user fields, sample scores,
        # category values, identifiers, per-profile contributions and recommendations.
        def check_summary(assessment):
            return {"status":assessment["status"],"grouped_probability_reconstruction_error":
                    assessment["probability_explanation"]["reconstruction_error"] if assessment["probability_explanation"] else None,
                    "native_verification":assessment["raw_logit_diagnostic"]["verification"] if assessment["raw_logit_diagnostic"] else None,
                    "recommendation_count":len(assessment["recommendations"])}
        report={"status":"experimental only; no production or SLA claim",
                "created_at_utc":datetime.now(timezone.utc).isoformat(),"run_id":out.name,
                "model_version":provenance,"policy_version":POLICY_VERSION,"conditional_definition":CONDITION,
                "training_reference_rows":len(train),"global_tree_shap":overall,"assessment_checks":check_summary(assessment),
                "scenario_checks":check_summary(result["scenario"]) if scenario is not None else None,
                "scenario_comparison_status":result.get("comparison_status"),
                "changed_field_count":len(result["changed_values"]) if scenario is not None else None,
                "insufficient_evidence_abstention_verified":True,"unavailable":UNAVAILABLE,"limitations":LIMITATIONS,
                "local_input_used":bool(a.input),"threads":a.threads,"retrained":False,
                "elapsed_seconds":round(time.perf_counter()-started,3)}
        write_json(out/"phase5_report.json",report)
        print("Baseline:",assessment["status"],flush=True)
        if assessment["conditional_after30_probability"] is not None:
            print(f"  Conditional P(first ERP posting after day 30 | eligible posting by day 90): {assessment['conditional_after30_probability']:.1%}")
            print(f"  Conditional history-based duration estimate: {assessment['conditional_receipt_duration']['days']:.2f} days")
        if scenario is not None:
            print("Scenario comparison:",result["comparison_status"],flush=True)
            if result["conditional_after30_delta_percentage_points"] is not None:
                print(f"  Conditional probability difference: {result['conditional_after30_delta_percentage_points']:+.2f} percentage points")
                print(f"  Conditional duration difference: {result['conditional_duration_delta_days']:+.2f} days")
        print("Phase 5 report:",out/"phase5_report.json",flush=True)
        print("Private assessment:",out/"assessment_private.json",flush=True)
        print("Share only phase5_report.json. No model retrained or promoted; existing API unchanged.",flush=True)
        return 0
    except Exception as exc:
        print("Phase 5 stopped:",exc,file=sys.stderr)
        print("No model retrained or promoted.",file=sys.stderr)
        return 1

if __name__=="__main__":
    raise SystemExit(main())

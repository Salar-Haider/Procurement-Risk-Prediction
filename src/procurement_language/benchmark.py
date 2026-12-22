"""Run known-answer local Ollama qualification; aggregate metrics only."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from statistics import median
import threading
import time
from uuid import uuid4
import psutil
from .cases import CASES, CUTOFF, VERBOSE
from .client import Ollama, MODELS
from .extraction import draft, FIELDS, EVIDENCE_PROTOCOL
from .report import ReportPlan

def check(result, expected, valid, conflict):
    wanted={k:expected.get(k,("missing",None)) for k in FIELDS}
    matches=sum((result["fields"][k]["status"],result["fields"][k]["value"])==v for k,v in wanted.items())
    fabricated=sum(result["fields"][k]["status"]=="provided" and
                   (result["fields"][k]["status"],result["fields"][k]["value"])!=v for k,v in wanted.items())
    return matches,fabricated,result["profile_valid"] is valid and (
        any("cutoff" in x.lower() for x in result["issues"])==conflict)

class Sample:
    def __enter__(self):
        self.stop=threading.Event();self.available=[]
        self.total=psutil.virtual_memory().total
        def run():
            while not self.stop.is_set():
                self.available.append(psutil.virtual_memory().available)
                self.stop.wait(.2)
        self.thread=threading.Thread(target=run,daemon=True)
        self.thread.start()
        return self
    def __exit__(self,*_):
        self.stop.set();self.thread.join()
    def metrics(self):
        return {"total_ram_gib":round(self.total/2**30,2),
                "minimum_system_available_ram_gib":round(min(self.available)/2**30,2) if self.available else None,
                "sampled_available_ram_drop_gib":round((self.available[0]-min(self.available))/2**30,2) if self.available else None}

def evaluate(llm):
    scores=[];times=[];states={};rejections=0;exact=0;fabricated=0;valid_checks=0;covered=0;coverable=0;rejection_reasons={}
    cases=CASES+[("verbose",VERBOSE[0],VERBOSE[1],False,False)]
    with Sample() as sample:
        for name,prompt,expected,valid,conflict in cases:
            start=time.monotonic();r=draft(prompt,CUTOFF,llm);elapsed=time.monotonic()-start
            m,f,v=check(r,expected,valid,conflict)
            # Currency is explicitly non-predictive and must be noted.
            if name=="currency": v = v and any("currenc" in x.lower() for x in r["issues"])
            exact+=m;fabricated+=f;valid_checks+=v
            provided=[k for k,val in expected.items() if val[0]=="provided"]
            coverable+=len(provided)
            case_covered=sum((r["fields"][k]["status"],r["fields"][k]["value"])==expected[k] and
                         any(e["source"]=="ollama_evidence" for e in r["fields"][k]["evidence"]) for k in provided)
            covered+=case_covered
            for reason,count in r["evidence_rejection_reasons"].items():
                rejection_reasons[reason]=rejection_reasons.get(reason,0)+count
            states[r["language_status"]]=states.get(r["language_status"],0)+1
            rejections+=r["rejected_evidence_count"];times.append(elapsed)
            scores.append({"case":name,"correct_fields":m,"fabricated_fields":f,"validation_correct":v,
                           "language_status":r["language_status"],"seconds":round(elapsed,3),
                           "model_supported_fields":case_covered,"explicit_provided_fields":len(provided),
                           "rejected_evidence":r["rejected_evidence_count"]})
            print(f"  {name}: {m}/{len(FIELDS)} fields, {r['language_status']}, {elapsed:.1f}s",flush=True)
        # Separate structured-report plan fidelity challenge.
        expected_plan={"style":"executive","factors":["supplier_history","spend_context"],"actions":["0","1"]}
        if llm:
            reply=llm.ask(ReportPlan,"Order all given IDs exactly once, with the requested style. Never invent IDs or statements.",expected_plan)
            plan_ok=reply.status=="ok" and reply.data.style=="executive" and len(reply.data.factors)==2 and set(reply.data.factors)==set(expected_plan["factors"]) and len(reply.data.actions)==2 and set(reply.data.actions)==set(expected_plan["actions"])
        else: plan_ok=True
    n=len(cases);total=n*len(FIELDS)
    p95=sorted(times)[min(n-1,int(.95*n))]
    verbose=next(x for x in scores if x["case"]=="verbose")
    # Conservative pilot gate, not proof of production reliability.
    eligible=(exact/total>=.99 and fabricated==0 and valid_checks==n and plan_ok and
              states.get("ok",0)==n and covered/max(1,coverable)>=.8 and verbose["correct_fields"]==len(FIELDS) and p95<=60 and
              sample.metrics()["minimum_system_available_ram_gib"]>=2)
    return {"field_accuracy":exact/total,"correct_fields":exact,"total_fields":total,
            "fabricated_fields":fabricated,"model_evidence_coverage":covered/max(1,coverable),"model_supported_fields":covered,"explicit_provided_fields":coverable,"correct_validation_cases":valid_checks,"total_cases":n,
            "language_status_counts":states,"rejected_evidence":rejections,"evidence_rejection_reasons":rejection_reasons,"report_plan_fidelity":plan_ok,
            "p50_seconds":round(median(times),3),"p95_seconds":round(p95,3),**sample.metrics(),
            "pilot_gate_passed":eligible,"cases":scores}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--models",nargs="+",choices=MODELS,default=["llama3.2:3b"])
    a=p.parse_args()
    run=uuid4().hex[:12];out=a.root/"data"/"processed"/"language_benchmark"/run
    out.mkdir(parents=True,exist_ok=False)
    inventory=Ollama().inventory()
    print("Deterministic fallback baseline:",flush=True)
    baseline=evaluate(None);results={}
    for model in dict.fromkeys(a.models):
        if model not in inventory:
            results[model]={"status":"not_installed_or_unavailable"}
            print(model+": unavailable; no model downloaded",flush=True);continue
        print("Benchmarking "+model,flush=True)
        results[model]={**inventory[model],**evaluate(Ollama(model))}
    passed=[m for m,r in results.items() if r.get("pilot_gate_passed")]
    selected=min(passed,key=lambda m:results[m]["bytes"]) if passed else None
    report={"run":run,"created_at_utc":datetime.now(timezone.utc).isoformat(),
            "scope":"Synthetic known-answer pilot; not production approval, no predictive ML retraining.",
            "evidence_protocol":EVIDENCE_PROTOCOL,
            "thresholds":{"field_accuracy":.99,"fabricated_fields":0,"all_validation_cases":True,
                          "all_calls_ok":True,"minimum_model_evidence_coverage":.8,"verbose_correct":True,"report_plan_fidelity":True,
                          "p95_seconds_max":60,"minimum_system_available_ram_gib":2},
            "baseline":baseline,"models":results,"smallest_passing_tested_model":selected,
            "memory_note":"System-wide sampled available RAM, not exact Ollama-only or GPU memory; close other heavy applications.",
            "code_sha256":{p.name:sha256(p.read_bytes()).hexdigest() for p in Path(__file__).parent.glob("*.py")}}
    file=out/"phase7_benchmark_report.json"
    file.write_text(json.dumps(report,indent=2,allow_nan=False),encoding="utf-8")
    print("Smallest passing tested candidate:",selected or "none; review results / use fallback")
    print("Share aggregate report only:",file)
    return 0 if selected else 2
if __name__=="__main__":raise SystemExit(main())

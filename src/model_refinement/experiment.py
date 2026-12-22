"""Rolling train-only selection, separate validation calibration and diagnostic.
All original Phase 4 test rows are excluded from this module.
"""
from __future__ import annotations
import time
import joblib
import mlflow
import numpy as np
from src.model_training import metrics
from src.model_training.data import FEATURES,LABELS,LIMITATIONS,sha256
from src.model_training.experiment import log_metrics
from . import models,diagnostics
from .data import adequate

BASELINES={"constant","group","recent_group"}

def cohort(frame,binary_label,conditional):
    return frame[frame[binary_label]==1] if conditional else frame

def score(task,y,p):
    return diagnostics.classify(y,p) if task=="classification" else metrics.regression(y,p)

def compare_cv(name,task,label,folds,conditional,args,smoke):
    trials=[]
    configs=models.configurations(task)
    binary=LABELS[name][0]
    # Shared fold-relative constant references, computed from strictly mature fitting labels.
    reference=[]
    for fit,check in folds:
        f,c=cohort(fit,binary,conditional),cohort(check,binary,conditional)
        y=c[label].to_numpy()
        base=np.full(len(c),float(f[label].mean() if task=="classification" else f[label].median()))
        ref=score(task,y,base)
        reference.append(ref)
    for cfg in configs:
        begin=time.perf_counter(); fold_results=[]
        with mlflow.start_run(run_name=f"{name}_{label}_{cfg['family']}_{cfg['mode']}_{cfg['variant']}",nested=True) as child:
            mlflow.log_params({"dataset":name,"label":label,"conditional_positive":conditional,**cfg,"seed":args.seed})
            for i,(fit,check) in enumerate(folds):
                f,c=cohort(fit,binary,conditional),cohort(check,binary,conditional)
                bundle=models.fit(name,task,f,label,cfg,args,smoke)
                p=models.predict(bundle,c)
                current=score(task,c[label],p)
                ref=reference[i]
                # Macro, not row-pooled; each period has equal weight.
                if task=="classification":
                    primary=current["average_precision"]/ref["average_precision"]
                    secondary=current["brier"]/max(ref["brier"],1e-12)
                else:
                    primary=current["mae"]/max(ref["mae"],1e-12)
                    secondary=current["rmse"]/max(ref["rmse"],1e-12)
                fold_results.append({"fold":i,"fit_rows":len(f),"score_rows":len(c),"metrics":current,
                                     "primary_ratio":float(primary),"secondary_ratio":float(secondary)})
                log_metrics(f"fold{i}_",current)
            primary=float(np.mean([v["primary_ratio"] for v in fold_results]))
            secondary=float(np.mean([v["secondary_ratio"] for v in fold_results]))
            trial={"config":cfg,"folds":fold_results,"mean_primary_ratio":primary,
                   "mean_secondary_ratio":secondary,"seconds":time.perf_counter()-begin,"mlflow_run":child.info.run_id}
            mlflow.log_metrics({"mean_primary_ratio":primary,"mean_secondary_ratio":secondary,"seconds":trial["seconds"]})
            trials.append(trial)
        print(f"  {name}/{label} {cfg['family']} {cfg['mode']} v{cfg['variant']}: CV ratio {primary:.4f}",flush=True)
    def key(t):
        a=t["mean_primary_ratio"]; b=t["mean_secondary_ratio"]
        return (-a if task=="classification" else a,b,0 if t["config"]["family"] in BASELINES else 1)
    selected=min(trials,key=key); baseline=min((t for t in trials if t["config"]["family"] in BASELINES),key=key)
    return trials,selected,baseline

def bundle_predict(bundle,frame):
    if set(frame.columns)!=set(FEATURES[bundle["name"]]):
        raise ValueError("Prediction requires exactly the original registered features")
    raw=models.predict(bundle["candidate"],frame)
    if bundle["task"]=="classification":
        return diagnostics.apply_calibrator(bundle["calibration_method"],bundle["calibrator"],raw)
    return raw

def develop_target(name,task,label,train,folds,roles,out,args,conditional=False,smoke=False):
    binary=LABELS[name][0]
    trials,selected,baseline=compare_cv(name,task,label,folds,conditional,args,smoke)
    f=cohort(train,binary,conditional)
    candidate=models.fit(name,task,f,label,selected["config"],args,smoke)
    reference=models.fit(name,task,f,label,baseline["config"],args,smoke)
    cal=cohort(roles["calibration"],binary,conditional)
    pol=cohort(roles["policy"],binary,conditional)
    bundle={"name":name,"label":label,"task":task,"conditional_positive":conditional,"version":out.name,
            "status":"experimental_not_approved","candidate":candidate,"baseline":reference,
            "features":FEATURES[name],"calibration_method":"raw","calibrator":None,"thresholds":None,"radius":None,
            "limitations":LIMITATIONS[name],"prior_tests":"excluded"}
    dev={"task":task,"conditional_positive":conditional,"trials":trials,"selected":selected,
         "strongest_cv_baseline":baseline,"selection_rule":"Macro fold AP / fold constant AP (maximize), tie lower Brier ratio; includes baselines"
         if task=="classification" else "Macro fold MAE / fold constant MAE (minimize), tie RMSE ratio; includes baselines"}
    if task=="classification":
        methods={"raw":None}
        if adequate(cal,binary):
            methods=diagnostics.calibration_candidates(cal[label].to_numpy(),models.predict(candidate,cal))
        if adequate(pol,binary):
            y=pol[label].to_numpy(); raw=models.predict(candidate,pol)
            comparisons={k:diagnostics.classify(y,diagnostics.apply_calibrator(k,v,raw)) for k,v in methods.items()}
            # Selection based on policy Brier only. The diagnostic role is not scored yet.
            chosen=min(comparisons,key=lambda k:(comparisons[k]["brier"],0 if k=="raw" else 1))
            bundle["calibration_method"]=chosen; bundle["calibrator"]=methods[chosen]
            p=diagnostics.apply_calibrator(chosen,methods[chosen],raw)
            bundle["thresholds"]=metrics.policy(p,args.high_review,args.total_review)
            dev.update(calibration_comparison=comparisons,calibration_selected=chosen,
                       policy_review=metrics.review(y,p,bundle["thresholds"]),thresholds=bundle["thresholds"])
        else:
            dev.update(calibration_selected="raw",calibration_comparison=None,policy_review=None,
                       threshold_status="blocked: insufficient mature policy labels")
    else:
        if len(cal)>=30 and cal.group_key.nunique()>=20:
            bundle["radius"]=diagnostics.group_interval(cal[label],models.predict(candidate,cal),cal.group_key)
        dev["interval"]={"target_coverage":.90,"radius_days":bundle["radius"],"method":"maximum absolute residual per calibration group; temporal coverage not guaranteed"}
    # Parity is checked only on prior training or validation calibration rows.
    path=out/f"{name}_{label}.joblib"; joblib.dump(bundle,path,compress=3)
    sample=f.iloc[:128][list(FEATURES[name])]
    expected=bundle_predict(bundle,sample)
    actual=bundle_predict(joblib.load(path),sample)
    np.testing.assert_allclose(actual,expected,atol=1e-8,rtol=1e-6)
    dev["bundle"]={"file":path.name,"sha256":sha256(path),"cpu_reload_parity_rows":len(sample),
                   "max_absolute_difference":float(np.max(np.abs(expected-actual))),"status":"experimental_not_approved"}
    mlflow.log_artifact(str(path),"experimental_bundles")
    return dev

def evaluate_diagnostic(name,label,dev,roles,out,args):
    binary=LABELS[name][0]; task=dev["task"]
    f=cohort(roles["diagnostic"],binary,dev["conditional_positive"])
    if (task=="classification" and not adequate(f,binary)) or (task=="regression" and len(f)<30):
        return {"status":"insufficient mature diagnostic support; no metrics","rows":len(f)}
    artifact=dev["bundle"]; path=out/artifact["file"]
    if sha256(path)!=artifact["sha256"]: raise ValueError("Frozen bundle modified")
    bundle=joblib.load(path); y=f[label].to_numpy()
    p=bundle_predict(bundle,f[list(FEATURES[name])]); b=models.predict(bundle["baseline"],f)
    cand=score(task,y,p); ref=score(task,y,b)
    result={"status":"reused development diagnostic; not a fresh test","candidate":cand,"strong_cv_baseline":ref,
            "paired_group_bootstrap_95pct":diagnostics.paired_intervals(y,p,b,f.group_key,task,args.seed,args.bootstrap),
            "production_status":"blocked: no fresh independent outcome evidence"}
    if task=="classification":
        raw=models.predict(bundle["candidate"],f)
        result.update(raw=diagnostics.classify(y,raw),beats_baseline_ap=cand["average_precision"]>ref["average_precision"],
                      beats_baseline_brier=cand["brier"]<ref["brier"])
        th=bundle["thresholds"]
        if th is not None:
            rev=metrics.review(y,p,th)
            bands=[rev["bands"][k]["observed_rate"] for k in ("low","medium","high")]
            monotonic=all(v is not None for v in bands) and bands[0]<=bands[1]<=bands[2]
            result["review"]=rev
            result["policy_diagnostic"]={"monotonic_observed_rates":monotonic,
               "capacity_within_provisional_limits":rev["high"]["review_fraction"]<=args.high_review and rev["medium_or_high"]["review_fraction"]<=args.total_review,
               "business_cost_status":"unapproved; not a release criterion"}
            result["subgroups"]=metrics.subgroups(f,y,p,name,task,th)
        else:
            result["review"]=None
    else:
        result.update(beats_baseline_mae=cand["mae"]<ref["mae"],
                      interval=diagnostics.interval_metrics(y,p,bundle["radius"],f.group_key),
                      subgroups=metrics.subgroups(f,y,p,name,task))
        if dev["conditional_positive"]:
            # This is deliberately not the original unconditional severity task.
            result["conditional_warning"]="Outcome-conditioned analysis only; never call as known-overrun or overall expected delay before outcome."
    log_metrics(f"{name}_{label}_diagnostic_candidate_",cand)
    log_metrics(f"{name}_{label}_diagnostic_baseline_",ref)
    return result

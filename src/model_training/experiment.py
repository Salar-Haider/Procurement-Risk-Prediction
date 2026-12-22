"""Fit and freeze development choices, then evaluate independent holdouts."""
from __future__ import annotations
import json
import time
from pathlib import Path
import joblib
import mlflow
import numpy as np
from . import models, metrics
from .data import FEATURES, LABELS, LIMITATIONS, normalize_features, sha256, validation_roles

def write_json(path, data):
    path = Path(path)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, allow_nan=False, default=str)+"\n", encoding="utf-8")
    tmp.replace(path)

def score(task, y, p):
    return metrics.classification(y,p) if task=="classification" else metrics.regression(y,p)

def log_metrics(prefix, result):
    mlflow.log_metrics({prefix+k:float(v) for k,v in result.items()
                        if isinstance(v,(int,float)) and np.isfinite(v)})

def fit_preprocessor(frame, schema):
    pre = models.make_preprocessor(schema)
    pre.fit(normalize_features(frame,schema))
    return pre

def train_prefixes(train):
    # Prefix based on decision time, removing groups crossing the prefix boundary.
    ordered=train.sort_values(["decision_at","row_key"])
    group_last=ordered.groupby("group_key").decision_at.max()
    for f in (.25,.5,.75,1.):
        if f==1.:
            yield f,ordered
        else:
            cut=ordered.decision_at.iloc[int((len(ordered)-1)*f)]
            yield f,ordered.loc[ordered.group_key.isin(group_last[group_last<=cut].index)]

def learning_curve(parts, schema, label, config, full_metric):
    rows=[]
    for frac, f in train_prefixes(parts["train"]):
        y=f[label].to_numpy()
        if len(f)<20 or not 0<y.sum()<len(y):
            rows.append({"requested_fraction":frac,"rows":len(f),"status":"insufficient class support"})
            continue
        if frac == 1.:
            result=full_metric
        else:
            start=time.perf_counter()
            pre=fit_preprocessor(f,schema)
            model=models.fit("classification",config,models.transform(pre,f,schema),y)
            pred=models.predict("classification",model,models.transform(pre,parts["tune"],schema))
            result=metrics.classification(parts["tune"][label],pred)
            print(f"    learning curve {frac:.0%}: {len(f):,} rows ({time.perf_counter()-start:.1f}s)",flush=True)
        rows.append({"requested_fraction":frac,"rows":len(f),"positive":int(y.sum()),
                     "tuning_average_precision":result["average_precision"],"tuning_brier":result["brier"]})
    return rows

def develop(name, frame, out, args, *, smoke=False):
    schema,labels=FEATURES[name],LABELS[name]
    parts,audit=validation_roles(frame,labels[0])
    print(f"{name.upper()}: validation roles {[(k,len(v)) for k,v in parts.items()]}",flush=True)
    pre=fit_preprocessor(parts["train"],schema)
    matrices={k:models.transform(pre,v,schema) for k,v in parts.items()}
    results={}
    for i,label in enumerate(labels):
        task="classification" if i==0 else "regression"
        y=parts["train"][label].to_numpy()
        yt=parts["tune"][label].to_numpy()
        baseline=float(y.mean() if task=="classification" else np.median(y))
        base_score=score(task,yt,np.full(len(yt),baseline))
        log_metrics(f"{name}_{label}_baseline_tune_",base_score)
        trials=[]
        best_key=None
        best=None
        for config in models.candidates(task,args.seed,args.threads,smoke):
            trial_name=f"{name}_{label}_{config['family']}_{config['variant']}"
            t=time.perf_counter()
            with mlflow.start_run(run_name=trial_name,nested=True) as child:
                mlflow.log_params({"dataset":name,"label":label,"task":task,**config})
                model=models.fit(task,config,matrices["train"],y)
                # Store actual estimator settings separately (not all fit params serialize cleanly as MLflow params).
                params={k: (str(v) if isinstance(v,float) and not np.isfinite(v) else v)
                        for k,v in model.get_params(deep=False).items()}
                pred=models.predict(task,model,matrices["tune"])
                result=score(task,yt,pred)
                elapsed=time.perf_counter()-t
                log_metrics("tune_",result)
                mlflow.log_metric("fit_and_tune_seconds",elapsed)
                mlflow.log_dict(json.loads(json.dumps(params,default=str)), "estimator_params.json")
                trial={"config":config,"metrics":result,"seconds":elapsed,"mlflow_run":child.info.run_id,
                       "estimator_params":json.loads(json.dumps(params,default=str))}
                trials.append(trial)
                key=(-result["average_precision"],result["brier"]) if task=="classification" else (result["mae"],result["rmse"])
                if best_key is None or key<best_key:
                    best_key=key
                    best=(model,trial)
            print(f"  {label}: {config['family']} variant {config['variant']} | "
                  f"{'AP' if task=='classification' else 'MAE'} {result['average_precision' if task=='classification' else 'mae']:.5f} | {elapsed:.1f}s",flush=True)
        model,chosen=best
        config=chosen["config"]
        bundle={"version":out.name,"dataset":name,"label":label,"task":task,"features":schema,
                "model":model,"preprocessor":pre,"calibrator":None,"thresholds":None,
                "status":"experimental_not_approved","limitations":LIMITATIONS[name]}
        development={"task":task,"baseline_value":baseline,"baseline_tune":base_score,
                     "trials":trials,"selected":chosen,"selection_rule":"maximum tuning AP, tie lower Brier" if i==0 else "minimum tuning MAE, tie lower RMSE"}
        if task=="classification":
            raw=models.predict(task,model,matrices["calibrate"])
            bundle["calibrator"],method=models.fit_calibrator(parts["calibrate"][label].to_numpy(),raw)
            yp=parts["policy"][label].to_numpy()
            rp=models.predict(task,model,matrices["policy"])
            pp=models.calibrated(bundle["calibrator"],rp)
            bundle["thresholds"]=metrics.policy(pp,args.high_review,args.total_review)
            development.update(calibration_method=method,policy_raw=metrics.classification(yp,rp),
                               policy_calibrated=metrics.classification(yp,pp),
                               policy_review=metrics.review(yp,pp,bundle["thresholds"]),
                               thresholds=bundle["thresholds"],
                               learning_curve=learning_curve(parts,schema,label,config,chosen["metrics"])
                               if not args.skip_learning_curves else None)
        path=out/f"{name}_{label}.joblib"
        joblib.dump(bundle,path,compress=3)
        # Development-only parity check across serialized bundle and direct model.
        sample=parts["policy"].iloc[:min(128,len(parts["policy"]))]
        expected=models.predict(task,model,models.transform(pre,sample,schema))
        if task=="classification":
            expected=models.calibrated(bundle["calibrator"],expected)
        actual=models.predict_bundle(joblib.load(path),sample[list(schema)])
        np.testing.assert_allclose(actual,expected,rtol=1e-6,atol=1e-8)
        development["bundle"]={"file":path.name,"sha256":sha256(path),"cpu_reload_parity_rows":len(sample),
                               "max_absolute_difference":float(np.max(np.abs(actual-expected))),
                               "feature_schema":schema,"status":"experimental_not_approved"}
        mlflow.log_artifact(str(path),"experimental_bundles")
        results[label]=development
    return {"validation_audit":audit,"limitations":LIMITATIONS[name],"targets":results}

def evaluate(name,frame,out,development,args):
    result={}
    for label, dev in development["targets"].items():
        artifact=dev["bundle"]
        path=out/artifact["file"]
        if sha256(path)!=artifact["sha256"]:
            raise ValueError("Frozen bundle changed before evaluation")
        bundle=joblib.load(path)
        task=bundle["task"]
        evaluation={}
        for partition in ("test","test_unseen_supplier"):
            f=frame.loc[frame.partition==partition]
            y=f[label].to_numpy()
            p=models.predict_bundle(bundle,f[list(bundle["features"])])
            baseline=score(task,y,np.full(len(f),dev["baseline_value"]))
            champion=score(task,y,p)
            report={"champion":champion,"baseline":baseline,
                    "uncertainty":metrics.bootstrap(y,p,f.group_key,task,args.seed,args.bootstrap),
                    "subgroups":metrics.subgroups(f,y,p,name,task,bundle["thresholds"])}
            if task=="classification":
                raw=models.predict(task,bundle["model"],models.transform(bundle["preprocessor"],f,bundle["features"]))
                report.update(raw_champion=metrics.classification(y,raw),
                              review=metrics.review(y,p,bundle["thresholds"]),
                              beats_baseline_ap=champion["average_precision"]>baseline["average_precision"],
                              beats_baseline_brier=champion["brier"]<baseline["brier"])
            else:
                report["beats_baseline_mae"]=champion["mae"]<baseline["mae"]
            evaluation[partition]=report
            log_metrics(f"{name}_{label}_{partition}_",champion)
            log_metrics(f"{name}_{label}_{partition}_baseline_",baseline)
            print(f"  evaluated {name}/{label}/{partition}: {len(f):,} rows",flush=True)
        result[label]=evaluation
    return result

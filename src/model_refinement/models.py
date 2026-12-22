"""Prespecified bounded CPU grid, stronger smoothed/recency baselines."""
import numpy as np
import pandas as pd
from catboost import CatBoostRegressor
from src.model_training import models as p4
from src.model_training.experiment import fit_preprocessor
from .features import create_features

def configurations(task):
    # Baselines participate in selection (a losing ML model is not promoted).
    base=[{"family":f,"mode":"original","variant":0,"weighted":False}
          for f in ("constant","group","recent_group")]
    if task=="classification":
        return base+[
            {"family":"random_forest","mode":"original","variant":0,"weighted":False},
            {"family":"random_forest","mode":"engineered","variant":0,"weighted":False},
            {"family":"random_forest","mode":"engineered","variant":1,"weighted":True},
            {"family":"random_forest","mode":"conservative","variant":0,"weighted":False},
            {"family":"logistic","mode":"engineered","variant":0,"weighted":False},
            {"family":"logistic","mode":"engineered","variant":1,"weighted":True},
            {"family":"catboost","mode":"engineered","variant":0,"weighted":False},
            {"family":"catboost","mode":"engineered","variant":1,"weighted":True},
            {"family":"xgboost","mode":"engineered","variant":0,"weighted":False},
            {"family":"lightgbm","mode":"engineered","variant":0,"weighted":False},
        ]
    return base+[
        {"family":"ridge","mode":"original","variant":0,"weighted":False},
        {"family":"random_forest","mode":"engineered","variant":0,"weighted":False},
        {"family":"catboost","mode":"original","variant":0,"weighted":False},
        {"family":"catboost_mae","mode":"engineered","variant":0,"weighted":False},
        {"family":"catboost_mae","mode":"conservative","variant":0,"weighted":False},
        {"family":"lightgbm","mode":"engineered","variant":0,"weighted":False},
    ]

def keys(name,frame):
    cols=("sector","cpv_division") if name=="ith" else ("workflow","spend_area")
    # Tuples avoid ambiguities in concatenated keys.
    return list(zip(*(frame[c].map(lambda v: ("missing","") if pd.isna(v) else ("value",str(v))) for c in cols)))

def fit_baseline(name,task,frame,label,family):
    recent=frame
    if family=="recent_group":
        span=180 if name=="ith" else 60
        f=frame[frame.decision_at>=frame.decision_at.max()-pd.Timedelta(days=span)]
        if len(f)>=30 and (task=="regression" or 0<f[label].sum()<len(f)):
            recent=f
    y=recent[label].to_numpy()
    default=float(y.mean() if task=="classification" else np.median(y))
    groups={}
    if family!="constant":
        for k,v in zip(keys(name,recent),y):
            groups.setdefault(k,[]).append(float(v))
    result={}
    for k,values in groups.items():
        if task=="classification":
            result[k]=(sum(values)+50*default)/(len(values)+50)
        elif len(values)>=30:
            result[k]=float(np.median(values))
    return {"type":"baseline","name":name,"task":task,"default":default,"groups":result,"rows":len(recent)}

def fit(name,task,frame,label,config,args,smoke=False):
    if config["family"] in {"constant","group","recent_group"}:
        return fit_baseline(name,task,frame,label,config["family"])
    raw,schema=create_features(name,frame,config["mode"])
    pre=fit_preprocessor(raw,schema)
    x=p4.transform(pre,raw,schema); y=frame[label].to_numpy()
    if config["family"]=="catboost_mae":
        model=CatBoostRegressor(iterations=8 if smoke else 200, depth=5, learning_rate=.06, loss_function="MAE",
                                random_seed=args.seed, thread_count=args.threads, verbose=False, allow_writing_files=False, task_type="CPU")
        model.fit(x,y)
    else:
        model=p4.fit(task,{**config,"seed":args.seed,"threads":args.threads,"smoke":smoke},x,y)
    return {"type":"ml","name":name,"task":task,"mode":config["mode"],"schema":schema,
            "preprocessor":pre,"estimator":model}

def predict(bundle,frame):
    if bundle["type"]=="baseline":
        p=np.asarray([bundle["groups"].get(k,bundle["default"]) for k in keys(bundle["name"],frame)],dtype=float)
    else:
        raw,schema=create_features(bundle["name"],frame,bundle["mode"])
        if schema!=bundle["schema"]: raise ValueError("Feature schema changed")
        x=p4.transform(bundle["preprocessor"],raw,schema)
        p=p4.predict(bundle["task"],bundle["estimator"],x)
    if not np.isfinite(p).all(): raise ValueError("Invalid predictions")
    return p

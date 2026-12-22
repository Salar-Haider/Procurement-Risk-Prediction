"""Aggregate-only metrics, review capacity policy and group-bootstrap intervals."""
import numpy as np
import pandas as pd
from sklearn.metrics import (average_precision_score, roc_auc_score, brier_score_loss,
    log_loss, precision_recall_fscore_support, confusion_matrix, mean_absolute_error,
    mean_squared_error, median_absolute_error, r2_score)

def count_support(y):
    y = np.asarray(y)
    return {"rows":len(y),"positive":int(y.sum()),"prevalence":float(y.mean())}

def classification(y,p):
    y,p = np.asarray(y), np.asarray(p)
    out = count_support(y)
    out.update(average_precision=float(average_precision_score(y,p)) if 0<y.sum()<len(y) else None,
               roc_auc=float(roc_auc_score(y,p)) if 0<y.sum()<len(y) else None,
               brier=float(brier_score_loss(y,p)), log_loss=float(log_loss(y,p,labels=[0,1])))
    bins = np.minimum((p*10).astype(int),9)
    ece, rows = 0., []
    for b in range(10):
        mask = bins==b
        if mask.any():
            avg, obs = float(p[mask].mean()),float(y[mask].mean())
            ece += mask.mean()*abs(avg-obs)
            rows.append({"bin":b,"rows":int(mask.sum()),"mean_probability":avg,"observed_rate":obs})
    out.update(ece=float(ece), calibration_bins=rows)
    return out

def regression(y,p):
    return {"rows":len(y),"mae":float(mean_absolute_error(y,p)),
            "rmse":float(np.sqrt(mean_squared_error(y,p))),"median_ae":float(median_absolute_error(y,p)),
            "r2":float(r2_score(y,p)) if len(y)>1 else None}

def cutoff(p, capacity):
    """Largest complete tied-score prefix within capacity; no random tie split."""
    values,counts=np.unique(p,return_counts=True)
    allowed=np.cumsum(counts[::-1]) <= int(len(p)*capacity)
    return float(values[::-1][np.flatnonzero(allowed)[-1]]) if allowed.any() else float(np.nextafter(1.,2.))

def policy(p, high, total):
    return {"high_threshold":cutoff(p,high),"medium_threshold":cutoff(p,total),
            "high_capacity":high,"total_capacity":total,
            "meaning":"Review priority only; frozen based on validation-policy capacity; future rates may differ."}

def review(y,p,thresholds):
    y,p=np.asarray(y),np.asarray(p)
    h,m=thresholds["high_threshold"],thresholds["medium_threshold"]
    out = {}
    for name, cut in (("high",h),("medium_or_high",m)):
        selected=p>=cut
        precision,recall,f1,_=precision_recall_fscore_support(y,selected,average="binary",zero_division=0)
        tn,fp,fn,tp=confusion_matrix(y,selected,labels=[0,1]).ravel()
        out[name]={"threshold":cut,"review_fraction":float(selected.mean()),"precision":float(precision),
                   "recall":float(recall),"f1":float(f1),"tn":int(tn),"fp":int(fp),"fn":int(fn),"tp":int(tp)}
    out["bands"]={}
    for name, mask in (("low",p<m),("medium",(p>=m)&(p<h)),("high",p>=h)):
        out["bands"][name]={"rows":int(mask.sum()),"positive":int(y[mask].sum()),
                            "observed_rate":float(y[mask].mean()) if mask.any() else None,
                            "mean_probability":float(p[mask].mean()) if mask.any() else None}
    return out

def subgroups(frame, y, p, name, task, thresholds=None):
    y,p=np.asarray(y),np.asarray(p)
    history="supplier_prior_awards" if name=="ith" else "supplier_prior_resolutions"
    cols=["cpv_division","sector"] if name=="ith" else ["workflow","spend_area"]
    groups={col:frame[col].fillna("(missing)").astype(str).to_numpy() for col in cols}
    groups["decision_year"]=frame.decision_at.dt.year.astype(str).to_numpy()
    groups["supplier_history"]=np.where(frame[history].isna(),"missing",np.where(frame[history]==0,"zero","established"))
    result={}
    for dim, values in groups.items():
        rows=[]
        for v in sorted(set(values)):
            mask=values==v
            n=int(mask.sum())
            if n < 50 or (task=="classification" and min(y[mask].sum(),n-y[mask].sum())<10):
                # Avoid reporting small outcome counts or unstable metrics.
                rows.append({"cohort":v,"rows":n,"status":"insufficient support; outcomes suppressed"})
                continue
            r=classification(y[mask],p[mask]) if task=="classification" else regression(y[mask],p[mask])
            r.pop("calibration_bins",None)
            if task=="classification":
                r["review"]=review(y[mask],p[mask],thresholds)["medium_or_high"]
            rows.append({"cohort":v,**r})
        result[dim]=rows
    return result

def bootstrap(y,p,groups,task,seed,reps):
    """Cluster resampling by document/award group, conditional on fitted model."""
    y,p=np.asarray(y),np.asarray(p)
    _,inv=np.unique(np.asarray(groups),return_inverse=True)
    n=int(inv.max())+1
    rng=np.random.default_rng(seed)
    scores={"average_precision":[],"brier":[]} if task=="classification" else {"mae":[]}
    for _ in range(reps):
        w=np.bincount(rng.integers(n,size=n),minlength=n)[inv]
        if task=="classification":
            if np.sum(w*y)==0 or np.sum(w*(1-y))==0:
                continue
            scores["average_precision"].append(average_precision_score(y,p,sample_weight=w))
            scores["brier"].append(brier_score_loss(y,p,sample_weight=w))
        else:
            scores["mae"].append(mean_absolute_error(y,p,sample_weight=w))
    return {"method":"95% percentile group bootstrap; fixed model, not retraining uncertainty","requested":reps,
            "intervals":{k:{"valid_replicates":len(v),"lower":float(np.quantile(v,.025)) if v else None,
                            "upper":float(np.quantile(v,.975)) if v else None} for k,v in scores.items()}}

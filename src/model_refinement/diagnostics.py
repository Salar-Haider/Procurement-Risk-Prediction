"""Calibration candidates and development-only uncertainty diagnostics."""
import numpy as np
from sklearn.isotonic import IsotonicRegression
from sklearn.metrics import average_precision_score,brier_score_loss,mean_absolute_error
from src.model_training import metrics,models

def calibration_candidates(y,p):
    y,p=np.asarray(y),np.asarray(p)
    result={"raw":None}
    if min(y.sum(),len(y)-y.sum())>=10:
        sigmoid,method=models.fit_calibrator(y,p)
        if sigmoid is not None: result["sigmoid"]=sigmoid
    if min(y.sum(),len(y)-y.sum())>=100 and np.unique(p).size>=10:
        result["isotonic"]=IsotonicRegression(out_of_bounds="clip").fit(p,y)
    return result

def apply_calibrator(method,model,p):
    if method=="raw": return p
    if method=="sigmoid": return models.calibrated(model,p)
    if method=="isotonic": return np.asarray(model.predict(p))
    raise ValueError("Unknown calibrator")

def adaptive_bins(y,p,bins=10):
    """Equal-frequency approximate bins; tied scores remain together."""
    y,p=np.asarray(y),np.asarray(p)
    cuts=np.unique(np.quantile(p,np.linspace(0,1,bins+1)[1:-1]))
    # Exclude boundaries at extremes; do not divide ties across bins.
    cuts=cuts[(cuts>p.min())&(cuts<p.max())]
    ix=np.searchsorted(cuts,p,side="right")
    result=[]
    for i in np.unique(ix):
        m=ix==i; n=int(m.sum()); pos=int(y[m].sum())
        result.append({"rows":n,"positive":pos,"mean_probability":float(p[m].mean()),
                       "observed_rate":float(y[m].mean()),"low_support":n<50 or min(pos,n-pos)<10})
    return {"bins":result,"ece":float(sum(b["rows"]*abs(b["mean_probability"]-b["observed_rate"]) for b in result)/len(y)),
            "mean_probability":float(p.mean()),"observed_rate":float(y.mean())}

def classify(y,p):
    r=metrics.classification(y,p); r["adaptive_calibration"]=adaptive_bins(y,p)
    return r

def paired_intervals(y,p,b,groups,task,seed,reps):
    y,p,b=np.asarray(y),np.asarray(p),np.asarray(b)
    _,inv=np.unique(np.asarray(groups),return_inverse=True)
    n=int(inv.max())+1; rng=np.random.default_rng(seed)
    values={"ap_gain":[],"brier_improvement":[]} if task=="classification" else {"mae_improvement":[]}
    for _ in range(reps):
        w=np.bincount(rng.integers(n,size=n),minlength=n)[inv]
        if task=="classification":
            if np.sum(w*y)==0 or np.sum(w*(1-y))==0: continue
            values["ap_gain"].append(average_precision_score(y,p,sample_weight=w)-average_precision_score(y,b,sample_weight=w))
            values["brier_improvement"].append(brier_score_loss(y,b,sample_weight=w)-brier_score_loss(y,p,sample_weight=w))
        else:
            values["mae_improvement"].append(mean_absolute_error(y,b,sample_weight=w)-mean_absolute_error(y,p,sample_weight=w))
    return {k:{"valid":len(v),"lower":float(np.quantile(v,.025)) if v else None,"upper":float(np.quantile(v,.975)) if v else None} for k,v in values.items()}

def group_interval(y,p,groups,coverage=.90):
    """Calibrate on maximum absolute residual within each group.
    No guaranteed coverage under temporal drift or selection; diagnostic only.
    """
    import pandas as pd
    a=pd.DataFrame({"g":groups,"resid":np.abs(np.asarray(y)-np.asarray(p))})
    r=np.sort(a.groupby("g").resid.max().to_numpy())
    k=int(np.ceil((len(r)+1)*coverage))
    if not len(r) or k>len(r): return None
    return float(r[k-1])

def interval_metrics(y,p,radius,groups):
    import pandas as pd
    if radius is None: return None
    lo=np.maximum(0,p-radius); hi=p+radius
    ok=(np.asarray(y)>=lo)&(np.asarray(y)<=hi)
    return {"row_coverage":float(ok.mean()),"all_rows_group_coverage":float(pd.DataFrame({"g":groups,"ok":ok}).groupby("g").ok.all().mean()),
            "mean_width_days":float(np.mean(hi-lo)),"radius_days":radius}

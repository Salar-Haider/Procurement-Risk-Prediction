"""Bounded CPU experiments on fixed conditional first-receipt data.

One ordered three-bin classifier produces monotonic 30/60-day probabilities.
Separate duration model. Train-only transforms, selection-only comparisons,
calibration-only temperature scaling, held-out evaluation after freeze.
"""
from __future__ import annotations
import math
import numpy as np
import pandas as pd
from scipy import sparse
from scipy.optimize import minimize_scalar
from scipy.special import softmax
from sklearn.metrics import (mean_absolute_error, mean_squared_error, median_absolute_error,
                             average_precision_score, roc_auc_score, brier_score_loss, log_loss)
from sklearn.linear_model import LogisticRegression, Ridge
from catboost import CatBoostClassifier, CatBoostRegressor
from xgboost import XGBClassifier, XGBRegressor
from lightgbm import LGBMClassifier, LGBMRegressor
import joblib

from src.model_training.models import make_preprocessor,transform
from src.model_training.data import normalize_features
from .data import FEATURES,HISTORY,META,TARGETS,PARTITIONS,WINDOWS,CUTOFF

SEED=42
CLASSES=np.array([0,1,2])
MIN_SUPPORT={'train':100,'selection':50,'calibration':50,'test':100,'test_unseen_supplier':50}


def validate_frame(frame):
    if set(frame.columns)!=set(FEATURES)|set(META)|set(TARGETS) or not frame.row_key.is_unique:
        raise ValueError('Unexpected schema or duplicate model rows')
    if frame[list(META)].isna().any().any() or set(frame.partition)!=set(PARTITIONS):
        raise ValueError('Missing metadata or partition')
    if (frame.groupby('group_key').partition.nunique()>1).any():
        raise ValueError('Document overlap')
    unseen=set(frame.loc[frame.partition=='test_unseen_supplier','supplier_key'])
    others=set(frame.loc[frame.partition!='test_unseen_supplier','supplier_key'])
    if unseen&others: raise ValueError('Supplier holdout overlap')
    dur=frame.duration_days.to_numpy(float)
    if not np.isfinite(dur).all() or not ((dur>0)&(dur<=90)).all():
        raise ValueError('Duration outside fixed follow-up')
    if not np.array_equal(frame.receipt_bin.to_numpy(),np.where(dur<=30,0,np.where(dur<=60,1,2))):
        raise ValueError('Ordered labels inconsistent')
    if not ((frame.label_at>frame.decision_at)&(frame.label_at<=frame.maturity_at)&
            (frame.maturity_at==frame.decision_at+pd.Timedelta(days=90))).all():
        raise ValueError('Fixed maturity or timestamp mismatch')
    for p in PARTITIONS:
        f=frame.loc[frame.partition==p]
        a,b=WINDOWS['test' if p=='test_unseen_supplier' else p]
        end={'train':'2018-07-01','selection':'2018-11-01','calibration':'2018-11-01',
             'test':CUTOFF,'test_unseen_supplier':CUTOFF}[p]
        if not ((f.decision_at>=pd.Timestamp(a))&(f.decision_at<pd.Timestamp(b))&
                (f.maturity_at<pd.Timestamp(end))).all():
            raise ValueError(f'Partition chronology mismatch: {p}')
    normalize_features(frame,FEATURES)
    # Development gate only. Sparse test strata are disclosed, not used to
    # decide model family or rerun experimental feature selection.
    for p in ('train','selection','calibration'):
        f=frame.loc[frame.partition==p]
        counts=np.bincount(f.receipt_bin.to_numpy(int),minlength=3)
        if counts.min()<MIN_SUPPORT[p]:
            raise ValueError(f'Insufficient development support for all 3 bins: {p} {counts.tolist()}')


def probabilities(model,X):
    if isinstance(model,LGBMClassifier):
        p=np.asarray(model.booster_.predict(X),dtype=float)
    else:
        p=np.asarray(model.predict_proba(X),dtype=float)
    if p.ndim!=2 or p.shape[1]!=3 or not np.array_equal(np.asarray(model.classes_),CLASSES):
        raise ValueError('Three ordered classes required')
    return check_p(p)


def check_p(p):
    p=np.asarray(p,dtype=float)
    if p.ndim!=2 or p.shape[1]!=3 or not np.isfinite(p).all() or (p<0).any():
        raise ValueError('Invalid ordered distribution')
    s=p.sum(axis=1)
    if not np.allclose(s,1.,atol=1e-5): raise ValueError('Distribution does not sum to one')
    return p/s[:,None]


def durations(model,X):
    raw=model.booster_.predict(X) if isinstance(model,LGBMRegressor) else model.predict(X)
    pred=np.expm1(np.clip(np.asarray(raw,dtype=float),0,np.log1p(90)))
    if not np.isfinite(pred).all(): raise ValueError('Invalid duration prediction')
    return pred


def baselines(train,frame,prior=20.0):
    """All population constants from train only; shrink historical data toward them."""
    center=float(np.median(train.duration_days))
    freq=np.bincount(train.receipt_bin.to_numpy(int),minlength=3).astype(float)
    freq/=freq.sum()
    n=frame.prior_receipts_90.to_numpy(float)
    d=frame.prior_mean_days_90.fillna(center).to_numpy(float)
    r30=frame.prior_late30_rate_90.fillna(freq[1]+freq[2]).to_numpy(float)
    r60=frame.prior_late60_rate_90.fillna(freq[2]).to_numpy(float)
    empirical=np.column_stack([1-r30,r30-r60,r60])
    histp=(n[:,None]*empirical+prior*freq)/(n[:,None]+prior)
    return {'global':(np.full(len(frame),center),np.tile(freq,(len(frame),1))),
            'supplier_history':((n*d+prior*center)/(n+prior),check_p(histp))}


def estimator(task,family,threads):
    n=160
    if task=='duration':
        if family=='linear': return Ridge(alpha=10.,solver='lsqr')
        if family=='catboost': return CatBoostRegressor(iterations=n,depth=5,learning_rate=.06,
            random_seed=SEED,thread_count=threads,verbose=False,allow_writing_files=False,task_type='CPU')
        if family=='xgboost': return XGBRegressor(n_estimators=n,max_depth=5,learning_rate=.06,
            random_state=SEED,n_jobs=threads,tree_method='hist',device='cpu',verbosity=0)
        if family=='lightgbm': return LGBMRegressor(n_estimators=n,num_leaves=23,learning_rate=.06,
            random_state=SEED,n_jobs=threads,verbosity=-1,deterministic=True,force_col_wise=True)
    else:
        if family=='linear': return LogisticRegression(C=.3,max_iter=500,random_state=SEED)
        if family=='catboost': return CatBoostClassifier(iterations=n,depth=5,learning_rate=.06,loss_function='MultiClass',
            random_seed=SEED,thread_count=threads,verbose=False,allow_writing_files=False,task_type='CPU')
        if family=='xgboost': return XGBClassifier(n_estimators=n,max_depth=5,learning_rate=.06,
            objective='multi:softprob',num_class=3,random_state=SEED,n_jobs=threads,tree_method='hist',device='cpu',verbosity=0)
        if family=='lightgbm': return LGBMClassifier(n_estimators=n,num_leaves=23,learning_rate=.06,
            objective='multiclass',random_state=SEED,n_jobs=threads,verbosity=-1,deterministic=True,force_col_wise=True)
    raise ValueError(f'Unsupported {task} {family}')


def binned_ece(y,p):
    # Fixed equal-width bins; ECE is a descriptive calibration diagnostic.
    bins=np.minimum((p*10).astype(int),9)
    total=len(p); out=0.; detail=[]
    for k in range(10):
        mask=bins==k
        if mask.any():
            observed=float(y[mask].mean());pred=float(p[mask].mean())
            detail.append({'bin':k,'n':int(mask.sum()),'observed':observed,'predicted':pred})
            out+=mask.mean()*abs(observed-pred)
    return float(out),detail


def horizon_metric(y,p):
    n=len(y);pos=int(y.sum())
    ece,bins=binned_ece(y,p)
    return {'items':n,'positive':pos,'negative':n-pos,'prevalence':float(y.mean()),
            'brier':float(brier_score_loss(y,p)),'mean_probability':float(p.mean()),
            'average_precision':float(average_precision_score(y,p)) if 0<pos<n else None,
            'roc_auc':float(roc_auc_score(y,p)) if 0<pos<n else None,
            'ece10':ece,'calibration_bins':bins}


def classification_metrics(frame,p):
    y=frame.receipt_bin.to_numpy(int)
    p=check_p(p)
    return {'multiclass_log_loss':float(log_loss(y,p,labels=CLASSES)),
            'after30':horizon_metric((y>=1).astype(int),p[:,1]+p[:,2]),
            'after60':horizon_metric((y==2).astype(int),p[:,2]),
            'monotonicity_violations':int(np.sum(p[:,2]>p[:,1]+p[:,2]))}


def regression_metrics(frame,d):
    y=frame.duration_days.to_numpy(float);err=d-y
    return {'mae_days':float(mean_absolute_error(y,d)),
            'median_absolute_error_days':float(median_absolute_error(y,d)),
            'rmse_days':float(mean_squared_error(y,d)**.5),
            'p90_absolute_error_days':float(np.quantile(abs(err),.9)),
            'mean_error_days':float(err.mean())}


def apply_temperature(p,t):
    if not math.isfinite(t) or t<=0:raise ValueError('Invalid temperature')
    return check_p(softmax(np.log(np.clip(check_p(p),1e-9,1.0))/t,axis=1))


def fit_temperature(y,p):
    def objective(logt):
        return log_loss(y,apply_temperature(p,math.exp(logt)),labels=CLASSES)
    result=minimize_scalar(objective,bounds=(math.log(.25),math.log(4.0)),method='bounded')
    t=float(math.exp(result.x)) if result.success else 1.0
    return t if objective(math.log(t))<objective(0.) else 1.0


def document_bootstrap(frame,delta,repeats=200):
    """Group bootstrap of paired per-row loss, not iid row resampling."""
    by=pd.DataFrame({'doc':frame.group_key.to_numpy(),'delta':delta}).groupby('doc').delta.agg(['sum','size'])
    a=by['sum'].to_numpy(float);n=by['size'].to_numpy(float)
    rng=np.random.default_rng(SEED)
    sampled=[]
    for _ in range(repeats):
        i=rng.integers(0,len(a),size=len(a))
        sampled.append(a[i].sum()/n[i].sum())
    return {'difference':float(np.mean(delta)),'interval_95':[float(q) for q in np.quantile(sampled,[.025,.975])],
            'groups':len(a),'repeats':repeats,'negative_better':True}


def selected_score(task,frame,pred):
    return (float(mean_absolute_error(frame.duration_days,pred)) if task=='duration'
            else float(log_loss(frame.receipt_bin,pred,labels=CLASSES)))


def fit_candidates(train,selection,threads):
    results=[];best={}
    # Baselines participate in selection; ML may lose. No pressure to promote.
    for task,j in [('duration',0),('distribution',1)]:
        for name,pred in baselines(train,selection).items():
            score=selected_score(task,selection,pred[j])
            spec={'task':task,'family':name,'features':'baseline','selection_loss':score}
            results.append(spec)
            if task not in best or score<best[task]['selection_loss']:
                best[task]={**spec,'model':None,'preprocessor':None,'schema':None}
    for schema_name,schema in [('history_only',HISTORY),('history_and_context',FEATURES)]:
        # Shared preprocessing fits solely on train. Context is unverified
        # retrospective data; history-only ablation participates explicitly.
        if schema_name=='history_only':
            # ColumnTransformer handles empty categorical list via drop.
            pass
        prep=make_preprocessor(schema)
        prep.fit(normalize_features(train,schema))
        X=transform(prep,train,schema);V=transform(prep,selection,schema)
        for task in ('duration','distribution'):
            y=np.log1p(train.duration_days.to_numpy(float)) if task=='duration' else train.receipt_bin.to_numpy(int)
            for family in ('linear','catboost','xgboost','lightgbm'):
                model=estimator(task,family,threads);model.fit(X,y)
                pred=durations(model,V) if task=='duration' else probabilities(model,V)
                score=selected_score(task,selection,pred)
                spec={'task':task,'family':family,'features':schema_name,'selection_loss':score}
                results.append(spec)
                print(f'{task} {schema_name} {family}: selection loss={score:.5f}',flush=True)
                if score<best[task]['selection_loss']:
                    best[task]={**spec,'model':model,'preprocessor':prep,'schema':schema}
    return results,best


def predict_selected(spec,train,frame):
    task=spec['task']
    if spec['model'] is None:
        return baselines(train,frame)[spec['family']][0 if task=='duration' else 1]
    X=transform(spec['preprocessor'],frame,spec['schema'])
    return durations(spec['model'],X) if task=='duration' else probabilities(spec['model'],X)


def run(frame,out,threads,bootstrap=200):
    validate_frame(frame)
    train=frame.loc[frame.partition=='train'].copy()
    selection=frame.loc[frame.partition=='selection'].copy()
    cal=frame.loc[frame.partition=='calibration'].copy()
    candidates,best=fit_candidates(train,selection,threads)
    # Frozen model IDs before any held-out metric. Calibration never refits
    # base estimators; test labels never enter selection or calibration.
    raw_cal=predict_selected(best['distribution'],train,cal)
    temp=fit_temperature(cal.receipt_bin.to_numpy(int),raw_cal)
    frozen={k:{x:v for x,v in s.items() if x not in ('model','preprocessor','schema')} for k,s in best.items()}
    import json
    (out/'selection_frozen.json').write_text(json.dumps({'winners':frozen,'temperature':temp,
        'candidates':candidates,'test_not_used_for_selection':True},indent=2),encoding='utf-8')
    report={'candidate_selection':candidates,'winners':frozen,'temperature':temp,
            'calibration_before':classification_metrics(cal,raw_cal),
            'calibration_after':classification_metrics(cal,apply_temperature(raw_cal,temp)),
            'tests':{},'status':'experimental only; no production or SLA claim'}
    for part in ('test','test_unseen_supplier'):
        f=frame.loc[frame.partition==part].copy()
        d=predict_selected(best['duration'],train,f);pr=predict_selected(best['distribution'],train,f)
        p=apply_temperature(pr,temp)
        bl=baselines(train,f)
        y=f.duration_days.to_numpy(float);yb=f.receipt_bin.to_numpy(int)
        report['tests'][part]={'selected_duration':regression_metrics(f,d),
            'selected_distribution_uncalibrated':classification_metrics(f,pr),
            'selected_distribution_calibrated':classification_metrics(f,p),
            'baselines':{name:{'duration':regression_metrics(f,a),'distribution':classification_metrics(f,b)}
                         for name,(a,b) in bl.items()},
            'paired_document_bootstrap':{name:{
              'mae_difference':document_bootstrap(f,abs(d-y)-abs(a-y),bootstrap),
              'brier_after30_difference':document_bootstrap(f,(p[:,1]+p[:,2]-(yb>=1))**2-
                  (b[:,1]+b[:,2]-(yb>=1))**2,bootstrap),
              'brier_after60_difference':document_bootstrap(f,(p[:,2]-(yb==2))**2-
                  (b[:,2]-(yb==2))**2,bootstrap)}
              for name,(a,b) in bl.items()},
            'support':{'minimum_positive_and_negative':MIN_SUPPORT[part],
              'after30':bool(min((yb>=1).sum(),(yb==0).sum())>=MIN_SUPPORT[part]),
              'after60':bool(min((yb==2).sum(),(yb<2).sum())>=MIN_SUPPORT[part])},
            'cold_history_rows':int((f.prior_receipts_90==0).sum()),
            'observed_bins':np.bincount(yb,minlength=3).tolist()}
        print(part,report['tests'][part]['selected_duration'],flush=True)
    # Bundle is only a trusted local experimental artifact; never loaded by API.
    constants={'train_median':float(train.duration_days.median()),
               'train_frequencies':(np.bincount(train.receipt_bin.to_numpy(int),minlength=3)/len(train)).tolist(),
               'history_shrinkage':20.0}
    joblib.dump({'status':'experimental','selected':best,'temperature':temp,'constants':constants,
                 'conditional_followup_days':90,'feature_schema':FEATURES},out/'receipt_experimental.joblib',compress=3)
    return report

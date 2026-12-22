"""Load verified development rows only and construct maturity-purged time folds."""
from __future__ import annotations
import json
import duckdb
import numpy as np
import pandas as pd
from src.model_training.data import FEATURES, LABELS, META, normalize_features, sha256, run_id

DEV = ("train", "validation")
def load_development(root, source_id, prior_id, threads, *, smoke=False):
    base = root / "data/processed"
    folder = base / "model_data" / run_id(source_id)
    rp = folder / "phase3_report.json"
    report = json.loads(rp.read_text(encoding="utf-8"))
    if report["status"] != "experimental prepared datasets; no training or deployment approval":
        raise ValueError("Incomplete Phase 3 report")
    prior_path = base / "experiments" / run_id(prior_id) / "phase4_report.json"
    prior = json.loads(prior_path.read_text(encoding="utf-8"))
    if (prior["status"] != "experimental evaluation only; no approval" or
        prior["model_data_run"] != source_id or prior["run_id"] != prior_id or
        prior["phase3_report_sha256"] != sha256(rp) or bool(prior["fixture_smoke"]) != smoke):
        raise ValueError("Phase 4 provenance mismatch")
    for name, suffix,key,hashkey in (
        ("eligibility","eligibility_report.json","eligibility_run","eligibility_report_sha256"),
        ("ith","report.json","ith_run","ith_input_report_sha256"),
        ("bpi","report.json","bpi_run","bpi_input_report_sha256")):
        path = base/name/run_id(report[key])/suffix
        if sha256(path)!=report[hashkey]: raise ValueError(f"Upstream report mismatch: {name}")
    frames={}
    with duckdb.connect() as con:
        con.execute(f"SET threads={int(threads)}")
        con.execute("SET memory_limit='2GB'")
        for name, schema in FEATURES.items():
            spec=report[name]["split"]; labels=LABELS[name]
            path=folder/f"{name}_experimental.parquet"
            if spec["file"]!=path.name or sha256(path)!=spec["file_sha256"] or prior["input_files"][name]!=spec["file_sha256"]:
                raise ValueError(f"Data hash mismatch: {name}")
            if spec["features"]!=schema or spec["labels"]!=list(labels): raise ValueError("Unexpected data schema")
            # Only the development rows are returned by DuckDB. No previous test score/prediction/label enters refinement.
            frame=con.execute("SELECT * FROM read_parquet(?) WHERE partition IN ('train','validation')",[str(path)]).df()
            validate(name, frame, spec)
            frames[name]=frame
    return report,{"phase3_sha256":sha256(rp),"phase4_sha256":sha256(prior_path),"phase4_run":prior_id,
                   "input_files":prior["input_files"]},frames

def validate(name, frame, spec):
    schema,labels=FEATURES[name],LABELS[name]
    if set(frame.columns)!=set(META)|set(labels)|set(schema) or set(frame.partition)!=set(DEV):
        raise ValueError("Expected development-only schema")
    if not frame.row_key.is_unique or frame[["row_key","group_key","decision_at","label_at"]].isna().any().any():
        raise ValueError("Invalid row/group/time metadata")
    if (frame.groupby("group_key").partition.nunique()>1).any() or (frame.label_at<=frame.decision_at).any():
        raise ValueError("Group overlap or invalid outcome chronology")
    if not frame[labels[0]].isin([0,1]).all(): raise ValueError("Invalid label")
    if name=="ith":
        severity=frame[labels[1]].to_numpy(dtype=float)
        duration=frame[labels[2]].to_numpy(dtype=float)
        if not np.isfinite(severity).all() or not np.isfinite(duration).all() or (severity<0).any() or (duration<=0).any() or not ((severity>0)==(frame[labels[0]]==1)).all():
            raise ValueError("Invalid regression labels")
    start=pd.Timestamp(spec["boundaries"]["validation_start"]); end=pd.Timestamp(spec["boundaries"]["test_start"])
    for part,lo,hi in (("train",None,start),("validation",start,end)):
        d=frame[frame.partition==part]; sup=spec["class_support"][part]
        if len(d)!=sup["rows"] or int(d[labels[0]].sum())!=sup["positive"]: raise ValueError("Development support mismatch")
        if (d.decision_at>=hi).any() or (d.label_at>=hi).any() or (lo is not None and (d.decision_at<lo).any()): raise ValueError("Development maturity mismatch")
    normalize_features(frame,schema)

def support(f,label):
    return {"rows":len(f),"positive":int(f[label].sum()),"groups":int(f.group_key.nunique()),
            "first_decision":str(f.decision_at.min()) if len(f) else None,
            "last_decision":str(f.decision_at.max()) if len(f) else None,
            "last_label":str(f.label_at.max()) if len(f) else None}

def adequate(f,label,minimum=10):
    n=int(f[label].sum())
    return min(n,len(f)-n)>=minimum

def temporal_folds(train, label, end, minimum=10):
    """Expanding training windows. Groups never straddle fit and score.
    Every training outcome precedes fold start; every scoring outcome precedes fold end.
    The latter restriction induces completion selection, reported explicitly.
    """
    t=train.sort_values("decision_at")
    cuts=[t.decision_at.iloc[int(len(t)*q)] for q in (.4,.6,.8)]+[pd.Timestamp(end)]
    if not all(a<b for a,b in zip(cuts,cuts[1:])): raise ValueError("Cannot form distinct chronological cuts")
    folds=[]; audit=[]
    spans=t.groupby("group_key").decision_at.agg(["min","max"])
    for start,stop in zip(cuts,cuts[1:]):
        raw_fit=t[t.decision_at<start]; raw_score=t[(t.decision_at>=start)&(t.decision_at<stop)]
        fit_groups=set(spans[spans["max"]<start].index)
        score_groups=set(spans[(spans["min"]>=start)&(spans["max"]<stop)].index)
        crossing=(set(raw_fit.group_key)-fit_groups)|(set(raw_score.group_key)-score_groups)
        # Entire groups crossing either boundary are purged, including groups continuing into later windows.
        fit=raw_fit[(raw_fit.label_at<start)&raw_fit.group_key.isin(fit_groups)]
        score=raw_score[(raw_score.label_at<stop)&raw_score.group_key.isin(score_groups)]
        use=adequate(fit,label,minimum) and adequate(score,label,minimum)
        audit.append({"start":str(start),"end":str(stop),"fit":support(fit,label),"score":support(score,label),
                      "excluded_fit":len(raw_fit)-len(fit),"excluded_score":len(raw_score)-len(score),
                      "crossing_groups":len(crossing),"usable":use})
        if use:
            assert not set(fit.group_key)&set(score.group_key)
            folds.append((fit,score))
    return folds,audit

def validation_roles(validation,label,end):
    """Repurposed (already inspected) validation, not fresh holdout.
    Fit calibration on first matured window, select calibration/thresholds on second,
    report diagnostic only on final window. No later role labels used earlier.
    """
    v=validation.sort_values("decision_at")
    a,b=[v.decision_at.iloc[int(len(v)*q)] for q in (.5,.75)]
    if a>=b: raise ValueError("Cannot form distinct validation roles")
    v=v.copy(); v["role"]=np.where(v.decision_at<a,"calibration",np.where(v.decision_at<b,"policy","diagnostic"))
    crossing=v.groupby("group_key").role.nunique()
    excluded=set(crossing[crossing>1].index)
    roles={}; audit={}
    for role,stop in (("calibration",a),("policy",b),("diagnostic",pd.Timestamp(end))):
        raw=v[v.role==role]; f=raw[(raw.label_at<stop)&~raw.group_key.isin(excluded)].drop(columns="role")
        roles[role]=f
        audit[role]={"raw_rows":len(raw),"excluded_rows":len(raw)-len(f),"end":str(stop),**support(f,label),"adequate":adequate(f,label)}
    return roles,{"crossing_groups":len(excluded),"roles":audit}

def feature_availability():
    return {"ith":{"confirmed":"Only schema and recorded date/history construction checked; snapshots are not versioned.",
                   "blocked":"Original contractual deadline and exact award-time publication/revision history absent; no outcome-derived history or post-award events added.",
                   "sensitivity":"Ablate calendar and latest-snapshot categories/amounts; even recorded history counts may be revised."},
            "bpi":{"confirmed":"Decision-time event attributes, earlier event counts, earlier-day other-document resolved history.",
                   "blocked":"No exact invoice identifier, observed event reporting delay unverified, 90-day future-conditioned cohort, one company.",
                   "sensitivity":"Ablate calendar, selected-resolution history and categorical context; no future events."},
            "shared":"Do not equate availability checks with true point-in-time snapshots. Fresh external data require source, compatible label, versions, chronology and disjoint identifiers."}

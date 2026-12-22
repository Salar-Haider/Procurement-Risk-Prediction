"""Fictional rows ONLY: validate actual CPU estimators, freeze and bundle contracts."""
import hashlib
import json
from pathlib import Path
import duckdb
import numpy as np
import pandas as pd
import pytest
from src.model_training.data import FEATURES,LABELS,validate_frame,validation_roles,normalize_features,sha256
from src.model_training.metrics import cutoff,policy,review,bootstrap
from src.model_training.__main__ import parse,run

def fictional(name, n=240):
    rng=np.random.default_rng(13)
    schema=FEATURES[name]
    labels=LABELS[name]
    frames=[]
    boundaries={"validation_start":"2019-01-01","test_start":"2020-01-01","end_exclusive":"2021-01-01"}
    for i,(p,start) in enumerate(zip(("train","validation","test","test_unseen_supplier"),("2018-01-01","2019-01-01","2020-01-01","2020-01-01"))):
        idx=np.arange(n)
        # 20-25% positives for testing all pipeline roles; no claim about actual data.
        y=(idx%4==0).astype(int)
        t=pd.Timestamp(start)+pd.to_timedelta(idx,unit="D")
        frame=pd.DataFrame({"row_key":[f"{name}_{i}_{j}" for j in idx],
          "group_key":[f"{i}_{j//2}" for j in idx],"supplier_key":[f"{i}_{j%12}" for j in idx],
          "decision_at":t,"label_at":t+pd.Timedelta(days=1),"partition":p,labels[0]:y})
        if name=="ith":
            frame[labels[1]]=y*(idx%13+1)
            frame[labels[2]]=5+idx%31
        for col,kind in schema.items():
            if kind=="numeric":
                frame[col]=rng.random(n)+y*1.1
            else:
                frame[col]=np.where(y==1,"A","B")
        frame.loc[4,schema.keys().__iter__().__next__()]=None
        frames.append(frame)
    f=pd.concat(frames,ignore_index=True)
    counts={p:{"rows":len(v),"positive":int(v[labels[0]].sum())} for p,v in f.groupby("partition")}
    spec={"features":schema,"labels":list(labels),"output_rows":len(f),"boundaries":boundaries,"class_support":counts}
    return f,spec

def test_validation_and_disjoint_roles():
    f,s=fictional("ith")
    validate_frame("ith",f,s)
    parts,audit=validation_roles(f,LABELS["ith"][0])
    groups=[set(v.group_key) for v in parts.values()]
    assert sum(map(len,groups))==len(set.union(*groups))
    assert parts["tune"].decision_at.max()<parts["calibrate"].decision_at.min()
    assert parts["calibrate"].decision_at.max()<parts["policy"].decision_at.min()
    assert sum(len(parts[k]) for k in ("tune","calibrate","policy"))+audit["dropped_crossing_rows"]==240

def test_guards():
    f,s=fictional("bpi")
    bad=f.copy()
    bad.loc[0,"target_first_resolution_cancelled"]=3
    with pytest.raises(ValueError,match="Nonbinary"):
        validate_frame("bpi",bad,s)
    bad=f.copy()
    bad.loc[240,"group_key"]=bad.loc[0,"group_key"]
    with pytest.raises(ValueError,match="group leakage"):
        validate_frame("bpi",bad,s)
    with pytest.raises(ValueError,match="exactly"):
        normalize_features(f,FEATURES["bpi"],strict=True)
    bad=f.copy()
    bad.loc[0,"receipt_month"]=float("inf")
    with pytest.raises(ValueError,match="Nonfinite"):
        validate_frame("bpi",bad,s)

def test_capacity_ties_and_bootstrap():
    p=np.array([.9,.9,.7,.6,.1,.1,.1,.1,.1,.1])
    y=np.array([1,0,1,0,0,0,1,0,0,0])
    assert cutoff(p,.1)>1
    assert cutoff(p,.2)==.9
    t=policy(p,.2,.4)
    r=review(y,p,t)
    assert r["high"]["review_fraction"]<=.2
    assert r["medium_or_high"]["review_fraction"]<=.4
    b=bootstrap(y,p,np.arange(len(y))//2,"classification",42,20)
    assert b["intervals"]["brier"]["valid_replicates"]>0

def fixture_root(root):
    base=root/"data/processed"
    source_id="123456789abc"
    folder=base/"model_data"/source_id
    folder.mkdir(parents=True)
    report={"status":"experimental prepared datasets; no training or deployment approval"}
    for name, suffix,key,hashkey in (
        ("eligibility","eligibility_report.json","eligibility_run","eligibility_report_sha256"),
        ("ith","report.json","ith_run","ith_input_report_sha256"),
        ("bpi","report.json","bpi_run","bpi_input_report_sha256")):
        location=base/name/source_id/suffix
        location.parent.mkdir(parents=True)
        location.write_text("{}")
        report[key]=source_id
        report[hashkey]=sha256(location)
    for name in FEATURES:
        f,s=fictional(name)
        path=folder/f"{name}_experimental.parquet"
        with duckdb.connect() as conn:
            conn.register("fiction",f)
            conn.execute("COPY fiction TO ? (FORMAT PARQUET)",[str(path)])
        s.update(file=path.name,file_sha256=sha256(path))
        report[name]={"split":s,"target_contract":{"fixture":True},"limitations":["fictional data"]}
    (folder/"phase3_report.json").write_text(json.dumps(report))
    return source_id

def test_tampered_input(tmp_path):
    from src.model_training.data import load_source
    source_id=fixture_root(tmp_path)
    path=tmp_path/"data/processed/model_data"/source_id/"ith_experimental.parquet"
    with path.open("ab") as f:
        f.write(b"tamper")
    with pytest.raises(ValueError,match="data hash mismatch"):
        load_source(tmp_path,source_id,1)

def test_full_cpu_fixture(tmp_path):
    source=fixture_root(tmp_path)
    args=parse(["--root",str(tmp_path),"--model-data-run",source,"--threads","1","--bootstrap","20"])
    target=run(args,smoke=True)
    report=json.loads(target.read_text())
    assert report["fixture_smoke"] is True
    assert report["status"]=="experimental evaluation only; no approval"
    assert sha256(target.parent/"frozen_development.json")==report["frozen_development_sha256"]
    for name,labels in LABELS.items():
        for i,label in enumerate(labels):
            dev=report["development"][name]["targets"][label]
            assert len(dev["trials"])==(10 if i==0 else 5)
            assert sha256(target.parent/dev["bundle"]["file"])==dev["bundle"]["sha256"]
            assert set(report["evaluation"][name][label])=={"test","test_unseen_supplier"}
            assert dev["bundle"]["max_absolute_difference"]<1e-6
            if i==0:
                assert len(dev["learning_curve"])==4
    assert (target.parent/"mlflow.db").is_file()

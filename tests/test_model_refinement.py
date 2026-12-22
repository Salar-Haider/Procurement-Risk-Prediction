"""Fictional fixtures only; no real data, no previous test use."""
import json
from pathlib import Path
import numpy as np
import pandas as pd
import pytest
from src.model_training.data import LABELS,FEATURES,sha256
from src.model_refinement.data import temporal_folds,validation_roles,load_development
from src.model_refinement.features import create_features
from src.model_refinement.diagnostics import adaptive_bins,group_interval,interval_metrics,paired_intervals
from src.model_refinement.__main__ import parse,run
from test_model_training import fixture_root,fictional

def fixture_prior(root):
    sid=fixture_root(root); base=root/"data/processed"
    rp=base/"model_data"/sid/"phase3_report.json"
    source=json.loads(rp.read_text())
    pid="abcdef123456"; folder=base/"experiments"/pid; folder.mkdir(parents=True)
    report={"status":"experimental evaluation only; no approval","fixture_smoke":True,
            "model_data_run":sid,"run_id":pid,"phase3_report_sha256":sha256(rp),
            "input_files":{k:source[k]["split"]["file_sha256"] for k in FEATURES}}
    (folder/"phase4_report.json").write_text(json.dumps(report))
    return sid,pid

def test_development_only_and_hash(tmp_path):
    s,p=fixture_prior(tmp_path)
    _,_,frames=load_development(tmp_path,s,p,1,smoke=True)
    for f in frames.values(): assert set(f.partition)=={"train","validation"} and len(f)==480
    path=tmp_path/"data/processed/model_data"/s/"ith_experimental.parquet"
    with path.open("ab") as f: f.write(b"changed")
    with pytest.raises(ValueError,match="Data hash mismatch"):
        load_development(tmp_path,s,p,1,smoke=True)

def test_group_maturity_cv():
    f,_=fictional("ith")
    train=f[f.partition=="train"].copy(); label=LABELS["ith"][0]
    # Make a group cross first cut and some outcome dates immature.
    train.loc[96,"group_key"]=train.loc[0,"group_key"]
    train.loc[1,"label_at"]=pd.Timestamp("2018-12-01")
    folds,audit=temporal_folds(train,label,"2019-01-01")
    assert len(folds)>=2
    for fit,score in folds:
        assert not set(fit.group_key)&set(score.group_key)
        assert fit.label_at.max()<score.decision_at.min()
        assert fit.decision_at.max()<score.decision_at.min()
    assert any(a["crossing_groups"] for a in audit)
    roles,audit=validation_roles(f[f.partition=="validation"],label,"2020-01-01")
    assert sum(len(v) for v in roles.values())<=240
    assert roles["calibration"].label_at.max()<roles["policy"].decision_at.min()
    assert roles["policy"].label_at.max()<roles["diagnostic"].decision_at.min()

def test_feature_guards_and_missingness():
    f,_=fictional("ith")
    for name in ("original","engineered","conservative"):
        x,s=create_features("ith",f,name)
        assert set(x)==set(s)
        assert not set(x)&{"row_key","group_key","supplier_key","decision_at","label_at","partition",*LABELS["ith"]}
    x,s=create_features("ith",f,"engineered")
    assert "award_lot_ratio" in x and "same_cpv_share" in x
    assert "award_year" not in create_features("ith",f,"conservative")[0]
    b,_=fictional("bpi"); x,s=create_features("bpi",b,"engineered")
    assert "stabilized_prior_cancel_rate" in x
    assert not set(x)&set(LABELS["bpi"])

def test_adaptive_ties_and_group_intervals():
    y=np.array([0,1,0,0,1,0,0,1,0,0]); p=np.full(len(y),.3)
    r=adaptive_bins(y,p); assert len(r["bins"])==1 and r["bins"][0]["rows"]==10
    groups=np.repeat(np.arange(30),2)
    y=np.arange(60.); p=y+np.tile([1,4],30)
    radius=group_interval(y,p,groups)
    assert radius==4. and interval_metrics(y,p,radius,groups)["all_rows_group_coverage"]==1
    q=paired_intervals(y,p,y+8,groups,"regression",42,20)
    assert q["mae_improvement"]["lower"]>0

def test_full_refinement(tmp_path):
    sid,pid=fixture_prior(tmp_path)
    args=parse(["--root",str(tmp_path),"--model-data-run",sid,"--phase4-run",pid,"--threads","1","--bootstrap","20"])
    target=run(args,smoke=True)
    r=json.loads(target.read_text())
    assert r["fixture_smoke"] and r["fresh_holdout"]["promotion"]=="blocked"
    assert sha256(target.parent/"frozen_development.json")==r["frozen_development_sha256"]
    for name,d in r["development"].items():
        assert d["folds_used"]>=2
        for label,dev in d["targets"].items():
            assert dev["bundle"]["max_absolute_difference"]<1e-6
            assert sha256(target.parent/dev["bundle"]["file"])==dev["bundle"]["sha256"]
            assert "diagnostic" in r["diagnostics"][name][label]["status"]
    assert r["development"]["ith"]["targets"][LABELS["ith"][1]]["conditional_positive"]
    assert (target.parent/"mlflow.db").exists()

def test_anac_probe(tmp_path):
    import gzip
    from src.model_refinement.anac_probe import audit
    entry={"ocid":"test1","awards":[{"id":"A","date":"2024-02-01T00:00:00Z"}],
           "contracts":[{"id":"C","awardID":"A","period":{"endDate":"2024-08-01T00:00:00Z"},
                         "implementation":{"milestones":[{"id":"M","type":"delivery","status":"met",
                             "dueDate":"2024-08-01T00:00:00Z","dateMet":"2024-09-01T00:00:00Z"}]}}]}
    path=tmp_path/"2024.jsonl.gz"
    with gzip.open(path,"wt",encoding="utf-8") as f: f.write(json.dumps(entry)+"\n")
    r=audit(path,2024)
    assert r["counts"]["post_2023_award_contracts_with_chronological_delivery_pair"]==1
    assert r["counts"]["records_with_versioned_release"]==0
    assert "not training" in r["status"]

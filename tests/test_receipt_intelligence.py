from copy import deepcopy
from pathlib import Path
import json

import numpy as np
import pandas as pd
import pytest

from src.receipt_intelligence.artifacts import read_json, require_hash, verify_artifacts, load_engine_inputs
from src.receipt_intelligence.policy import FEATURES, CATS, GROUPS, UNAVAILABLE, validate_profile, Support, duration_estimate
from src.receipt_intelligence.explain import exact_group_shapley, transformed_feature_map
from src.receipt_intelligence.engine import Intelligence
from src.model_training.models import make_preprocessor, transform
from src.model_training.data import normalize_features
from src.data_pipeline.sources import digest_file


def profile(n=40,r30=.25,r60=.05,mean=18,context="A"):
    return {"prior_orders":n+5,"prior_receipts_90":n,"prior_mean_days_90":mean,
            "prior_late30_rate_90":r30,"prior_late60_rate_90":r60,
            **{c:context for c in CATS}}


@pytest.mark.parametrize("edits",[
    {"prior_orders":True},{"prior_receipts_90":100},{"prior_orders":-1},
    {"prior_late30_rate_90":.234},{"prior_late60_rate_90":.5},
    {"prior_mean_days_90":float("inf")},{"prior_mean_days_90":1},
    {"prior_receipts_90":0},{"workflow":3},{"workflow":""},{"new_field":1},
    {"prior_receipts_90":40.5},{"prior_mean_days_90":91},
])
def test_invalid_profiles(edits):
    with pytest.raises(ValueError):
        validate_profile({**profile(),**edits})


def test_null_history_and_exact_schema():
    p={**profile(),"prior_orders":0,"prior_receipts_90":0,"prior_mean_days_90":None,
       "prior_late30_rate_90":None,"prior_late60_rate_90":None}
    assert validate_profile(p)==p
    del p["workflow"]
    with pytest.raises(ValueError): validate_profile(p)


def test_exact_interaction_shapley():
    a=profile()
    b=profile(n=60,r30=.4,r60=.1,mean=22,context="B")
    bg=pd.DataFrame([a,a])
    def f(x):
        return .1+.002*x.prior_receipts_90.to_numpy()+.1*(x.spend_area=="B").to_numpy()+.2*((x.workflow=="B")&(x.prior_receipts_90>40)).to_numpy()
    explanation=exact_group_shapley(b,bg,f)
    assert explanation["reference_probability"]==pytest.approx(.18)
    assert explanation["contributions"]==pytest.approx({"supplier_history":.14,"spend_context":.1,"order_workflow":.1})
    assert explanation["score"]==pytest.approx(.52)
    assert explanation["reconstruction_error"]<1e-12
    assert set.union(*(set(x) for x in GROUPS.values()))==set(FEATURES)


def test_support_guards():
    p=profile(); train=pd.DataFrame([p]*30+[profile(context="B")]*4)
    s=Support(train)
    assert s.check(p)["eligible"]
    assert not s.check(profile(context="B"))["eligible"]
    assert not s.check({**p,"workflow":"unseen"})["eligible"]
    assert not s.check({**p,"prior_orders":1000})["eligible"]
    assert not s.check({**p,"prior_receipts_90":0,"prior_mean_days_90":None,
                        "prior_late30_rate_90":None,"prior_late60_rate_90":None})["eligible"]


@pytest.fixture(scope="module")
def trained():
    # Policy and orchestration tests use a deterministic predictor double;
    # actual CatBoost integration is exercised against the frozen local run
    # in the CLI, without fitting or shipping another model.
    p=profile(); q=profile(60,.4,.1,22)
    training=pd.DataFrame([p,q,profile(80,.5,.1,29,context="B")]*30)
    prep=make_preprocessor(FEATURES)
    prep.fit(normalize_features(training,FEATURES))
    class PredictorDouble:
        def predict(self, frame):
            return .1+.005*frame.prior_receipts_90.to_numpy()
        def local_probability(self, p):
            return exact_group_shapley(p,training,self.predict)
        def native(self, frame):
            return {c:np.zeros((len(frame),2)) for c in FEATURES},np.zeros((len(frame),2)),{"native_max_logit_error":0.}
        def global_summary(self, frame):
            return {"partition":"train only","features":list(FEATURES),"verification":{"grouped_max_logit_error":0.}}
    engine=Intelligence.__new__(Intelligence)
    engine.constants={"train_median":15.,"history_shrinkage":20.}
    engine.provenance={"phase4d_run":"test"}
    engine.train=training
    engine.support=Support(training)
    engine.explainer=PredictorDouble()
    return engine,prep,training


def test_assessment_with_predictor_double_and_fitted_preprocessor(trained):
    engine,prep,train=trained
    p=profile()
    out=engine.assess(p)
    assert out["conditional_after30_probability"]==pytest.approx(.3)
    assert out["probability_explanation"]["reconstruction_error"]<1e-8
    assert set(transformed_feature_map(prep))==set(FEATURES)
    assert set(out["unavailable"])==set(UNAVAILABLE)
    assert "after60" in out["unavailable"]
    assert isinstance(out["recommendations"],list)
    g=engine.global_summary()
    assert g["partition"]=="train only"
    assert len(g["features"])==12


def test_duration_explanation():
    d=duration_estimate(profile(),{"train_median":15.0,"history_shrinkage":20.0})
    assert d["days"]==pytest.approx(17.)
    assert d["days"]==pytest.approx(d["training_median_days"]+d["history_adjustment_days"])


def test_scenario_does_not_mutate_and_abstains(trained):
    engine,*_=trained
    p=profile(); q=profile(60,.4,.1,22)
    snapshot=deepcopy(p)
    result=engine.compare(p,q)
    assert p==snapshot
    assert result["comparison_status"]=="experimental"
    assert result["conditional_after30_delta_percentage_points"]==pytest.approx(
        100*(result["scenario"]["conditional_after30_probability"]-result["baseline"]["conditional_after30_probability"]))
    assert "prior_receipts_90" in result["changed_values"]
    assert engine.compare(p,p)["conditional_after30_delta_percentage_points"]==pytest.approx(0)
    bad=engine.compare(p,{**q,"workflow":"unknown"})
    assert bad["comparison_status"]=="insufficient_evidence"
    assert bad["conditional_after30_delta_percentage_points"] is None
    assert bad["conditional_duration_delta_days"] is None
    assert bad["scenario"]["conditional_after30_probability"] is None
    assert bad["scenario"]["conditional_receipt_duration"] is None
    assert bad["scenario"]["probability_explanation"] is None
    assert bad["scenario"]["recommendations"][0]["rule_id"]=="R01"


def test_artifact_guard_and_json(tmp_path):
    with pytest.raises(ValueError): load_engine_inputs(tmp_path,"bad",False,2)
    with pytest.raises(ValueError): verify_artifacts(tmp_path,"../bad")
    path=tmp_path/"file.json"
    path.write_text('{"a": 1, "a": 2}')
    with pytest.raises(ValueError): read_json(path)
    path.write_text('{"a": NaN}')
    with pytest.raises(ValueError): read_json(path)
    path.write_text('{"a": 1}')
    require_hash(path,digest_file(path))
    fingerprint=digest_file(path)
    path.write_text('{"a": 2}')
    with pytest.raises(ValueError): require_hash(path,fingerprint)

"""Probability-space grouped Shapley and native CatBoost raw-logit TreeSHAP."""
from itertools import combinations
from math import factorial
import numpy as np
import pandas as pd

from src.model_training.models import transform
from src.receipt_models.experiment import check_p, apply_temperature
from .policy import GROUPS, FEATURES, HISTORY, CATS


def exact_group_shapley(profile, background, predict):
    """Exact 3-group interventional Shapley for the calibrated 30-day output.
    All eight coalitions use identical fixed training reference rows.
    """
    keys = tuple(GROUPS)
    m = len(keys)
    values = {}
    for n in range(m+1):
        for subset in combinations(keys,n):
            hybrid = background.copy(deep=True)
            for g in subset:
                for c in GROUPS[g]:
                    hybrid[c] = profile[c]
            scores = np.asarray(predict(hybrid), dtype=float)
            if scores.shape != (len(hybrid),) or not np.isfinite(scores).all() or not ((scores>=0)&(scores<=1)).all():
                raise ValueError("Invalid coalition probabilities")
            values[frozenset(subset)] = float(scores.mean())
    contrib = {}
    for g in keys:
        others = [k for k in keys if k != g]
        contrib[g] = sum(factorial(n)*factorial(m-n-1)/factorial(m) *
                         (values[frozenset(s)|{g}]-values[frozenset(s)])
                         for n in range(m) for s in combinations(others,n))
    base, total = values[frozenset()], values[frozenset(keys)]
    direct = float(predict(pd.DataFrame([profile]))[0])
    residual = abs(base+sum(contrib.values())-direct)
    if residual > 1e-8 or abs(total-direct)>1e-8:
        raise ValueError("Grouped Shapley does not reconstruct score")
    return {"method":"Exact interventional grouped Shapley over eight coalitions; calibrated P(T>30 | eligible T<=90)",
            "reference_probability":base, "contributions":contrib, "score":direct,
            "reconstruction_error":residual, "reference_rows":len(background),
            "units":"probability; multiply by 100 for percentage points",
            "caveat":"Associations versus a fixed training sample; hybrid coalitions can be unrealistic, not causal."}


def transformed_feature_map(prep):
    """Use fitted transformer metadata; never rely on encoded-column position guesses."""
    names = prep.get_feature_names_out()
    mapping = []
    for name in names:
        if name.startswith("num__"):
            field = name.removeprefix("num__").removeprefix("missingindicator_")
            hits = [field] if field in HISTORY else []
        elif name.startswith("cat__"):
            field = name.removeprefix("cat__")
            hits = [c for c in CATS if field.startswith(c+"_")]
        else:
            hits = []
        if len(hits) != 1:
            raise ValueError(f"Unknown or ambiguous transformed feature: {name}")
        mapping.append(hits[0])
    if set(mapping) != set(FEATURES):
        raise ValueError("Incomplete transformed feature coverage")
    return mapping


class Explainer:
    def __init__(self, spec, temperature, background, threads):
        self.model = spec["model"]
        self.prep = spec["preprocessor"]
        self.temperature = temperature
        self.background = background.copy(deep=True)
        self.threads = threads
        self.mapping = transformed_feature_map(self.prep)

    def predict(self, frame):
        X = transform(self.prep, frame, FEATURES)
        raw = check_p(np.asarray(self.model.predict_proba(X,thread_count=self.threads)))
        p = apply_temperature(raw, self.temperature)
        return p[:,1]+p[:,2]

    def local_probability(self, profile):
        return exact_group_shapley(profile, self.background, self.predict)

    def native(self, frame):
        from catboost import Pool
        from scipy.special import softmax
        X = transform(self.prep, frame, FEATURES)
        if X.shape[1] != len(self.mapping):
            raise ValueError("Transformed feature width mismatch")
        shap = np.asarray(self.model.get_feature_importance(Pool(X.toarray(),thread_count=self.threads), type="ShapValues", thread_count=self.threads))
        raw = np.asarray(self.model.predict(X, prediction_type="RawFormulaVal", thread_count=self.threads))
        if shap.shape != (len(frame),3,X.shape[1]+1) or raw.shape != (len(frame),3):
            raise ValueError("Unexpected native multiclass SHAP dimensions")
        error = float(np.max(abs(shap.sum(axis=2)-raw)))
        raw_probability = softmax(raw,axis=1)
        calibrated = apply_temperature(raw_probability,self.temperature)
        prob_error = float(np.max(abs(calibrated[:,1:].sum(axis=1)-self.predict(frame))))
        if not np.isfinite(shap).all() or error > 1e-6 or prob_error > 1e-7:
            raise ValueError("Native SHAP or probability reconstruction failed")
        # Two raw-logit contrasts. They are NOT calibrated probability points
        # or standalone 60-day risk output.
        contrasts = shap[:,1:,:] - shap[:,0:1,:]
        grouped = {c: contrasts[:,:,:-1][:,:,np.array(self.mapping)==c].sum(axis=2) for c in FEATURES}
        expected = contrasts[:,:,-1]
        group_err = float(np.max(abs(expected+sum(grouped.values())-(raw[:,1:]-raw[:,0:1]))))
        if group_err > 1e-6:
            raise ValueError("Regrouped TreeSHAP contrasts failed additivity")
        return grouped, expected, {"native_max_logit_error":error,"grouped_max_logit_error":group_err,
                                    "max_calibrated_probability_error":prob_error}

    def global_summary(self, sample):
        contributions, _, checks = self.native(sample)
        # Average absolute raw bin-vs-first-bin logit contrasts, not causal
        # effects, probability points or a global risk ranking.
        rows = [{"feature":c,"mean_absolute_logit_contrast":float(np.abs(v).mean())}
                for c,v in contributions.items()]
        return {"method":"Native CatBoost TreeSHAP, grouped encoded columns, mean absolute raw bin-vs-first-bin contrasts",
                "rows":len(sample),"partition":"train only","features":sorted(rows,key=lambda x:-x["mean_absolute_logit_contrast"]),
                "verification":checks,"units":"raw logit contrast, not calibrated probability"}

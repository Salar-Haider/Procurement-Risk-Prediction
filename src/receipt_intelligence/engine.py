"""Pure assessment and hypothetical comparison; no automatic procurement decisions."""
from copy import deepcopy

from .policy import (FEATURES, CATS, CONDITION, LIMITATIONS, UNAVAILABLE, POLICY_VERSION,
                     Support, validate_profile, profile_from_row, duration_estimate, recommendations)
from .explain import Explainer
import pandas as pd

SEED=42
BACKGROUND_ROWS=64
GLOBAL_ROWS=192


class Intelligence:
    def __init__(self, train, bundle, provenance, threads=2):
        self.constants=bundle["constants"]
        self.provenance=deepcopy(provenance)
        self.train=train[list(FEATURES)].copy()
        self.support=Support(self.train)
        prior=self.train.sample(n=min(BACKGROUND_ROWS,len(train)),random_state=SEED)
        self.explainer=Explainer(bundle["selected"]["distribution"],bundle["temperature"],prior,threads)

    def assess(self, profile):
        p=validate_profile(profile)
        support=self.support.check(p)
        local=None
        duration=None
        native=None
        probability=None
        if support["eligible"]:
            frame=pd.DataFrame([p])
            local=self.explainer.local_probability(p)
            probability=local["score"]
            duration=duration_estimate(p,self.constants)
            contrib, expected, verification=self.explainer.native(frame)
            native={"method":"Native raw-logit TreeSHAP contrasts (internal diagnostic, not risk percentages)",
                    "contrast_order":["30<T<=60 vs T<=30","60<T<=90 vs T<=30"],
                    "expected_contrasts":expected[0].tolist(),
                    "feature_contrasts":{c:v[0].tolist() for c,v in contrib.items()},
                    "verification":verification}
        return {"status":"experimental_conditional_estimate" if support["eligible"] else "insufficient_evidence",
                "conditional_definition":CONDITION,"model_version":deepcopy(self.provenance),"rule_version":POLICY_VERSION,
                "input":p,"support":support,"conditional_after30_probability":probability,
                "conditional_receipt_duration":duration,"probability_explanation":local,"raw_logit_diagnostic":native,
                "supplier_history":{"prior_orders":p["prior_orders"],"confirmed_prior_receipts":p["prior_receipts_90"],
                    "mean_days_among_confirmed":p["prior_mean_days_90"],"after30_rate_among_confirmed":p["prior_late30_rate_90"],
                    "after60_rate_among_confirmed":p["prior_late60_rate_90"],
                    "note":"Prior confirmed receipt history is descriptive. Count ratio is not a delivery success rate."},
                "recommendations":recommendations(p,support,probability,local["reference_probability"] if local else None,local),
                "unavailable":deepcopy(UNAVAILABLE),"limitations":list(LIMITATIONS)}

    def compare(self, baseline, alternate):
        # Never mutate or replace the original assessment; complete profiles
        # pass identical validation and support gates.
        a=self.assess(baseline)
        b=self.assess(alternate)
        changes={c:{"baseline":a["input"][c],"scenario":b["input"][c]}
                 for c in FEATURES if a["input"][c]!=b["input"][c]}
        available=a["support"]["eligible"] and b["support"]["eligible"]
        return {"baseline":a,"scenario":b,"changed_values":changes,
                "conditional_after30_delta_percentage_points":100*(b["conditional_after30_probability"]-a["conditional_after30_probability"]) if available else None,
                "conditional_duration_delta_days":b["conditional_receipt_duration"]["days"]-a["conditional_receipt_duration"]["days"] if available else None,
                "comparison_status":"experimental" if available else "insufficient_evidence",
                "interpretation":"Alternative complete profile, not an intervention. Differences are associations, not causal effect or savings. Never edit factual supplier history to manufacture lower risk."}

    def demo_profiles(self):
        # Choose feature-only historical profiles from TRAIN, no outcomes or
        # identifiers, deterministic and identical context where possible.
        candidates=self.train.loc[self.train.prior_receipts_90>=20].dropna(subset=list(CATS))
        first=None
        for _,row in candidates.iterrows():
            p=profile_from_row(row)
            if self.support.check(p)["eligible"]:
                first=p
                break
        if first is None:
            raise ValueError("No eligible training demonstration profile")
        same=candidates
        for c in CATS:
            same=same.loc[same[c]==first[c]]
        for _,row in same.iterrows():
            p=profile_from_row(row)
            if p!=first and self.support.check(p)["eligible"]:
                return first,p
        raise ValueError("No second eligible demonstration profile with identical context")

    def global_summary(self):
        sample=self.train.sample(n=min(GLOBAL_ROWS,len(self.train)),random_state=SEED+1)
        return self.explainer.global_summary(sample)

"""Strict profiles, conservative support policy and deterministic review actions."""
from __future__ import annotations

import math
from collections import Counter
from numbers import Real

from src.receipt_models.data import FEATURES, HISTORY, CATS

GROUPS = {
    "supplier_history": tuple(HISTORY),
    "spend_context": ("spend_area", "sub_spend_area"),
    "order_workflow": tuple(c for c in CATS if c not in ("spend_area", "sub_spend_area")),
}
POLICY_VERSION = "receipt-review-v1"
MIN_HISTORY = 20
MIN_CONTEXT = 20
CONDITION = ("Conditional on a uniquely observed first recorded ERP goods receipt within 90 days, "
             "no prior/tied competing deletion/reversal; not physical delivery or contractual delay.")
UNAVAILABLE = {
    "unconditional_delay_or_no_receipt": "No identified unconditional outcome.",
    "after60": "Weak comparative calibration and sparse held-out supplier positives.",
    "after90": "Outside the selected cohort definition.",
    "contractual_delay_or_breach": "Original contractual due dates and explicit breach not verified.",
    "physical_or_complete_delivery": "ERP first posting does not establish physical or full delivery.",
    "quality": "No verified inspection or defect outcome.",
    "cost_overrun": "No verified comparable original/actual cost outcome.",
    "supplier_reliability_or_overall_risk": "No general reliability or composite risk model validated.",
    "history_trend": "Aggregate history provides no trend or change-over-time evidence.",
}
LIMITATIONS = [
    "Research only; no production or operational approval, thresholds or causal claims.",
    "Future membership in the observed-within-90-days cohort is unknown at order creation.",
    "Retrospective single corporate group, 2018; creation-time field availability and external transportability unverified.",
    "30-day held-out comparative gains are limited; supplier holdout recall is weak at 0.5.",
    "Support policy is a provisional data-sufficiency heuristic, not a calibrated confidence score or uncertainty interval.",
    "Use source-verified strictly prior purchase-order item and observed receipt history, excluding same-day events and the current document.",
]


def validate_profile(profile):
    """Exactly twelve fields; reject coercions, fake rates and current-order outcomes."""
    if not isinstance(profile, dict) or set(profile) != set(FEATURES):
        raise ValueError("Input must contain exactly the 12 registered receipt features")
    p = {}
    for c in CATS:
        v = profile[c]
        if v is not None and (not isinstance(v, str) or not v.strip() or len(v) > 256):
            raise ValueError(f"{c}: use a nonempty string of at most 256 characters or null")
        p[c] = v
    for c in ("prior_orders", "prior_receipts_90"):
        v = profile[c]
        if isinstance(v, bool) or not isinstance(v, Real) or not math.isfinite(v) or int(v) != v or not 0 <= v <= 10**9:
            raise ValueError(f"{c}: expected nonnegative integer count")
        p[c] = int(v)
    n = p["prior_receipts_90"]
    if n > p["prior_orders"]:
        raise ValueError("Confirmed prior receipts cannot exceed prior orders")
    for c in ("prior_mean_days_90", "prior_late30_rate_90", "prior_late60_rate_90"):
        v = profile[c]
        if not n:
            if v is not None:
                raise ValueError(f"{c}: expected null when no confirmed history exists")
        elif (isinstance(v, bool) or not isinstance(v, Real) or not math.isfinite(v) or
              not ((0 < v <= 90) if c == "prior_mean_days_90" else (0 <= v <= 1))):
            raise ValueError(f"{c}: invalid conditional history value")
        elif c != "prior_mean_days_90" and abs(v*n-round(v*n)) > 1e-4:
            raise ValueError(f"{c}: rate inconsistent with confirmed receipt count")
        p[c] = None if v is None else float(v)
    if n and p["prior_late60_rate_90"] > p["prior_late30_rate_90"]:
        raise ValueError("Prior after-60 rate cannot exceed after-30 rate")
    # Bound feasible mean by the three observed duration bins, allowing only
    # floating-point rounding tolerance at the endpoints.
    if n:
        a, b = p["prior_late30_rate_90"], p["prior_late60_rate_90"]
        lower, upper = 30*(a+b), 30*(1+a+b)
        if p["prior_mean_days_90"] < lower-1e-6 or p["prior_mean_days_90"] > upper+1e-6:
            raise ValueError("Prior mean inconsistent with the ordered receipt bins")
    return {c:p[c] for c in FEATURES}


def profile_from_row(row):
    import pandas as pd
    return validate_profile({c: None if pd.isna(row[c]) else
                             str(row[c]) if c in CATS else float(row[c]) for c in FEATURES})


class Support:
    def __init__(self, train):
        self.ranges = {c:(float(train[c].min()), float(train[c].max())) for c in HISTORY}
        self.contexts = Counter(tuple(r) for r in train[list(CATS)].dropna().itertuples(index=False, name=None))
        self.categories = {c:set(train[c].dropna()) for c in CATS}

    def check(self, p):
        issues = []
        if p["prior_receipts_90"] < MIN_HISTORY:
            issues.append("Fewer than 20 confirmed prior receipts in the eligible cohort.")
        for c in HISTORY:
            v = p[c]
            if v is not None and not self.ranges[c][0] <= v <= self.ranges[c][1]:
                issues.append(f"{c}: outside the observed training range.")
        for c in CATS:
            if p[c] is None or p[c] not in self.categories[c]:
                issues.append(f"{c}: missing or unseen context.")
        count = self.contexts.get(tuple(p[c] for c in CATS),0)
        if count < MIN_CONTEXT:
            issues.append("Exact context combination has fewer than 20 training rows.")
        return {"eligible":not issues, "issues":issues, "training_context_rows":count,
                "minimum_confirmed_history":MIN_HISTORY, "minimum_context_rows":MIN_CONTEXT,
                "interpretation":"Provisional support check, not model confidence."}


def duration_estimate(p, constants):
    n = p["prior_receipts_90"]
    center = constants["train_median"]
    weight = n / (n + constants["history_shrinkage"])
    adjustment = weight * ((p["prior_mean_days_90"] if n else center) - center)
    return {"days":float(center+adjustment), "training_median_days":float(center),
            "history_weight":float(weight), "history_adjustment_days":float(adjustment),
            "method":"Supplier-history shrinkage baseline; not a promised date or prediction interval."}


def recommendations(p, support, probability, reference, explanation):
    """Review guidance, not decision thresholds, causal interventions or auto actions."""
    actions = []
    def add(rule, priority, action, rationale):
        actions.append({"rule_id":rule,"priority":priority,"action":action,"rationale":rationale})
    if not support["eligible"]:
        add("R01","first","Obtain verified prior purchase-order history and supported context.",
            " / ".join(support["issues"]))
    elif probability > reference:
        add("R02","first","Review the proposed lead-time allowance and ask the supplier to substantiate it.",
            "Conditional 30-day model output exceeds the fixed training-reference mean; this is not an approved risk threshold.")
    else:
        add("R03","standard","Review lead-time evidence before approving the order.",
            "Conditional model output does not exceed the reference mean; that does not establish low procurement risk.")
    if explanation:
        # Positive associations only, grounded in the actual probability decomposition.
        for group, value in explanation["contributions"].items():
            if value > 1e-9:
                action = {
                    "supplier_history":"Review prior ERP receipt timestamps and supplier records.",
                    "spend_context":"Check comparable purchases within this spend category.",
                    "order_workflow":"Verify workflow and receipt-processing arrangements.",
                }[group]
                add("R04-"+group,"standard",action,
                    f"{group} contributed {100*value:+.2f} percentage points versus the training reference; association only.")
    add("R05","standard","Obtain original promised dates, full-delivery and quality evidence, and cost/breach records.",
        "These procurement risk dimensions are not established by the trained conditional model.")
    return actions

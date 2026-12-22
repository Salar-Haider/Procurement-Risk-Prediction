"""Prediction and simple decision-support logic."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import joblib
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
MODEL_FILE = ROOT / "artifacts" / "synthetic" / "risk_model.joblib"


class RiskEngine:
    def __init__(self, model_path: Path | None = None) -> None:
        if model_path is None:
            configured = os.getenv("PROCUREMENT_DEMO_MODEL_PATH")
            model_path = Path(configured) if configured else MODEL_FILE
        if not model_path.exists():
            raise FileNotFoundError(
                f"Trained model not found at {model_path}. Run: python -m src.train_model"
            )
        saved = joblib.load(model_path)
        self.pipeline = saved["pipeline"]
        self.features = saved["features"]
        self.dataset_type = saved.get("dataset_type", "unknown")

    @staticmethod
    def _risk_level(score: float) -> str:
        if score < 30:
            return "Low"
        if score < 65:
            return "Medium"
        return "High"

    @staticmethod
    def _risk_factors(order: dict[str, Any]) -> list[dict[str, str]]:
        factors: list[dict[str, str]] = []

        if order["supplier_on_time_rate"] < 0.80:
            factors.append(
                {"factor": "Supplier delivery performance", "detail": "Historical on-time delivery is below 80%."}
            )
        if order["quality_acceptance_rate"] < 0.95:
            factors.append(
                {"factor": "Supplier quality performance", "detail": "The historical quality acceptance rate is below 95%."}
            )
        if order["average_delay_days"] >= 5:
            factors.append(
                {"factor": "Historical delivery delays", "detail": "The supplier has a relatively high average delivery delay."}
            )
        if order["previous_late_orders"] >= 4:
            factors.append(
                {"factor": "Previous late orders", "detail": "The supplier has at least four late orders in its recorded history."}
            )
        if order["required_lead_time_days"] < order["supplier_average_lead_time_days"]:
            factors.append(
                {"factor": "Insufficient lead time", "detail": "The required delivery window is shorter than the supplier's average lead time."}
            )
        if not order["penalty_clause"]:
            factors.append(
                {"factor": "No contract penalty clause", "detail": "The contract does not specify a delivery or performance penalty clause."}
            )
        if order["single_source"]:
            factors.append(
                {"factor": "Single-source dependency", "detail": "The purchase order depends on one supplier."}
            )

        return factors

    @staticmethod
    def _recommendations(factors: list[dict[str, str]]) -> list[str]:
        recommendations = []
        factor_names = {item["factor"] for item in factors}
        if "Supplier delivery performance" in factor_names or "Historical delivery delays" in factor_names:
            recommendations.append("Review recent delivery performance and request a confirmed delivery schedule.")
        if "Insufficient lead time" in factor_names:
            recommendations.append("Consider extending the delivery window or splitting the order into smaller deliveries.")
        if "Supplier quality performance" in factor_names:
            recommendations.append("Consider an additional quality inspection or pre-dispatch sample approval.")
        if "No contract penalty clause" in factor_names:
            recommendations.append("Review whether the contract should include appropriate delivery and performance terms.")
        if "Single-source dependency" in factor_names:
            recommendations.append("Check whether an approved alternative supplier is available.")
        if not recommendations:
            recommendations.append("Continue normal monitoring and confirm the supplier's delivery commitments.")
        return recommendations[:4]

    def predict(self, order: dict[str, Any]) -> dict[str, Any]:
        row = pd.DataFrame([{key: order[key] for key in self.features}])
        probability = float(self.pipeline.predict_proba(row)[0, 1])
        score = round(probability * 100, 1)
        factors = self._risk_factors(order)
        return {
            "dataset_type": self.dataset_type,
            "risk_score": score,
            "risk_level": self._risk_level(score),
            "risk_probability": round(probability, 4),
            "risk_factors": factors,
            "recommendations": self._recommendations(factors),
            "notice": (
                "Synthetic demo model: not validated on real procurement data. "
                "Risk score is a model estimate, not a guarantee."
                if self.dataset_type == "synthetic_demo_data"
                else "Risk score is a model estimate, not a guarantee."
            ),
        }

    def what_if(self, order: dict[str, Any], scenario: dict[str, Any]) -> dict[str, Any]:
        baseline = self.predict(order)
        changed = dict(order)
        changed["required_lead_time_days"] = min(
            365, changed["required_lead_time_days"] + scenario["additional_lead_time_days"]
        )
        if scenario["add_penalty_clause"] is not None:
            changed["penalty_clause"] = scenario["add_penalty_clause"]
        adjusted = self.predict(changed)
        difference = round(adjusted["risk_score"] - baseline["risk_score"], 1)
        return {
            "baseline": baseline,
            "scenario": scenario,
            "adjusted": adjusted,
            "score_change": difference,
            "interpretation": (
                "The scenario lowers the estimated risk."
                if difference < 0
                else "The scenario increases the estimated risk."
                if difference > 0
                else "The scenario does not change the estimated risk."
            ),
        }

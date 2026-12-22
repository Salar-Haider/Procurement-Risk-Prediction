"""Safety and regression checks for the synthetic demo API."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.main import app
from src.risk_engine import RiskEngine

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def order():
    return json.loads((ROOT / "examples" / "sample_request.json").read_text())


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.mark.parametrize("path", ["/predict", "/predict/what-if"])
def test_late_orders_cannot_exceed_history(client, order, path):
    order["previous_late_orders"] = order["orders_last_12_months"] + 1
    body = order if path == "/predict" else {"purchase_order": order, "scenario": {}}
    response = client.post(path, json=body)
    assert response.status_code == 422
    assert "previous_late_orders" in response.text


def test_equal_late_and_total_orders_is_valid(client, order):
    order["previous_late_orders"] = order["orders_last_12_months"]
    assert client.post("/predict", json=order).status_code == 200


@pytest.mark.parametrize("score,level", [(0,"Low"),(29.9,"Low"),(30,"Medium"),
                                        (64.9,"Medium"),(65,"High"),(100,"High")])
def test_risk_thresholds(score, level):
    assert RiskEngine._risk_level(score) == level


@pytest.mark.parametrize("change", [
    {"supplier_on_time_rate": 1.01},
    {"quantity": 0},
    {"order_value_usd": -1},
    {"supplier_category": "unknown"},
    {"unrecognized_field": "anything"},
])
def test_invalid_values(client, order, change):
    order.update(change)
    assert client.post("/predict", json=order).status_code == 422


def test_missing_required_field(client, order):
    del order["supplier_category"]
    assert client.post("/predict", json=order).status_code == 422


def test_missing_configured_model_keeps_health_and_returns_503(monkeypatch, tmp_path, order):
    missing = tmp_path / "missing.joblib"
    monkeypatch.setenv("PROCUREMENT_DEMO_MODEL_PATH", str(missing))
    with TestClient(app) as test_client:
        assert test_client.get("/health").status_code == 200
        assert test_client.get("/model-info").status_code == 503
        assert test_client.post("/predict", json=order).status_code == 503
        assert test_client.post("/predict/what-if", json={"purchase_order": order, "scenario": {}}).status_code == 503


def test_model_info_identifies_synthetic_demo(client):
    result = client.get("/model-info")
    assert result.status_code == 200
    assert result.json()["dataset_type"] == "synthetic_demo_data"


def test_predictions_carry_synthetic_notice(client, order):
    prediction = client.post("/predict", json=order).json()
    assert prediction["dataset_type"] == "synthetic_demo_data"
    assert "synthetic" in prediction["notice"].lower()
    result = client.post("/predict/what-if", json={"purchase_order": order, "scenario": {}}).json()
    assert result["baseline"]["dataset_type"] == "synthetic_demo_data"
    assert result["adjusted"]["dataset_type"] == "synthetic_demo_data"


def test_empty_scenario_preserves_score(client, order):
    response = client.post("/predict/what-if", json={"purchase_order": order, "scenario": {}})
    assert response.status_code == 200
    result = response.json()
    assert result["baseline"] == result["adjusted"]
    assert result["score_change"] == 0


def test_scenario_rejects_negative_lead_time(client, order):
    assert client.post("/predict/what-if", json={"purchase_order": order, "scenario": {"additional_lead_time_days": -1}}).status_code == 422


def test_scenario_preserves_original_input(order):
    initial = order.copy()
    engine = RiskEngine()
    result = engine.what_if(order, {"additional_lead_time_days": 20, "add_penalty_clause": True})
    assert order == initial
    assert result["score_change"] == round(result["adjusted"]["risk_score"] - result["baseline"]["risk_score"], 1)


def test_scenario_caps_lead_time_at_365(client, order):
    order["required_lead_time_days"] = 350
    target = {**order, "required_lead_time_days": 365}
    result = client.post("/predict/what-if", json={"purchase_order": order, "scenario": {"additional_lead_time_days": 180}})
    assert result.status_code == 200
    assert result.json()["adjusted"] == client.post("/predict", json=target).json()


def test_reference_sample_scores(client, order):
    """Detect accidental changes to the pinned synthetic model and feature pipeline."""
    prediction = client.post("/predict", json=order)
    assert prediction.status_code == 200
    assert prediction.json()["risk_score"] == pytest.approx(58.2, abs=0.1)
    scenario = client.post("/predict/what-if", json={
        "purchase_order": order,
        "scenario": {"additional_lead_time_days": 20, "add_penalty_clause": True},
    })
    assert scenario.status_code == 200
    assert scenario.json()["adjusted"]["risk_score"] == pytest.approx(47.5, abs=0.1)

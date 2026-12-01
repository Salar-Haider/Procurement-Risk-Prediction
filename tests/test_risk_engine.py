from src.risk_engine import RiskEngine


def sample_order() -> dict:
    return {
        "supplier_category": "electronics",
        "supplier_on_time_rate": 0.72,
        "quality_acceptance_rate": 0.91,
        "previous_late_orders": 7,
        "average_delay_days": 6.5,
        "orders_last_12_months": 30,
        "required_lead_time_days": 18,
        "supplier_average_lead_time_days": 35,
        "order_value_usd": 42000,
        "quantity": 250,
        "contract_type": "fixed_price",
        "payment_terms": "net_30",
        "penalty_clause": False,
        "single_source": True,
    }


def test_prediction_has_expected_fields():
    result = RiskEngine().predict(sample_order())
    assert 0 <= result["risk_score"] <= 100
    assert result["risk_level"] in {"Low", "Medium", "High"}
    assert isinstance(result["risk_factors"], list)
    assert isinstance(result["recommendations"], list)


def test_what_if_returns_both_scores():
    result = RiskEngine().what_if(
        sample_order(),
        {"additional_lead_time_days": 20, "add_penalty_clause": True},
    )
    assert "baseline" in result
    assert "adjusted" in result
    assert "score_change" in result

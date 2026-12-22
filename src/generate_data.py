"""Create a reproducible synthetic purchase-order dataset for the demo.

The generated records are simulated and are not real supplier or company data.
"""
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_FILE = ROOT / "data" / "synthetic" / "procurement_orders.csv"

RANDOM_SEED = 42
N_SUPPLIERS = 100
N_ORDERS = 5000


def sigmoid(value: float) -> float:
    return float(1.0 / (1.0 + np.exp(-value)))


def build_dataset() -> pd.DataFrame:
    rng = np.random.default_rng(RANDOM_SEED)

    categories = ["electronics", "raw_materials", "packaging", "logistics", "office_supplies"]
    contract_types = ["fixed_price", "framework", "time_and_materials"]
    payment_terms = ["advance", "net_30", "net_60"]

    # Supplier-level characteristics are reused across multiple orders.
    suppliers = []
    for supplier_number in range(1, N_SUPPLIERS + 1):
        suppliers.append(
            {
                "supplier_id": f"SUP-{supplier_number:03d}",
                "supplier_category": rng.choice(categories),
                "supplier_on_time_rate": round(float(rng.beta(8, 2)), 3),
                "quality_acceptance_rate": round(float(rng.beta(18, 2)), 3),
                "average_delay_days": round(float(rng.gamma(1.8, 2.0)), 1),
                "orders_last_12_months": int(rng.integers(5, 61)),
                "supplier_average_lead_time_days": int(rng.integers(7, 61)),
            }
        )

    records = []
    for order_number in range(1, N_ORDERS + 1):
        supplier = suppliers[int(rng.integers(0, len(suppliers)))]
        total_history = max(1, supplier["orders_last_12_months"])
        estimated_late_rate = 1.0 - supplier["supplier_on_time_rate"]
        previous_late_orders = int(rng.binomial(total_history, estimated_late_rate))

        required_lead_time = int(rng.integers(3, 91))
        order_value = round(float(rng.lognormal(mean=9.5, sigma=1.0)), 2)
        quantity = int(rng.integers(1, 1201))
        contract_type = str(rng.choice(contract_types, p=[0.55, 0.30, 0.15]))
        payment_terms_value = str(rng.choice(payment_terms, p=[0.15, 0.60, 0.25]))
        penalty_clause = bool(rng.random() < 0.58)
        single_source = bool(rng.random() < 0.22)

        lead_time_gap = supplier["supplier_average_lead_time_days"] - required_lead_time
        urgent_order = lead_time_gap > 0

        # Simulate three possible adverse outcomes. Inputs are available before
        # the order is placed; outcome columns are used only to create the label.
        delivery_logit = (
            -3.0
            + 3.4 * (1.0 - supplier["supplier_on_time_rate"])
            + 0.105 * supplier["average_delay_days"]
            + 1.15 * float(urgent_order)
            + 0.35 * float(single_source)
        )
        quality_logit = (
            -3.9
            + 5.0 * (1.0 - supplier["quality_acceptance_rate"])
            + 0.25 * float(order_value > 50000)
        )
        contract_logit = (
            -4.1
            + 0.85 * float(not penalty_clause)
            + 0.45 * float(single_source)
            + 0.20 * float(contract_type == "time_and_materials")
            + 0.15 * float(payment_terms_value == "advance")
        )

        late_delivery = int(rng.random() < sigmoid(delivery_logit))
        quality_failure = int(rng.random() < sigmoid(quality_logit))
        contract_issue = int(rng.random() < sigmoid(contract_logit))
        high_risk = int(bool(late_delivery or quality_failure or contract_issue))

        records.append(
            {
                "purchase_order_id": f"PO-{order_number:05d}",
                **supplier,
                "previous_late_orders": previous_late_orders,
                "required_lead_time_days": required_lead_time,
                "order_value_usd": order_value,
                "quantity": quantity,
                "contract_type": contract_type,
                "payment_terms": payment_terms_value,
                "penalty_clause": penalty_clause,
                "single_source": single_source,
                "late_delivery": late_delivery,
                "quality_failure": quality_failure,
                "contract_issue": contract_issue,
                "high_risk": high_risk,
            }
        )

    return pd.DataFrame(records)


def main() -> None:
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    data = build_dataset()
    data.to_csv(OUTPUT_FILE, index=False)
    print(f"Saved {len(data):,} synthetic purchase orders to: {OUTPUT_FILE}")
    print(f"High-risk share: {data['high_risk'].mean():.1%}")


if __name__ == "__main__":
    main()

"""Train and evaluate the purchase-order risk classification model.

Set GENERATE_GRAPHS to True or False to control automatic graph generation.
Training history is saved in either case, so graphs can also be generated later
with: python -m src.plot_training_graphs
"""
from __future__ import annotations

import json
from pathlib import Path

import joblib
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    f1_score,
    log_loss,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder
from sklearn.utils.class_weight import compute_class_weight

ROOT = Path(__file__).resolve().parents[1]
DATA_FILE = ROOT / "data" / "synthetic" / "procurement_orders.csv"
MODEL_FILE = ROOT / "artifacts" / "synthetic" / "risk_model.joblib"
METRICS_FILE = ROOT / "artifacts" / "synthetic" / "model_metrics.json"
TRAINING_HISTORY_FILE = ROOT / "artifacts" / "synthetic" / "training_history.csv"
TRAINING_DATA_FILE = ROOT / "artifacts" / "synthetic" / "training_data.joblib"

# Change this to False when you do not want PNG graphs generated automatically.
# The model will still train and training_history.csv will still be saved.
GENERATE_GRAPHS = True

RANDOM_STATE = 42
N_ESTIMATORS = 250
TREE_CHECKPOINTS = [10, 25, 50, 100, 150, 200, N_ESTIMATORS]

TARGET = "high_risk"
NUMERIC_FEATURES = [
    "supplier_on_time_rate",
    "quality_acceptance_rate",
    "previous_late_orders",
    "average_delay_days",
    "orders_last_12_months",
    "required_lead_time_days",
    "supplier_average_lead_time_days",
    "order_value_usd",
    "quantity",
    "penalty_clause",
    "single_source",
]
CATEGORICAL_FEATURES = ["supplier_category", "contract_type", "payment_terms"]
FEATURES = NUMERIC_FEATURES + CATEGORICAL_FEATURES


def split_data(data: pd.DataFrame):
    """Create reproducible train, validation and test sets (65/15/20)."""
    X = data[FEATURES].copy()
    y = data[TARGET].astype(int)

    X_train_validation, X_test, y_train_validation, y_test = train_test_split(
        X,
        y,
        test_size=0.20,
        random_state=RANDOM_STATE,
        stratify=y,
    )
    # 18.75% of the remaining 80% gives a 15% validation split overall.
    X_train, X_validation, y_train, y_validation = train_test_split(
        X_train_validation,
        y_train_validation,
        test_size=0.1875,
        random_state=RANDOM_STATE,
        stratify=y_train_validation,
    )
    return X_train, X_validation, X_test, y_train, y_validation, y_test


def build_preprocessor() -> ColumnTransformer:
    return ColumnTransformer(
        transformers=[
            ("numeric", "passthrough", NUMERIC_FEATURES),
            (
                "categorical",
                OneHotEncoder(handle_unknown="ignore"),
                CATEGORICAL_FEATURES,
            ),
        ]
    )


def train_forest_with_history(
    X_train_transformed,
    y_train: pd.Series,
    X_validation_transformed,
    y_validation: pd.Series,
):
    """Fit one Random Forest progressively and record real learning metrics.

    Random Forests do not use epochs. With warm_start=True, trees are added in
    batches and metrics are measured after each checkpoint. The history is
    calculated from the actual training and validation rows.
    """
    classes = y_train.unique()
    weights = compute_class_weight(class_weight="balanced", classes=classes, y=y_train)
    fixed_class_weights = {int(label): float(weight) for label, weight in zip(classes, weights)}

    forest = RandomForestClassifier(
        n_estimators=TREE_CHECKPOINTS[0],
        max_depth=12,
        min_samples_leaf=3,
        class_weight=fixed_class_weights,
        random_state=RANDOM_STATE,
        n_jobs=-1,
        warm_start=True,
    )

    history_rows = []
    for tree_count in TREE_CHECKPOINTS:
        forest.set_params(n_estimators=tree_count)
        forest.fit(X_train_transformed, y_train)

        train_probabilities = forest.predict_proba(X_train_transformed)[:, 1]
        validation_probabilities = forest.predict_proba(X_validation_transformed)[:, 1]
        train_predictions = (train_probabilities >= 0.5).astype(int)
        validation_predictions = (validation_probabilities >= 0.5).astype(int)

        history_rows.append(
            {
                "number_of_trees": tree_count,
                "training_accuracy": accuracy_score(y_train, train_predictions),
                "validation_accuracy": accuracy_score(y_validation, validation_predictions),
                "training_roc_auc": roc_auc_score(y_train, train_probabilities),
                "validation_roc_auc": roc_auc_score(y_validation, validation_probabilities),
                "training_log_loss": log_loss(y_train, train_probabilities, labels=[0, 1]),
                "validation_log_loss": log_loss(
                    y_validation, validation_probabilities, labels=[0, 1]
                ),
            }
        )

    return forest, pd.DataFrame(history_rows)


def train() -> dict:
    if not DATA_FILE.exists():
        raise FileNotFoundError(
            f"Dataset not found at {DATA_FILE}. Run: python -m src.generate_data"
        )

    data = pd.read_csv(DATA_FILE)
    missing = sorted(set(FEATURES + [TARGET]) - set(data.columns))
    if missing:
        raise ValueError(f"Dataset is missing required columns: {missing}")

    if data[TARGET].nunique() != 2:
        raise ValueError(f"Target '{TARGET}' must contain both classes 0 and 1.")

    (
        X_train,
        X_validation,
        X_test,
        y_train,
        y_validation,
        y_test,
    ) = split_data(data)

    preprocessor = build_preprocessor()
    X_train_transformed = preprocessor.fit_transform(X_train)
    X_validation_transformed = preprocessor.transform(X_validation)
    X_test_transformed = preprocessor.transform(X_test)

    forest, training_history = train_forest_with_history(
        X_train_transformed,
        y_train,
        X_validation_transformed,
        y_validation,
    )

    # Package the fitted preprocessor and model into the same Pipeline interface
    # that the FastAPI prediction service already uses.
    pipeline = Pipeline(
        steps=[("preprocessor", preprocessor), ("model", forest)]
    )

    test_predictions = pipeline.predict(X_test)
    test_probabilities = pipeline.predict_proba(X_test)[:, 1]

    TRAINING_HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    training_history.to_csv(TRAINING_HISTORY_FILE, index=False)

    # Store the exact rows used to train the model. The plotting script reads this
    # snapshot, so its feature-distribution graphs always match this model run.
    joblib.dump(
        {"X_train": X_train, "y_train": y_train},
        TRAINING_DATA_FILE,
    )

    metrics = {
        "dataset_type": "synthetic_demo_data",
        "rows": int(len(data)),
        "training_rows": int(len(X_train)),
        "validation_rows": int(len(X_validation)),
        "test_rows": int(len(X_test)),
        "high_risk_share": round(float(y_train.mean()), 4),
        "accuracy": round(float(accuracy_score(y_test, test_predictions)), 4),
        "precision": round(
            float(precision_score(y_test, test_predictions, zero_division=0)), 4
        ),
        "recall": round(float(recall_score(y_test, test_predictions, zero_division=0)), 4),
        "f1_score": round(float(f1_score(y_test, test_predictions, zero_division=0)), 4),
        "roc_auc": round(float(roc_auc_score(y_test, test_probabilities)), 4),
        "confusion_matrix": confusion_matrix(y_test, test_predictions).tolist(),
        "classification_report": classification_report(
            y_test, test_predictions, output_dict=True, zero_division=0
        ),
        "features": FEATURES,
        "target": TARGET,
        "random_state": RANDOM_STATE,
        "training_history_file": str(TRAINING_HISTORY_FILE.relative_to(ROOT)),
        "graphs_generated": bool(GENERATE_GRAPHS),
    }

    MODEL_FILE.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(
        {
            "pipeline": pipeline,
            "features": FEATURES,
            "numeric_features": NUMERIC_FEATURES,
            "categorical_features": CATEGORICAL_FEATURES,
            "dataset_type": "synthetic_demo_data",
        },
        MODEL_FILE,
    )
    METRICS_FILE.write_text(json.dumps(metrics, indent=2), encoding="utf-8")

    print("Model training completed.")
    printable_metrics = {key: value for key, value in metrics.items() if key != "classification_report"}
    print(json.dumps(printable_metrics, indent=2))
    print(f"Model saved to: {MODEL_FILE}")
    print(f"Actual training history saved to: {TRAINING_HISTORY_FILE}")

    if GENERATE_GRAPHS:
        from src.plot_training_graphs import generate_training_graphs

        plot_files = generate_training_graphs()
        metrics["plots"] = plot_files
        metrics["graphs_generated"] = True
        METRICS_FILE.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
        print("Training graphs saved:")
        for plot_file in plot_files:
            print(f"  - {plot_file}")
    else:
        print("Graph generation is OFF (GENERATE_GRAPHS = False).")
        print("To generate graphs later, run: python -m src.plot_training_graphs")

    return metrics


if __name__ == "__main__":
    train()

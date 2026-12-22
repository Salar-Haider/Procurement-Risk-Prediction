"""Generate graphs from the actual saved Random Forest training run.

Run after training with: python -m src.plot_training_graphs
The script does not retrain the model. It reads training_history.csv,
training_data.joblib and risk_model.joblib produced by src.train_model.
"""
from __future__ import annotations

from pathlib import Path

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS_DIR = ROOT / "artifacts" / "synthetic"
HISTORY_FILE = ARTIFACTS_DIR / "training_history.csv"
TRAINING_DATA_FILE = ARTIFACTS_DIR / "training_data.joblib"
MODEL_FILE = ARTIFACTS_DIR / "risk_model.joblib"
PLOTS_DIR = ARTIFACTS_DIR / "plots"


def _save(fig, filename: str, saved_files: list[str]) -> None:
    PLOTS_DIR.mkdir(parents=True, exist_ok=True)
    output_path = PLOTS_DIR / filename
    fig.tight_layout()
    fig.savefig(output_path, dpi=160, bbox_inches="tight")
    plt.close(fig)
    saved_files.append(str(output_path.relative_to(ROOT)))


def _plot_training_curves(history: pd.DataFrame, saved_files: list[str]) -> None:
    tree_counts = history["number_of_trees"]

    # 1. Accuracy through the actual incremental fitting process.
    fig, ax = plt.subplots(figsize=(8.5, 5.2))
    ax.plot(tree_counts, history["training_accuracy"], marker="o", label="Training accuracy")
    ax.plot(tree_counts, history["validation_accuracy"], marker="o", label="Validation accuracy")
    ax.set_title("Random Forest Training Accuracy")
    ax.set_xlabel("Number of decision trees")
    ax.set_ylabel("Accuracy")
    ax.set_ylim(0, 1.05)
    ax.grid(True, alpha=0.3)
    ax.legend()
    _save(fig, "training_accuracy.png", saved_files)

    # 2. ROC-AUC through the actual incremental fitting process.
    fig, ax = plt.subplots(figsize=(8.5, 5.2))
    ax.plot(tree_counts, history["training_roc_auc"], marker="o", label="Training ROC-AUC")
    ax.plot(tree_counts, history["validation_roc_auc"], marker="o", label="Validation ROC-AUC")
    ax.set_title("Random Forest Training ROC-AUC")
    ax.set_xlabel("Number of decision trees")
    ax.set_ylabel("ROC-AUC")
    ax.set_ylim(0, 1.05)
    ax.grid(True, alpha=0.3)
    ax.legend()
    _save(fig, "training_roc_auc.png", saved_files)

    # 3. Log loss is calculated from the class probabilities at each checkpoint.
    fig, ax = plt.subplots(figsize=(8.5, 5.2))
    ax.plot(tree_counts, history["training_log_loss"], marker="o", label="Training log loss")
    ax.plot(tree_counts, history["validation_log_loss"], marker="o", label="Validation log loss")
    ax.set_title("Random Forest Training Log Loss")
    ax.set_xlabel("Number of decision trees")
    ax.set_ylabel("Log loss (lower is better)")
    ax.grid(True, alpha=0.3)
    ax.legend()
    _save(fig, "training_log_loss.png", saved_files)


def _plot_training_data(
    X_train: pd.DataFrame,
    y_train: pd.Series,
    pipeline,
    saved_files: list[str],
) -> None:
    # 4. Class balance in the exact rows used to fit the model.
    class_counts = y_train.value_counts().reindex([0, 1], fill_value=0)
    fig, ax = plt.subplots(figsize=(6.5, 4.8))
    bars = ax.bar(["Low risk (0)", "High risk (1)"], class_counts.values)
    ax.bar_label(bars, fmt="%d", padding=3)
    ax.set_title("Risk Classes in the Training Data")
    ax.set_ylabel("Number of purchase orders")
    ax.grid(axis="y", alpha=0.25)
    _save(fig, "training_class_distribution.png", saved_files)

    # 5. Real input-feature distributions, separated by the training target.
    features_to_plot = [
        ("supplier_on_time_rate", "Supplier on-time delivery rate"),
        ("quality_acceptance_rate", "Quality acceptance rate"),
        ("average_delay_days", "Average historical delay (days)"),
        ("required_lead_time_days", "Required lead time (days)"),
    ]
    fig, axes = plt.subplots(2, 2, figsize=(11, 8))
    for ax, (column, label) in zip(axes.flat, features_to_plot):
        low_values = X_train.loc[y_train == 0, column].astype(float)
        high_values = X_train.loc[y_train == 1, column].astype(float)
        ax.hist(low_values, bins=22, alpha=0.60, density=True, label="Low risk")
        ax.hist(high_values, bins=22, alpha=0.60, density=True, label="High risk")
        ax.set_title(label)
        ax.set_ylabel("Density")
        ax.grid(axis="y", alpha=0.2)
        ax.legend()
    fig.suptitle("Actual Feature Distributions in the Training Data", y=1.02)
    _save(fig, "training_feature_distributions.png", saved_files)

    # 6. Model's impurity-based importance, calculated from the fitted forest.
    fitted_preprocessor = pipeline.named_steps["preprocessor"]
    fitted_forest = pipeline.named_steps["model"]
    feature_names = fitted_preprocessor.get_feature_names_out()
    importances = fitted_forest.feature_importances_
    top_indices = np.argsort(importances)[-15:]
    labels = [
        str(feature_names[index]).replace("numeric__", "").replace("categorical__", "")
        for index in top_indices
    ]
    fig, ax = plt.subplots(figsize=(9, 6.5))
    ax.barh(labels, importances[top_indices])
    ax.set_title("Most Important Features in the Trained Random Forest")
    ax.set_xlabel("Feature importance")
    ax.grid(axis="x", alpha=0.25)
    _save(fig, "training_feature_importance.png", saved_files)

    # 7. Distribution of predicted training probabilities by actual class.
    train_probabilities = pipeline.predict_proba(X_train)[:, 1]
    low_scores = train_probabilities[y_train.to_numpy() == 0]
    high_scores = train_probabilities[y_train.to_numpy() == 1]
    fig, ax = plt.subplots(figsize=(8.5, 5.2))
    ax.hist(low_scores, bins=24, alpha=0.60, density=True, label="Actual low-risk orders")
    ax.hist(high_scores, bins=24, alpha=0.60, density=True, label="Actual high-risk orders")
    ax.set_title("Model Risk Probabilities on the Training Data")
    ax.set_xlabel("Predicted probability of high risk")
    ax.set_ylabel("Density")
    ax.set_xlim(0, 1)
    ax.grid(axis="y", alpha=0.25)
    ax.legend()
    _save(fig, "training_prediction_probabilities.png", saved_files)


def generate_training_graphs() -> list[str]:
    """Create PNG graphs using the saved training history, data and model."""
    required_files = [HISTORY_FILE, TRAINING_DATA_FILE, MODEL_FILE]
    missing_files = [str(path) for path in required_files if not path.exists()]
    if missing_files:
        missing_text = "\n".join(f"- {path}" for path in missing_files)
        raise FileNotFoundError(
            "Training artifacts are missing. Run `python -m src.train_model` first.\n"
            + missing_text
        )

    history = pd.read_csv(HISTORY_FILE)
    required_history_columns = {
        "number_of_trees",
        "training_accuracy",
        "validation_accuracy",
        "training_roc_auc",
        "validation_roc_auc",
        "training_log_loss",
        "validation_log_loss",
    }
    missing_columns = required_history_columns - set(history.columns)
    if missing_columns:
        raise ValueError(f"Training history is missing columns: {sorted(missing_columns)}")

    training_data = joblib.load(TRAINING_DATA_FILE)
    X_train = training_data["X_train"]
    y_train = training_data["y_train"]
    saved_model = joblib.load(MODEL_FILE)
    pipeline = saved_model["pipeline"]

    # Remove charts from older project versions so the folder contains only
    # graphs generated by this actual-training-history workflow.
    PLOTS_DIR.mkdir(parents=True, exist_ok=True)
    for old_plot in PLOTS_DIR.glob("*.png"):
        old_plot.unlink()

    saved_files: list[str] = []
    _plot_training_curves(history, saved_files)
    _plot_training_data(X_train, y_train, pipeline, saved_files)

    print(f"Generated {len(saved_files)} training-data graphs in: {PLOTS_DIR}")
    for filename in saved_files:
        print(f"  - {filename}")
    return saved_files


if __name__ == "__main__":
    generate_training_graphs()

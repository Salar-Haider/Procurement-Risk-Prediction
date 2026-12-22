# Generated model artifacts

- `synthetic/`: demo model, metrics, training history, training snapshot and plots.
  Rebuild with `python -m src.train_model` after generating the synthetic data.
- `experiments/`: future versioned real-data experiments, separate from the demo.

Both directories are ignored by Git. Only load locally generated or trusted
joblib files; their deserialization can execute code. The original supplied
demo artifacts remain in Git tag `demo-original-v1.0` in the delivered repository.

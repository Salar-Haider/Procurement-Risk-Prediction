# Phase 1 evidence and decisions

## Task 01.1 — environment and baseline reproduction

- Original snapshot: the provided ZIP, Git tag `demo-original-v1.0`.
- Original 5 tests passed under scikit-learn 1.8.0, with incompatible saved-model warnings
  (saved estimators were 1.9.1) and a TestClient deprecation warning.
- A clean Python 3.12.16 environment with scikit-learn 1.9.1, matplotlib 3.10.8,
  FastAPI 0.141.1 and the complete pinned dependency list reproduced all five
  tests without warnings. No warning was suppressed to obtain this result.
- A fresh data generation and training run reproduced 5,000 records (3,250 train,
  750 validation, 1,000 test), all listed original held-out metrics and the
  original reference scores. Seven training plots were generated.
- Original CSV was archived with Windows line endings; regenerated content
  can use Unix line endings. Do not require byte-identical joblib or PNG files
  across platforms. The demo checks use a small tolerance for sample scores.
- `requirements.txt` contains the exact resolved Linux package versions and
  platform markers. The Windows marker has not been exercised.
- The first rebuild command attempted to use an unavailable external timing
  executable. This left the model absent and ten model-dependent tests failed.
  Re-running the documented Python commands with shell timing resolved it.

| Held-out metric | Original | Rebuilt |
|---|---:|---:|
| Accuracy | 0.6750 | 0.6750 |
| Precision | 0.3926 | 0.3926 |
| Recall | 0.3970 | 0.3970 |
| F1 | 0.3948 | 0.3948 |
| ROC-AUC | 0.6265 | 0.6265 |

Original and rebuilt confusion matrix: [[569, 164], [161, 106]].
Majority-class accuracy = 0.733; the synthetic forest does not beat that
accuracy. The original random row split includes overlapping suppliers and is
not a real-world validation. Do not promote or compare it to real-data models.
No new model optimization or enterprise capabilities were introduced.

## Task 01.2 — API contracts

- Four existing successful endpoint responses captured in `examples/responses/`.
- Sample: 58.2/100 (Medium); what-if with +20 days and penalty clause 47.5/100
  (Medium); difference -10.7 points. Synthetic, uncalibrated, non-causal.
- Threshold boundaries: 29.9 Low, 30 Medium, 64.9 Medium, 65 High.
- Test-first reproduction: four failing tests (two invalid history cases,
  missing model configuration, absent synthetic notice). The fixes pass.
- Invalid fields, unknown keys, invalid category, missing required field,
  negative scenario and contradictory order history return HTTP 422.
- The late-order history count refers to the same 12-month window as total
  orders, matching the synthetic generator. This newly enforced semantic
  constraint is intentional.
- `dataset_type` is additive on prediction outputs; the notice explicitly
  identifies synthetic data. Existing score and action fields are retained.
- Model path configuration via `PROCUREMENT_DEMO_MODEL_PATH` is optional;
  liveness remains 200 with missing model, model routes return 503.
- The legacy what-if upper cap of 365 days is preserved. More explicit
  scenario input snapshots and out-of-distribution warnings belong to Phase 5.

## Task 01.3 — organization and reproducibility

- Branch `phase-01-baseline`; supplied snapshot tagged separately.
- Synthetic generated data and model outputs are isolated, excluded from Git.
  Real data directories are reserved and ignored. Original files remain in
  the original Git tag.
- README contains clean setup, test and launch commands. Older compatible model
  formats are not automatically migrated. Train from source using the pinned
  environment. Inconsistent scikit-learn versions are errors in tests.
- GitHub Actions pipeline added. Hosted CI and the user's laptop are not yet
  verified; the pipeline's commands are exercised locally.
- The delivered project is a local demo, with no production auth, real data,
  RAG, LLM, interface or validated model. All planned enterprise features and
  stack choices remain unchanged for later phases.

### Fresh checkout and review

Fresh Git clone had no generated data nor model. A second clean Python 3.12
venv installed the pinned requirements, passed pip check, generated 5,000
rows, trained, passed all 28 tests without warnings and regenerated seven
plots. A real Uvicorn process returned HTTP 200 for /health, /docs and
/predict (58.2, Medium, synthetic_demo_data).

An independent read-only review identified no critical issues. Important:
verify release tag during packaging. Deferred minors: the missing-model API
message suggests retraining even when a custom configured path is missing
(unset or correct the override and restart); the plot generator deletes PNG
files in its dedicated generated plots directory (do not place unrelated
charts there).

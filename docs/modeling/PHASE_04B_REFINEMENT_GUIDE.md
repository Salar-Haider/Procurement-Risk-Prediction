# Phase 04B — Development-only model refinement
22 December 2026 · Windows PowerShell · CPU-first · no deployment approval

## Why this experiment
Phase 4 actual run 502eb773c74e established ITH deadline-proxy ranking above its constant baseline, but calibration drift, imprecise completion duration, below-baseline severity and weak BPI invoice cancellation remain. Its test and unseen-supplier sets are now consumed evidence. They must not be presented as untouched tests of revised models. Phase 4B compares 44 configurations (13 per binary classification task and 9 per ITH regression/research task) in up to three rolling folds each; at most 132 CV fits plus final development fits. If fewer than two folds have enough mature positives/negatives, that dataset is blocked rather than silently falling back to test rows.

## Windows setup
Save Procurement_Phase4B_Update.zip into Downloads. Open PowerShell and run:

```powershell
Set-Location "C:\Users\salar\OneDrive\Desktop\PRP\procurement-risk-prediction-phase1"
Expand-Archive -LiteralPath "$env:USERPROFILE\Downloads\Procurement_Phase4B_Update.zip" -DestinationPath (Get-Location).Path -Force
conda activate procurement-risk-training
python --version
python -m pip check
python -m pytest -q tests/test_model_refinement.py
```

The overlay only adds files. Existing data and Phase 4 bundles remain untouched. The previously installed Python 3.12 Phase 4 CPU environment is sufficient; no additional packages are needed. If it is missing, create it and install `requirements-training.txt` as in the Phase 4 guide. Six tests are expected to pass. The fictional integration fixture does not perform real-data training. Do not run the entire original app suite in a training-only environment.

## Phase 4B real-data experiment

```powershell
$DataRoot = Join-Path $env:LOCALAPPDATA "PRP-data"
python -m src.model_refinement --root "$DataRoot" --model-data-run c90e38cae05f --phase4-run 502eb773c74e --threads 2
```

This verifies upstream hashes, the original Phase 4 report, preparation schemas, development row counts and chronology. It only projects train/validation rows into Python; no original test or unseen-supplier row is returned. The prior aggregate report provides provenance, not test-derived tuning metrics. No data redownload, new GPU environment or paid services required for the experiment. Expect more work than the first ~156-second run; time and memory must be measured on Windows. Keep laptop plugged in; if interrupted, rerun creates a new directory. If fewer than two viable rolling folds remain, report blocked support rather than relaxing maturity. No model promoted automatically.

### Optional but strongly recommended — newer ANAC data coverage
After the refinement (or in a separate terminal later), run:

```powershell
python -m src.model_refinement.anac_probe --root "$DataRoot" --year 2024
```

This obtains the registry's 2024 compiled JSONL.GZ export (listed as ~45 MB on the source page, actual size may change), locally caches it and audits coverage without decompressing onto disk. Compressed input limit 200 MiB; expanded scan limit 2 GiB, 16 MiB maximum line. No raw IDs exported and no validated outcome fabricated. A download or schema error does not invalidate the independent Phase 4B experiment. Existing local file is reused if present; add --offline to avoid downloading. Use --year 2025 for the separately listed ~79 MB export only if needed; no automatic pooling or use as a new test. In this environment the binary download could not be verified; the implementation is tested on a fictional gzip fixture, not on actual ANAC files.

If the download is inaccessible, leave it separate and upload the training report first. Do not download data from unofficial mirrors or replace prior source files. See the separate fresh source audit plan.

## Send only aggregate reports

```powershell
$Latest = Get-ChildItem (Join-Path $DataRoot "data\processed\refinements") -Recurse -Filter phase4b_report.json |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
$Latest.FullName
if ($Latest) { explorer.exe /select,"$($Latest.FullName)" }
```

For the coverage report, if available:

```powershell
$Coverage = Get-ChildItem (Join-Path $DataRoot "data\processed\fresh_source_audits") -Recurse -Filter anac_coverage_report.json |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
$Coverage.FullName
if ($Coverage) { explorer.exe /select,"$($Coverage.FullName)" }
```

Upload those JSON aggregate reports only; no Parquet, source export, fitted joblib or MLflow DB. A run without phase4b_report.json is incomplete. If anything stops, share the console error.

## Methodology
- Train-only expanding windows at decision-time 40%, 60%, 80% quantiles and the original validation start. Training labels must be recorded strictly before each score-window start. Score labels must mature before that window's end. Drop crossing document/tender groups on both sides. A minimum of 10 of each class per fitting and scoring block is a practical support guard, not an adequate precision guarantee. Strict outcome maturity changes the completed cohort and may preferentially retain quick outcomes. Reconcile counts; do not make up absent outcomes. Phase 4B reuses earlier train and validation data, so no claim of independent final generalization.
- Fixed comparison grid: original RF; engineered and conservative RF; logistic with and without class balancing; CatBoost, XGBoost, LightGBM; classical/ridge and boosted MAE regressors. Original Phase 4 learner hyperparameters remain available; alternate configurations and feature ablations are bounded, not exhaustive Bayesian optimization. Three baseline families (constant, smoothed context group, recent context group) compete directly against learners. Classification group rate uses 50 pseudo-observations at the relevant training prevalence; regression group median requires 30 cases; otherwise fallback. Recency windows 180 days ITH / 60 days BPI. Model selection on macro fold AP/prevalence (larger is better) or MAE/constant MAE (smaller), tie Brier or RMSE ratio, then baseline. Ratios are not accuracy.
- Engineered features use only original allowlisted columns: log numeric transforms, cyclic month, amount ratios, prior-count shares, context interactions, fixed weak prior for BPI history-based cancellation rate, receipt/reversal and change counts. No IDs, future events, labels or metadata in predictors. Conservative ablations remove latest-snapshot amounts/category/calendar for ITH and selected-resolution supplier history/calendar/context for BPI; even remaining ITH fields are not proven versioned point-in-time snapshots. No fabricated original deadline. No synthetic positives.
- Separate repurposed validation roles: first 50% calibration, next 25% calibration/policy selection, last 25% diagnosis. Each label must precede its own role end time and crossing groups dropped. Calibrator choice raw vs sigmoid vs isotonic (isotonic requires 100 of each class and score diversity) by Brier on the policy role; identity/raw may win. Policy also determines provisional review capacities 10% and 30%; selection and capacity determination share one development role, not an independent acceptance set. Inadequate policy support blocks tiers.
- Report adaptive-bin calibration and absolute/rate errors, AP, ROC-AUC, Brier, review fractions, priority monotonicity, subgroup and paired group-bootstrap improvement against strongest cross-validated baseline. Neither fixed nor adaptive ECE alone demonstrates calibration. Review capacity is provisional; business costs/approval not assigned. Frozen choice and bundle hashes written before scoring reused diagnostic role. No re-selection after diagnostics.
- Duration: compare original and group/recent baselines, alternative regressors and calibrate group-max residual intervals targeting 90% on earlier mature validation. Evaluate empirical row and group coverage and width on diagnostic; this is not guaranteed predictive coverage under drift or a verified delivery-date model. Censor-aware duration cannot be fit reliably without verified incomplete contracts and observation history.
- Severity: explore conditional **positive-only** overrun days. This is a changed research target, not a replacement for unconditional severity and not a feature available at decision-time. No all-row expected-overrun calculation or claim of reliable risk severity. Keep original all-row severity blocked regardless of conditional improvements.
- MLflow local SQLite, per-candidate fold metrics, hashes, versions, CPU resource use and serialization parity. All artifacts experimental. Neither a good diagnostic result nor a model winning CV permits production promotion. Before independent evaluation, lock data mapping and acceptance criteria for calibration, baseline lift, capacity, subgroup support and useful interval width. Await an actual compatible fresh holdout and business cost decision.

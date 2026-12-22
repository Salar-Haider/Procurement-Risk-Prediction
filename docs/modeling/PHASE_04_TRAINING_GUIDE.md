# Phase 04 — Experimental ML training and evaluation
22 December 2026 · Windows PowerShell · CPU-first · No production model approval

## What this update changes

It adds an independent `src.model_training` runner, a separate training dependency file, and tests. It does not edit the original FastAPI app, synthetic demo model, earlier data-processing code or local data. No new procurement dataset is downloaded. The only installation downloads are Python libraries.

Phase 3 has 108,564 ITH and 97,290 BPI retained observations. These are distinct cohorts, not one pooled dataset. Only 65,655 ITH and 46,533 BPI training observations are used for full candidate fits. BPI has only 570 positive training cases (1.225%); the validation has 366, standard test 391, unseen-supplier test 149. Therefore ranking, calibration, review capacity and uncertainty matter more than unqualified accuracy.

## Step 1 — Apply the update

Save the supplied ZIP to Downloads. Open PowerShell in the existing project folder, not a new empty project:

```powershell
Set-Location "C:\Users\salar\OneDrive\Desktop\PRP\procurement-risk-prediction-phase1"
Expand-Archive -LiteralPath "$env:USERPROFILE\Downloads\Procurement_Phase4_Update.zip" -DestinationPath (Get-Location).Path -Force
Test-Path .\requirements-training.txt
Test-Path .\src\model_training\__main__.py
```

Both Test-Path commands should print True. If the ZIP is elsewhere, change only its path. This overlay contains new files only.

## Step 2 — Create a separate training environment

Keep the existing procurement-risk environment intact. Use Python 3.12, not the original base Python 3.13.

```powershell
conda create -n procurement-risk-training python=3.12 -y
conda activate procurement-risk-training
python --version
python -m pip install -r requirements-training.txt
python -m pip check
```

Use the CPU XGBoost package. The Windows x64 Python 3.12 model wheels were checked for availability. If a command fails, stop and provide the error. Do not downgrade or upgrade the existing app environment. The optional full dependency resolver is not a guarantee that every Windows installation will succeed.

## Step 3 — Run the fictional-fixture tests

```powershell
python -m pytest -q tests/test_model_training.py
```

Expect five passing tests. The test runs all model families with deliberately tiny fictional data and reduced boosting iterations; those results are not evidence of actual accuracy. The tests do not read or alter your prepared data. Run the targeted tests only in the training environment; original application tests require their original environment.

## Step 4 — Verify the real Phase 3 data and run

```powershell
$DataRoot = Join-Path $env:LOCALAPPDATA "PRP-data"
$ModelData = Join-Path $DataRoot "data\processed\model_data\c90e38cae05f"
Test-Path (Join-Path $ModelData "phase3_report.json")
Test-Path (Join-Path $ModelData "ith_experimental.parquet")
Test-Path (Join-Path $ModelData "bpi_experimental.parquet")
python -m src.model_training --root "$DataRoot" --model-data-run c90e38cae05f --threads 2 --high-review 0.10 --total-review 0.30
```

All three paths should exist. Keep the previous Phase 2 source and eligibility report folders too: their stored SHA-256 fingerprints are checked. The runner rehashes the prepared Parquet files, validates their feature schemas, outcomes, chronology and partition/group integrity, then trains on the existing partitions. Keep the laptop plugged in and other heavy applications closed. CPU-only execution with two workers is designed for the Ryzen 5 / 16 GB laptop; running time and memory must be measured on your laptop, and are not yet verified. No GPU required initially. If the process is interrupted, re-run the same command; it creates a new run and never overwrites an earlier experiment. An incomplete folder without phase4_report.json is not a completed result. Do not adjust hyperparameters based on test outcomes.

The 10% and 30% review limits are a **provisional validation capacity scenario**, not business-approved risk thresholds or probability cutoffs. High priority can cover at most 10% of policy-validation rows, and medium+high at most 30%; tied scores are kept together. Actual future review rates may differ. Neither costs nor legal/business decisions are implied.

## Step 5 — Share the completed aggregate report

At the end the exact path is printed. To locate the most recent complete run:

```powershell
$Latest = Get-ChildItem (Join-Path $DataRoot "data\processed\experiments") -Recurse -Filter phase4_report.json |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
$Latest.FullName
if ($Latest) { explorer.exe /select,"$($Latest.FullName)" }
```

Upload only `phase4_report.json` to this conversation. Do not upload raw data, Parquet, joblib bundles, or the MLflow database. If training stops, share the console error instead. No real model will be promoted automatically.

## Method and controls

- Targets: ITH retrospective recorded-deadline overrun classification, nonnegative recorded overrun days, and award-to-completion days; BPI conditional first observed invoice resolution cancellation classification within 90 days. ITH selected completed records, original deadline revisions and point-in-time source availability are not verified. BPI excludes unresolved/ambiguous records. These are not calibrated probabilities of overall business failure, future delays across industries, cost overrun, shipping delay, or supplier quality.
- No pooling. Train-only feature transforms: median numeric imputation and missing indicators, scaling, one-hot categorical columns with rare-category handling. No raw IDs, label times or outcomes enter features. All families share transformations; CatBoost uses encoded features rather than its native categorical algorithm, and XGBoost sparse implicit zeros follow its missing-value handling. Test frames are loaded for integrity checks, not model fitting or candidate selection.
- Classification: constant historical-rate baseline plus two fixed configurations (one class-balanced) each for Logistic Regression, Random Forest, CatBoost, XGBoost and LightGBM. No oversampling or artificial real-data labels. Regression: median baseline plus Ridge, Random Forest, CatBoost, XGBoost and LightGBM, one configuration each per ITH target. Negative regression predictions clipped to zero. This bounded search is a first credible comparison, not exhaustive optimization.
- Validation split by decision timestamp into tuning (first ~50%), calibration (~25%) and policy (~25%). Groups crossing cuts are excluded, not reassigned. Each requires at least 10 positive and 10 negative cases. All Phase 3 validation labels matured before the outer test period; internal roles are separate model-development roles, not fully independent historical backtests (label availability may extend beyond the next internal decision cut). If support is inadequate the runner stops instead of reusing test data.
- Choose model by tuning average precision (AP, the non-interpolated precision-recall summary; tie lower Brier), or MAE for regression (tie RMSE). Candidate fit data is always the original train partition. Sigmoid calibration is fit on a separate calibration portion; identity fallback if raw scores constant or slope nonpositive. Policy chosen only on policy role. All selections, transforms, calibration, and thresholds are saved and hashed before scoring either test. The original training data are not refit using validation labels.
- Evaluate selected model and train-rate/median baseline on both held-out partitions. Report AP, ROC-AUC, Brier, log loss, ECE/calibration bins, band counts, review rates, precision, recall, F1 and confusion counts. Regression reports MAE, RMSE, median absolute error and R². Small subgroup outcomes suppressed (minimum 50 rows and, for classification, ≥10 in each class). Group bootstrap 95% intervals describe conditional sampling variation, not all sources of uncertainty or a future prediction interval.
- Learning curves for each binary champion retrain on earlier group-safe 25%, 50%, 75%, 100% training prefixes and score only tuning validation. Temporal composition changes across prefixes; not a pure causal estimate of extra data. A still-rising curve or unstable rare-event estimates can motivate a later data expansion. Real test data are not used for sizing decisions during this run.
- Locally tracked MLflow SQLite experiment records parent, 30 model trials, estimator parameters, metrics, seeds, versions, run time, process RSS sampled every 250 ms, hardware, source/code SHA-256s, frozen development artifacts and selected bundles. A versioned local manifest is embedded in frozen_development.json and the aggregate report; original model is untouched. Each bundle contains feature schema, preprocessor, estimator, calibrator, thresholds, status and limitations. CPU reload parity checked on policy rows. Do not load untrusted joblib files.
- Evaluation is experimental: a model should improve on baseline AP and Brier (or MAE) on both holdouts, deliver useful review lift and acceptable calibration by subgroup. Those checks are not a deployment approval. Absolute business-cost thresholds, external industry validation and production model registry/serving remain future work. No LLM is trained in Phase 4.

## Optional local MLflow inspection (after successful run)

The SQLite database and artifacts are saved alongside the report. To open the local dashboard:

```powershell
$RunFolder = $Latest.Directory.FullName
$TrackingUri = "sqlite:///" + ((Join-Path $RunFolder "mlflow.db") -replace '\\','/')
python -m mlflow ui --backend-store-uri "$TrackingUri" --host 127.0.0.1 --port 5000
```

Visit http://127.0.0.1:5000 in your browser while the command runs; Ctrl+C stops the server. Do not bind to a public interface. The report is sufficient; this is optional.

## Phase 04 exit

Inspect the actual Windows report before ticking Phase 04. A weak BPI model may warrant more positive examples or a revised task; no test-set retuning. The ITH and BPI target limitations remain regardless of measured scores. Phase 05 explainability and recommendations will proceed only after user instruction and evidence review.

# Phase 4D — First recorded goods-receipt timing experiment
22 December 2026 · actual verified BPI data · experimental only

## Objective and scope

This is a deliberately bounded component of the original enterprise procurement risk platform. Predict at the recorded purchase-order item creation event, not supplier selection or an earlier proposed-order stage. Predict the time to the first uniquely observed ERP goods-receipt posting **conditional on that posting being observed within 90 days**, with no prior or tied competing deletion or reversal. The two conditional probabilities are P(T>30 | eligible observed T≤90) and P(T>60 | eligible observed T≤90). These do NOT estimate actual physical delivery, full-quantity delivery, missed contractual deadline, all-order nonreceipt, 90-day breach, supplier-caused failure, quality or financial loss. The earlier Phase 4C screen excluded all later reversals and used variable observed follow-up; the new fixed-window definition deliberately differs and includes later reversals as first posting facts (reported separately). Do not equate its counts with 4C.

The 90-day fixed window prevents the model from extrapolating beyond verified follow-up. The log is not proof of complete capture. Missing or over-window postings, deletions, reversals before/tied receipt, ambiguous identities and out-of-year items are reported rather than mislabeled. Within-90 condition selects future outcomes and limits any recommendation to a research cohort. No live scoring, deployment, or universal composite score is authorized.

## Reproducible cohort

Official BPI Phase 2 data: 1,595,923 events and 251,734 input items. Source fingerprint and prior receipt qualification report reconcile. User's Windows 4C run dda3b19f802e matched independently verified counts. Actual development host 4D run 5fa4f07aeff6 on 22 Dec 2026; exact pinned training packages (scikit-learn 1.9.1, CatBoost 1.2.8, XGBoost CPU 3.1.3, LightGBM 4.6.0, DuckDB 1.4.2). CPU, two threads, DuckDB 3 GB memory cap (not a whole-process memory measurement); 18.1 seconds on development host, not a Windows runtime guarantee.

| Partition | Decision window, end exclusive | Items | T≤30 | 30<T≤60 | 60<T≤90 |
|---|---|---:|---:|---:|---:|
| Train | Jan 1–Apr 1 | 47,830 | 41,909 | 4,779 | 1,142 |
| Model selection | Jul 1–Jul 16 | 7,219 | 6,324 | 701 | 194 |
| Calibration | Jul 16–Aug 1 | 7,610 | 6,712 | 761 | 137 |
| Temporal holdout | Nov 1–Jan 1 2019 | 22,392 | 19,519 | 2,620 | 253 |
| Reserved-supplier temporal holdout | same later window | 5,937 | 5,402 | 507 | 28 |
| **Total** | | **90,988** | 79,866 | 9,368 | 1,754 |

Decision windows are predefined and separated by gaps: the entire fixed 90-day ascertainment of train precedes July 1; selection and calibration are separate document-disjoint cohorts, both mature before Nov 1. Hash-reserved supplier groups cannot enter development or regular test; mixed reserved/nonreserved groups excluded. Group crossing is checked on the creation spine including unknown cases and gap decisions. Document overlap zero and reserved supplier overlap zero. Reserved-supplier test may have prior operational history; it is not a zero-history cold-start test. Cold-history support reported in JSON. The fixed cohorts are intentionally much smaller than the 4C audit because of maturation windows, grouping, holdout and selection; keep all exclusions in the aggregate report.

## Point-in-time feature controls

Five history features: prior other-document orders; prior first receipts within 90 days; conditional prior mean days; observed prior >30 and >60 rates. Use only events strictly before the decision date, subtract all history from the current document, do not select history by eventual reversal or future eligibility. Supplier/document keys and labels are excluded from model features. Creation event context (workflow, spend area, subarea, document type, item type, document category, GR-based invoice flag) is a separate ablation: the source is retrospective and these may be copied case attributes, not verified original snapshots. There is no real purchase amount, promised lead time, quantity, defects or financial outcome. No target encoding, post-order feature, oversampling or leakage-prone random split. A history-only version tests predictive value without context, but even historical event availability is not certified outside the log.

## Fixed experiment

For each task compare the training-global baseline, smoothed supplier-history baseline (20 prior pseudo-items), linear Ridge/logistic, CatBoost, XGBoost and LightGBM. Eight learned candidates per task (four families × history only or history plus context). All fitted on train; selection by duration MAE or 3-class log loss on selection only. A single 3-class distribution provides monotone 30- and 60-day risks, rather than two independent potentially contradictory classifiers. Separate held-out calibration with a single bounded scalar temperature on the 3-bin probabilities; ML variants chosen without test metrics. Frozen selection manifest written before held-out evaluation. Explicit no production model promotion.

## Actual results

Duration: selected supplier-history baseline (selection MAE 6.0901 days), narrowly beating best ML candidate LightGBM history-only (6.1346 days). CatBoost with context 6.1428 days. No reason to replace the simple duration baseline with a more complex learner. It is a conditional point estimate, not a delivery promise or precision guarantee.

| Evaluation | Global median | Selected supplier-history MAE | Reduction vs global |
|---|---:|---:|---:|
| Temporal holdout | 9.922 d | 7.017 d | 29.3% |
| Reserved-supplier holdout | 9.265 d | 6.600 d | 28.8% |

The duration model underestimates on average by 2.80 and 2.29 days respectively; 90th percentile absolute errors are 17.29 and 15.11 days. These errors are too large to claim precise fulfillment planning. The same selected baseline by construction ties its own baseline comparison.

Ordered distribution: selected CatBoost with context (selection log loss 0.29056, history-only CatBoost 0.29359). Temperature 1.08567 fitted on separate calibration cohort. Temporal holdout 3-bin log loss 0.34168 versus 0.39986 supplier-history and 0.42691 global. Reserved-supplier holdout log loss 0.27674 versus 0.29583 and 0.33456. Log loss and Brier lower better; AP and ROC-AUC higher better.

| Cohort / horizon | Actual positives | AP | AUROC | CatBoost Brier | Supplier-history Brier |
|---|---:|---:|---:|---:|---:|
| Later / >30 | 2,873 | 0.4758 | 0.8432 | 0.08919 | 0.09239 |
| Later / >60 | 253 | 0.2107 | 0.9330 | 0.01007 | 0.00966 |
| Reserved supplier / >30 | 535 | 0.2661 | 0.8246 | 0.07581 | 0.07702 |
| Reserved supplier / >60 | 28 | 0.0319 | 0.8366 | 0.00497 | 0.00480 |

AP base rates: 0.1283, 0.01130, 0.09011, 0.00472 respectively. Do not mistake AUROC for accuracy. 200 paired document bootstrap replicates: CatBoost >30 Brier difference vs supplier-history on later cohort −0.00320, interval [−0.00589, −0.00094]; reserved cohort −0.00121, interval [−0.00486, +0.00191], inconclusive beyond history. >60 Brier is worse than supplier-history on both, and reserved >60 has only 28 positives (minimum 50). Average predicted vs observed rates: later >30 10.59% vs 12.83%; >60 1.67% vs 1.13%; reserved >30 8.42% vs 9.01%; >60 1.29% vs 0.47%. The probabilities are not yet reliably calibrated for operational use, especially 60-day. Document bootstrap is descriptive, not external population generalization. No operational thresholds or automatic actions. Metrics were calculated on a new bounded target from previously inspected BPI raw source (not a fresh independent real-world external test).

## Release decision

- Conditional 30-day model: promising experimental ranking, not production. Stronger time holdout Brier than supplier history, inconclusive incremental gain for reserved suppliers, context field provenance unverified.
- Conditional 60-day model: no promotion; weaker Brier than supplier history, inadequate reserved positive support, overpredicts.
- Duration: supplier-history baseline wins selection; investigate new data and stronger as-of metrics before precision claim.
- Actual contractual delay, quality and costs: require original PO deadlines, full quantity receipt/inspection labels and comparable actual cost/initial amount. No scores generated here.
- Direct source follow-up: rechecked Global Fund PQR public source and current transaction report; the linked Tableau export still reports Unexpected Error. Source and historic journal study align with direct scheduled-vs-actual delivery but obtaining the raw export and auditing coverage/licensing remains blocked. No synthetic incoming inspection or customer delivery proxies substituted. USAspending GSA result from Phase 4C has inadequate rare default/cause support; broader agency historical cohort remains unqualified. No new source promoted.

## Windows local procedure

Extract Procurement_Phase4D_Update.zip directly into the existing procurement-risk-prediction-phase1 project root. Keep the existing procurement-risk-training Conda environment; no changes to requirements or previous models. From PowerShell:

```powershell
$DataRoot = Join-Path $env:LOCALAPPDATA "PRP-data"
python -m src.receipt_models --root "$DataRoot" --bpi-run c9d5802b7f39 --receipt-run dda3b19f802e --memory-gb 3 --threads 2
```

The audit verifies prior source and receipt report fingerprints, builds new local Parquet, trains and evaluates models without downloading raw data, writes selection_frozen.json, a trusted-local experimental bundle and aggregate report in a new run folder. All files are under the external local data root. The model bundle remains experimental and is not loaded by the API. Share only receipt_model_data_report.json and phase4d_report.json from the path printed in console. Do not share source parquet or model bundle. For preparation only use --prepare-only. Full CPU training completed in 18.1s here with exact pinned versions; your laptop's runtime may differ.

## Verification and implementation

New modules src/receipt_models/data.py, experiment.py, __main__.py plus tests/test_receipt_models.py. Five new fixture tests cover same-day, current document and future history exclusion; exact followup boundary; competing/unknown outcomes; group/supplier holdout; ordered probabilities, fallback and group bootstrap. 24 relevant tests across receipt, qualification, model-data, eligibility, and data pipeline suites passed. Entire app/MLflow test suite was not rerun this turn. Real run completed through the exact CLI with pinned training versions. No existing app model or source artifact overwritten.

Sources: https://icpmconference.org/2019/icpm-2019/contests-challenges/bpi-challenge-2019/ ; https://www.theglobalfund.org/en/sourcing-management/price-quality-reporting ; https://doi.org/10.1016/j.jhealeco.2025.102996 .

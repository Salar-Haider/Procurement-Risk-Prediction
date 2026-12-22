# Phase 4C corrected: procurement risk, not amendment prediction
22 December 2026 • Research and source qualification only

## 1. Scope correction

The original application predicts late delivery, quality failure and contract issues for a proposed purchase order using supplier performance/history, required lead time, amount, quantity, contract/payment terms, penalty clause and sourcing context. Preserve that decision point. The approved enterprise expansion includes cost risk, lead-time estimates, explainability, scenario and batch analysis, supplier intelligence, human review, professional reports, and a structured form/natural-language LLM interface.

Predictive ML, not the LLM, must own probabilities. Separate models and explicit unsupported states are essential. There is no justified universal risk probability from incomparable sector-specific models. A general change order is not evidence of failure. Stop the previous SECOP amendment-target promotion path; retain its code and evidence as research, not as a prerequisite or flagship target. Existing Phase 4/4B scores are experimental; their inspected tests are consumed and cannot serve as another independent gate.

## 2. Source decisions

| Source | Principal use | Qualification result |
|---|---|---|
| BPI Challenge 2019, real multinational coatings procurement log | First ERP goods-receipt posting duration from recorded item creation; later posting relative to a fixed user-defined horizon, conditional on observed non-reversed receipt | Full official data downloaded, verified and profiled; viable **experimental lead-time candidate only**. Not contractual or quantity-complete delivery. |
| Global Fund PQR | Actual scheduled-versus-final delivery, lead time, health-product supplier performance | Strongest direct conceptual match located. Official data entry manual and peer-reviewed research confirm dates. Public export failed; raw counts, fields, permissions and usable cohort not verified. |
| USAspending, federal procurement transaction history | Explicit default/cause termination within a fixed horizon from initial award, not generic modification | Official codes E and X verified; full FY2023 GSA archive audited (1,561,586 transactions, just 7 E/X actions, only 1 purchase order). GSA is not suitable as the flagship contract-risk training set. Other agencies may differ; cross-year histories unqualified. |
| USAID SCMS shipment pricing archive | Direct-drop shipment lateness relative to recorded schedule | 10,324 rows in two identical public copies; only 4,587 comparable direct purchase rows, 255 late. Old data, unknown schedule revisions and provenance/license concerns. Secondary exploratory check only, not flagship training. |
| Italian Tender Hub | Recorded-completion research, sector context | Original commitment deadline not verified; conditional completion only. Existing experiments stay labeled experimental. |
| SECOP I/II | Research context about recorded changes | Reject ordinary amendments as original delivery, quality or contract failure labels. |
| Synthetic, e-commerce customer delivery and inspection demo data | Testing/demo only | Reject as procurement risk ground truth. |

## 3. Actual BPI audit

Reacquired official ZIP, SHA-256 372b5a15c30f4a21b370db25b1912cc60ad1104d4198cfd34f8aecb2f4c2425a. This is the exact Phase 2 release already obtained on Windows. Reprocessed with pinned DuckDB 1.4.2 using 3 GB / 2 threads. Observed 1,595,923 events, 251,734 items, 76,349 documents: match the original report. New audit screens unique creation in 2018, timestamp and attribute consistency, required receipt, and no outcome at/before creation. Conservative audit ends before 2019-04-01; this is an analytical window, not proof of capture completeness.

- 243,114 items passed pre-outcome screen; 8,620 excluded (646 timestamp review; 3,239 inconsistent attributes; 713 receipt not required; 4,022 outcome at/before creation).
- 226,351 have an observed first receipt, no recorded reversal within audit window and no deletion before or tied with receipt; 66,517 distinct anonymized purchase documents, 1,567 vendor codes; two anonymized company codes in a single corporate group. Median first posting duration 10.10 days, p90 33.89 days. These are descriptive empirical statistics, not predictions.
- 8,222 deletion-before/tied; 2,071 recorded reversals; 6,470 with no observed receipt. Never label missing receipt as actual delay, cancellation as supplier-caused, or reversal as product defect.
- Screened spend areas include packaging 109,110; sales 65,760; trading/end products 22,101; additives 18,303; logistics 1,568; others include chemicals, resins, solvents, pigment, services. Strong concentration in one multinational and a limited time window.

| User-defined horizon | Within horizon, observed | Later first receipt, observed | Missing/competing/ambiguous |
|---|---:|---:|---:|
| 30 days | 199,698 | 26,653 | 16,763 |
| 60 days | 219,881 | 6,470 | 16,763 |
| 90 days | 223,814 | 2,537 | 16,763 |

The late-within-cohort 30-day rate is about 11.8%; 60-day 2.9%; 90-day 1.1%. These are *not* contractual missed-delivery probabilities. Missing observations are concentrated in Q4 (4,728 of 6,470), and only 56 observed 90-day-later items come from Q4: strong potential censoring/reporting bias. Do not pool and train a 90-day classifier as if fully observed. Later model design needs censoring/competing-risk treatment or explicitly conditional duration modeling, maturity-purged temporal evaluation, document/holdout supplier separation, decision-time allowlist, ablations and uncertainty coverage. Case attributes on event rows may be retrospectively copied; verify as-of availability, exclude unverifiable predictors. Anonymized amounts are not real USD. No promised date or physical quantity-complete timestamp. Never present these results as directly predicting original deadline breach.

## 4. PQR direct delivery candidate and acquisition gate

Global Fund officially records purchase order date, scheduled delivery date, actual delivery date, product/manufacturer and costs. Documentation says the final shipment date is used where a consignment is delivered in parts. Wang and Zahur's 2025 Journal of Health Economics study, covering 106 LMICs, reports 53,752 raw transactions in 2007–2017 and 39,289 after filtering for four drug group areas, not current data counts. It defines delay by actual vs scheduled PO delivery and lead time by actual vs PO date. This is procurement (medicines, diagnostics, health products), not consumer shipping. Published prices are realized, not original quoted prices, so using them as pre-order predictors or cost-overrun labels would be leakage/invalid. The official caveats include receipt-triggered data entry, misreporting, correction and delayed verification: incomplete/unreceived orders missing, so selection bias remains even with an export.

The official public Tableau report returned Unexpected Error, and direct CSV export timed out. No independently downloaded PQR transaction data, no verified raw header, no verified current size or ML reuse terms. Do not promise that it will download or work. Next acquire public detailed full export (if accessible), otherwise request an authorized de-identified dataset with original PO commitment history, all PO statuses and actual quantities. Audit exact columns, reporting date, product/PO grouping, chronology, original vs revised deadline, event maturity, quantity completion, point-in-time features, and commercial reuse. Train only after these gates. Do not use any invented values.

## 5. USAspending genuine contract-failure candidate

Official procurement modification code E is default termination (complete or partial), X is cause termination. Convenience termination F, administration M, funding C, additional work A, scope changes D and other types are not equivalent to failure. Candidate label: a recorded E/X on an initial award's stable key within 365 days (or predeclared maturity horizon); a positive is explicit recorded adverse termination, a negative requires complete reporting through horizon, not merely no row in an incomplete extract. Initial transaction and as-of recorded predictor/availability, contract grouping, agency coverage, cross-year action history, duplicates/corrections, category, supplier identity, competing events, rare-positive supports and supplier/time holdouts must reconcile before training.

Live API listed official FY2020–2023 GSA contract archive URLs, each 293–339 MB compressed, archived 2026-12-06. Two 100-row purchases-only transaction pages (2022-06-15 and 2023-06-21) returned action codes, including null new actions and ordinary modification types; neither sample had E/X and both have additional pages. Two other date requests returned HTTP 403. The pages cannot estimate prevalence or train a model. The full FY2023 GSA archive (327,162,910 compressed bytes) was obtained and both CSV members were scanned with strict delimiter/quote/escape settings, no ignored rows. SHA-256 0878638ccb5b09a0570819a154cc7bd576718348988549098bac51a91ad3f681. 1,561,586 transactions (all distinct transaction keys), 1,381,607 distinct award keys; just **7 E/X actions (3 default, 4 cause)** on 7 distinct awards, including exactly **1** on direct purchase order type B (148,358 type-B actions, 141,570 type-B award keys). Two of the 7 have null award type, one type D, three type C, zero type A. Ordinary convenience termination accounted for 45,731 actions; using it or generic modifications as failure would invent labels. Archive name date 20261206 differs from inner CSV file date 20261210; record both, do not infer historical as-of snapshots from the names. This is a fiscal-year transaction census for the agency archive, not a mature award cohort; no event probability can be inferred without cross-year linkage. Despite massive row count, GSA target support is inadequate; do not choose it as the primary dataset. Other agency populations must be audited separately with enough observed positives. FY2020–2022 archive listings not outcome-audited.

## 6. USAID direct shipment data audit

USAID supply chain shipment pricing, PEPFAR health commodity supply. Historic source metadata at AmeriGEOSS (identifier a3rc-nmf6). Two independent public CSV paths downloaded (3,785,904 bytes each), both SHA-256 918b992dd3e8d4b64d2a727b2c4ea607603d0c58f19484e73f7b78528c6a8673. Independent mirror agreement is not a publisher signature. Archive metadata contains conflicting CC BY-ND and CC BY statements; do not redistribute or train commercially without clarified permission.

10,324 unique rows: 5,404 warehouse/RDC transactions not comparable to direct vendor ordering; 328 direct rows have missing order date; 5 chronological contradictions. Of 4,587 eligible direct-drop rows, 255 (5.56%) delivered after the recorded scheduled date; 2,690 distinct PO/SO identifiers, 68 vendor names, 40 countries. 2015 has only 14 positive cases; 2014 only 23. No proof scheduled date is original, and delivered/recorded dates are retrospective. Do not treat final freight, invoice value, delivery date, etc. as order-time predictors. Not a strong validation backbone or general cross-sector model.

## 7. Original risk coverage and release gates

- Delivery breach: needs original PO commitment, actual full delivery and quantity, comparable mature orders. PQR next source candidate, pending retrieval and qualification.
- Lead time: BPI conditional first-receipt duration is an aligned but restricted benchmark; actual delivery lead time requires PQR or equivalent.
- Supplier reliability: build strictly prior observed outcome counts/rates with minimum support and uncertainty; do not claim an independent supplier failure probability from a proxy.
- Quality failure: need genuine accepted/rejected or returned quantities linked to PO/inspection, including non-failures and timestamps. PQR certifications and BPI receipt reversals do not qualify. No trusted appropriate public source qualified in this review.
- Contract risk: explore explicit E/X termination from complete USAspending histories only if another agency passes positive support; the audited GSA archive is inadequate. Distinct government award-time domain.
- Cost overrun: need initial signed same-scope amount and actual final cost in a comparable currency and unit. Invoice values and obligation changes do not prove overruns; no source qualified here.
- Overall risk: do not average probabilities from incompatible populations. A transparent business-rule priority with provenance may be specified later; unsupported risk dimensions explicitly unavailable.

Acceptance: documented permissions and source checksums, actual label semantics, no setting of unknown outcomes to negative, identity reconciliation, decision-time leakage and label maturity checks, adequate positive counts across train/validation and untouched future/supplier test cohorts, baseline comparisons, cost-aware operational metrics/calibration, external validation and model card; no 100% accuracy promise. Laptop can run the tested DuckDB audit under 3 GB and 2 threads. GPU hardware is not a substitute for representative ground truth or external validation.

## 8. Windows reproducibility (optional, since the same official ZIP was checked here)

The additive corrected ZIP contains only the new BPI receipt qualification module, two targeted fixture tests, and this research note (no datasets or trained models). It can be extracted into the existing Phase 1 project root regardless of whether the earlier SECOP overlay was installed. In the existing procurement-risk Conda environment:

```powershell
$DataRoot = Join-Path $env:LOCALAPPDATA "PRP-data"
python -m src.dataset_qualification.receipt_probe --root "$DataRoot" --bpi-run c9d5802b7f39 --memory-gb 3 --threads 2
```

This uses only the existing local Parquet. Return the generated receipt_qualification_report.json if local corroboration is desired; no raw data sharing. Two targeted tests passed, including exact horizon, unresolved/reversed/deleted/tied cases and manifest-count mismatch. The complete official BPI data and full FY2023 GSA archive were processed successfully; full project suite not rerun in this turn. No model trained, no model promoted, and no Phase 5 authorization implied. Prioritize direct delivery source availability and explicit original target gate before proceeding to new training.

## Sources

- IEEE/ICPM challenge source: https://icpmconference.org/2019/icpm-2019/contests-challenges/bpi-challenge-2019/ and https://www.tf-pm.org/competitions-awards/bpi-challenge/2019
- BPI dataset DOI: https://doi.org/10.4121/uuid:d06aff4b-79f0-45e6-8ec8-e19730c248f1 (CC BY 4.0 per Phase 2 manifest)
- Global Fund public report: https://www.theglobalfund.org/en/sourcing-management/price-quality-reporting/
- PQR quick guide p. 11, 17, 20: https://www.theglobalfund.org/media/5870/psm_pqr_quickguide_en.pdf
- PQR caveats: https://www.theglobalfund.org/media/5871/psm_pqrdatacaveats_note_en.pdf
- Wang and Zahur (2025), Journal of Health Economics: https://doi.org/10.1016/j.jhealeco.2025.102996 ; detailed working paper https://www.canadiancentreforhealtheconomics.ca/wp-content/uploads/2025/05/Wang-and-Zahur-2025.pdf
- FPDS action reason dictionary: https://www.fpds.gov/help/Reason_for_Modification.htm
- USAspending API documentation: https://api.usaspending.gov/docs/endpoints
- Official GSA FY2023 archive: https://files.usaspending.gov/award_data_archive/FY2023_047_Contracts_Full_20261206.zip
- Archived USAID dataset metadata: https://data.amerigeoss.org/dataset/supply-chain-shipment-pricing-data
- SCMS public copies: https://github.com/MSadriAghdam/Supply-Chain-Prediction_Neural-Network-ML and https://github.com/aniyant/shipment-pricing-prediction-dataset

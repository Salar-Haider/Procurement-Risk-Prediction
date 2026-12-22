# Phase 3 — Target and point-in-time feature specifications

22 December 2026 · Specification v1 · Preparation code verified on fictional fixtures; real Windows report pending.

## Decision record

Our public Italian tender dataset (ITH) contains contract activities after the award, not a versioned award-time deadline or logistics shipment timeline. The ITH paper describes awards, start/end and economic information, but does not demonstrate original deadline version history or field-level historical publication timestamps. Source: Nai, Sulis & Meo, Scientific Data 11, 1452 (2024), https://doi.org/10.1038/s41597-024-04342-5. Dataset https://doi.org/10.5281/zenodo.12179651.

BPI Challenge 2019 represents a multinational paints/coatings company's procurement system. Its documentation distinguishes three invoice/receipt matching workflows plus consignment, which does not use invoices at PO item level. Multiple invoice and receipt messages within an item require matching that is not identifiable solely from the event description. Source: IEEE Task Force on Process Mining, https://www.tf-pm.org/competitions-awards/bpi-challenge/2019 ; BPI data DOI https://doi.org/10.4121/uuid:d06aff4b-79f0-45e6-8ec8-e19730c248f1 . Use the locally verified CSV release, not another log version.

ANAC describes distinct award, execution and completion/acceptance stages: https://www.anticorruzione.it/documents/91439/16ff4bcb-24f6-f3f9-898e-d682913f698c#page=11 . That lifecycle alone does not prove particular ITH snapshot values are original, complete or comparable.

Do not combine unrelated populations or mix their target probabilities. Neither source validates logistics delivery lateness, quality failure or financial loss for a universal procurement product. The old synthetic order form is still a demo; no synthetic labels enter this pipeline. New models are experimental until the Phase 4 evaluation/acceptance gate. Both prepared cohorts are conditional and potentially selective; no production risk for every order/contract is claimed.

## Target 1: ITH recorded-deadline overrun (experimental)

- Unit: one unambiguous compound award (CIG, award ID). Group: CIG; related awards cannot cross model partitions.
- Decision proxy: recorded award date, day resolution. Not a pre-tender decision or an in-progress delivery assessment.
- Eligible: Phase 2 screened 2016–2023 completed awards (169,592 on user's verified run), plus observed publication date not after award and actual completion strictly after award. Cohort is conditional on eventual documented completion; does not include open/unknown contracts.
- Binary label: actual recorded completion date after recorded contractual deadline. Equality is 0. The original awarded/planned deadline is not verified, so this is a **retrospective recorded-deadline target, not valid original-contract delay probability**.
- Secondary regression: nonnegative days beyond recorded deadline; additionally days from award to actual recorded completion, conditional on same cohort. Regression prediction is not the probability. A fixed numeric delay threshold is not a business risk band.
- Horizon: until observed completion within the retrospective source window. No fixed award-to-deadline prospective horizon can be validated for this label; contractual commitment model blocked.
- Outcome availability proxy: recorded actual completion day, not confirmed report/publication timestamp. Train/validation partitions require observed completion before the next boundary.
- Exclude null/sentinel dates, chronology anomalies, future date/out-of-window and missing unique relational matches from the Phase 2 screen. Do not interpret unknown completion as on-time. Do not use deadline, start/end, extension, testing, modification, suspension, economic or later contract activity as predictors.
- The selected public tender and award fields appear to describe publication/award context; static extracts cannot guarantee field version availability. Supplier linkage uses a unique nonmissing economic operator per award, not a verified lead supplier. Therefore all ITH features remain **experimental**, including prior-award counts based on recorded award dates. Prior ITH outcome counts are not supplied, because observation timestamps are unknown.
- Contract amounts are positive finite values in source units; no currency conversion or equivalence to BPI amounts implied. Other source strings are treated as categorical; no target encoding, imputation or scaling fitted before splitting.

### ITH feature contract (13)

| Field | Type | Availability / handling |
|---|---|---|
| cpv_division | Category | Published tender classification; missing null |
| contract_type | Category | Source contract type |
| procedure_code | Category | Source contractor-selection procedure code |
| sector | Category | Source sector |
| lot_amount_source_units | Numeric | Positive finite tender lot value; source units |
| award_amount_source_units | Numeric | Positive finite award value; source units |
| award_year | Numeric | Recorded award year |
| award_month | Numeric | Recorded award month |
| publication_to_award_days | Numeric | Award date minus earlier/equal publication date |
| lot_count | Numeric | Nonnegative finite number from lot count field |
| supplier_prior_awards | Numeric | Earlier calendar-day award observations, excluding current tender |
| supplier_prior_same_cpv_awards | Numeric | Earlier same-CPV award observations, excluding current tender; unknown CPV conservatively bucketed separately |
| supplier_identified | Numeric | One nonmissing unique operator per award (0/1), not supplier quality |

## Target 2: BPI item-level first recorded invoice resolution (experimental)

- Unit: one line item with its first unique recorded invoice receipt; group: purchase document, even where it has multiple items. Decision occurs when the first receipt event is recorded (in-progress only). We do not claim a pre-order predictor.
- Eligible decisions: calendar year 2018, unique creation strictly before unique first invoice receipt; supported 3-way invoice-before-GR, 3-way invoice-after-GR, 2-way workflows with matching documented flags. Require stable document/vendor/company from creation through decision and resolution. Exclude consignment, timestamp issues, prior or same-time explicit resolution/competing invoice/deletion events.
- Positive: first uniquely recorded subsequent explicit resolution is Cancel Invoice Receipt within 90 days.
- Negative: first uniquely recorded subsequent explicit resolution is Clear Invoice within 90 days.
- Exclude no resolution, after-window resolution, multiple/tied resolution rows, intervening repeated/subsequent invoice, subsequent-invoice cancellation, deletion or identity conflict at/before resolution. Exactly 90 days is included. Later cancellation after first clearance is a different outcome and is not counted for this target.
- Administrative audit cutoff: 2019-04-01 exclusive; 90-day resolution horizon for 2018 decisions. This is a deliberately conservative sensitivity choice (not a contractual standard or validated log censoring boundary).
- Target estimates cancellation **conditional on uniquely observed eligible first resolution within 90 days**. Selection depends on future observed resolution and can bias the cohort. It is not probability of cancellation for all invoices/POs. Both classes have explicit events, unlike treating absence of cancellation as a negative. There is no invoice-level monetary pairing. Do not call clearance payment confirmation or cancellation fraud.
- Outcome proxy: exact recorded first resolution timestamp.
- Receipt event snapshot provides context; only strictly earlier events contribute history/counters. Same calendar-day supplier outcomes and all same-document history are excluded. Supplier histories consist of earlier resolved item endpoints that satisfy the same sequence rules; no variable claiming actual amount, lateness or full-future case duration.
- Histories may use earlier recorded events from reserved suppliers operationally available before a decision; reserved suppliers are disjoint from fitted train/validation/standard test rows. Separate zero-history analysis is required in Phase 4.

### BPI feature contract (19)

| Field | Type | Availability / handling |
|---|---|---|
| workflow | Category | Supported matching workflow flag at receipt |
| spend_area | Category | Receipt event snapshot |
| sub_spend_area | Category | Receipt event snapshot |
| document_type | Category | Receipt event snapshot |
| item_type | Category | Receipt event snapshot |
| document_category | Category | Receipt event snapshot |
| gr_based_invoice | Category | Receipt matching flag |
| goods_receipt_required | Category | Receipt requirements flag |
| receipt_month | Numeric | Receipt calendar month |
| order_to_receipt_days | Numeric | Elapsed calendar days from creation to receipt |
| prior_goods_receipts | Numeric | Strictly before first invoice receipt |
| prior_goods_receipt_reversals | Numeric | Strictly before first invoice receipt |
| prior_price_changes | Numeric | Strictly before first invoice receipt |
| prior_quantity_changes | Numeric | Strictly before first invoice receipt |
| prior_payment_blocks_removed | Numeric | Strictly before first invoice receipt |
| supplier_prior_resolutions | Numeric | Selected explicit supplier outcomes on earlier calendar days, different documents |
| supplier_prior_cancellations | Numeric | Earlier selected outcomes that were cancellations |
| supplier_prior_cancel_rate | Numeric | Cancellations/resolutions; null when zero history |
| supplier_identified | Numeric | 1 for supported identifiable vendor, constant in eligible BPI cohort; can be dropped in Phase 4 |

## Deferred outcome assessment

- Cost overrun: ECONOMIC_FRAME has multiple component records, often no record-level date, no verified final paid total comparable in scope and unit to award. Count date/row coverage and event-type cardinality; no summing of repeated snapshots and no synthetic target.
- Modification and suspension: date-specific observed positive events after award through recorded completion are counted independently. Events before/after those boundaries are reported, not used as predictors. Reporting completeness is not established, so absent child rows cannot establish negatives.
- Quality failure: count testing rows, certificate date coverage and outcome-code cardinality. Do not assume presence of a testing row means failure; actual failed-acceptance meaning is unverified.
- No delivery due date in BPI and ITH contract completion is not shipment delivery. Pre-order assessment remains unvalidated.

## Freeze split policy before actual evaluation

| Dataset | Train decisions | Validation decisions | Standard test decisions | Outcome maturity |
|---|---|---|---|---|
| ITH | 2016–2019 | 2020–2021 | 2022–2023 | Completion event strictly before 2020-01-01 / 2022-01-01 / 2024-01-01 respectively |
| BPI | 2018 Jan–Jun | 2018 Jul–Sep | 2018 Oct–Dec | Explicit first resolution strictly before 2018-07-01 / 2018-10-01 / 2019-04-01 respectively |

- Fixed, not randomly shuffled. If a candidate group spans decision boundaries, exclude the entire included-candidate group. If a label matures on/after the partition cutoff, exclude it. Both policies can change cohort composition; report counts and rates.
- Reserve about 12.5% of hashed supplier keys deterministically (first SHA-256 hex digit 0 or 1). A candidate group with any reserved supplier is excluded from train and validation. In test, only reserved-supplier rows of such groups enter the separate `test_unseen_supplier`; the nonreserved rows of mixed groups are excluded. No reserved supplier overlaps train/validation/standard test. Distinct group disjointness is asserted. This is unseen **to fitted model**, not necessarily first-time supplier; evaluate history-zero subset separately during Phase 4. Unknown ITH supplier cannot be designated unseen.
- No raw identifiers in outputs. Hashed local keys are metadata only, not anonymous public data. No raw or hashed ID, timestamps, split tags, post-decision outcomes, event sequence labels or source dataset ID in feature allowlist.
- Missing values are left explicit. No imputation, scaling, encoding, resampling, class weights or learned preprocessing before split; Phase 4 fit only on train. No accuracy claim until actual class support, validation and untouched test evaluation; report class support for each split.
- Split outcome and supplier time checks are relative to recorded dates; ITH actual data recording delay is unverified. Near-boundary long outcomes may be selectively excluded. Do not choose cutoffs after inspecting test performance.

## Windows execution

Extract `Procurement_Phase3_Update.zip` into existing project root. Keep Conda environment procurement-risk, raw/processed dataset directories and original code. No dependency or dataset downloads.

```powershell
conda activate procurement-risk
$DataRoot = Join-Path $env:LOCALAPPDATA "PRP-data"
python -m pytest -q
python -m src.model_data --root "$DataRoot" --eligibility-run f4bcc46cf60e --memory-gb 3 --threads 2
```

Expected: 54 development tests. Full development suite passed (54 tests); the five new tests passed without warnings. Existing Phase 1 tests emitted scikit-learn joblib configuration-propagation warnings; no test failed. The command reads the completed Phase 2 eligibility report and checks both source report SHA-256 fingerprints; reads Parquet only and creates a new directory in data/processed/model_data. Output:
- ith_experimental.parquet (ITH independent retrospective target table).
- bpi_experimental.parquet (BPI independent conditional first-resolution target table).
- phase3_report.json (aggregate screening, partition counts and class support, feature allowlists, missingness, source and output checksums, secondary target status; completion marker).

Do not train from a directory lacking phase3_report.json. Keep Parquet private on the local disk; only share phase3_report.json. Actual candidate counts and class support are pending Windows execution. Real-data model training is Phase 4 and must wait for the Phase 3 report review.

## Privacy, limitations, and versioning

This overlay adds a separate module and fixtures, does not replace original application, data pipeline or model artifact. It does not write the raw or staged source files. DuckDB memory settings constrain query processing, not total system RAM. Disk spills may be used. No cloud processing of procurement rows without separate authorization. Real-dataset observations are not yet verified for this new pipeline on Windows. Fixture tests prove specific implemented logic, not full historical source completeness or model effectiveness.

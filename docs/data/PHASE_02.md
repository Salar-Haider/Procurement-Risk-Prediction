# Phase 2 — acquisition and profiling (checkpoint 1)

## Current status
- Phase 1: user confirmed Windows setup works on 21 Dec 2026 (Pakistan time). All new commands use Windows PowerShell and Conda environment procurement-risk.
- BPI: official full CSV acquired, checked against the publisher's published counts, strictly read and independently counted, converted to Parquet, and profiled. 37 total tests pass (28 original + 9 new) in Linux Python 3.12.
- ITH: official release metadata and file MD5 values verified from Zenodo's indexed record; DataCite rights metadata for both records confirms CC BY 4.0. The execution environment returned HTTP 403 for both the ITH record API and direct file downloads. No ITH rows, field types, joins or outcome counts have been verified. Run acquisition on Windows. Fixture tested the ingestion path only; actual source may require schema or encoding adjustments.
- All six Phase 2 roadmap tasks stay open until the full two-source evidence is available, including the outcome and join audit. No real-data model has been trained.

## Source references and rights
1. Roberto Nai and Emilio Sulis (2024), ITH: An open database on Italian tenders 2016–2023, Zenodo, v1, DOI https://doi.org/10.5281/zenodo.12179651. Release https://zenodo.org/records/12179651. Metadata https://api.datacite.org/dois/10.5281/zenodo.12179651. Technical paper: Nai, Sulis & Meo, Scientific Data 11, 1452 (2024), https://doi.org/10.1038/s41597-024-04342-5.
2. Boudewijn F. van Dongen (2019), BPI Challenge 2019, 4TU.ResearchData, DOI https://doi.org/10.4121/uuid:d06aff4b-79f0-45e6-8ec8-e19730c248f1. Official CSV distribution https://icpmconference.org/2019/icpm-2019/contests-challenges/bpi-challenge-2019/ (archive https://icpmconference.org/wp-content/uploads/BPIChallenge2019CSV.zip). Metadata https://api.datacite.org/dois/10.4121/uuid:d06aff4b-79f0-45e6-8ec8-e19730c248f1.

Both DOI metadata records list Creative Commons Attribution 4.0 International; https://creativecommons.org/licenses/by/4.0/. This allows reuse and adaptation, including training and commercial reuse subject to the license conditions, appropriate attribution and indication of changes. No implied endorsement. Rights of third parties and privacy restrictions can still apply; do not publish row-level ITH personal identifiers or redistribute raw data. We distribute code and aggregate reports only. BPI source SHA-256 pinned from our successful official CSV download (not a publisher-supplied checksum). The ITH MD5 values are publisher-supplied and verified on local download. Report logs verification time and file modification time, not an invented retrieval date for manually downloaded files.

## Windows — run from existing project folder
Extract the update ZIP directly into the existing Phase 1 project folder, preserving data and .git. The archive overwrites only the baseline CI configuration and adds data pipeline code/tests/docs. No need to re-download Phase 1 or create another environment.

```powershell
conda activate procurement-risk
python -m pip install -r requirements-data.txt
python -m pip check
python -m pytest -q
```

Expected: 37 tests pass, assuming Phase 1 artifacts are present. If a baseline test fails because the synthetic model does not exist, run the original generation and training commands first.

Use a local non-synchronized data root to avoid automatically uploading large files to OneDrive. Reserve at least 12 GB free disk space for downloads, Parquet and temporary files. If you prefer a different drive, change only the data-root variable.

```powershell
$DataRoot = Join-Path $env:LOCALAPPDATA "PRP-data"
python -m src.data_pipeline bpi --root "$DataRoot" --memory-gb 3 --threads 2
```

Expected observed totals: 1,595,923 events, 251,734 items, 76,349 documents, 42 activities. Output is printed with the path. Completed report folders contain report.json plus local Parquet tables; a run failing before report.json is not completed. Each rerun creates a new output directory; verified raw files are reused.

Then run:
```powershell
python -m src.data_pipeline ith --root "$DataRoot" --memory-gb 3 --threads 2
```

If automatic ITH downloads return 403, 429 or timeout, visit https://zenodo.org/records/12179651 in your browser. Download exactly these selected files into "$DataRoot\data\raw\ith" (make the directory first). No need to download all 22 tables at this checkpoint:

- TENDER_NOTICE.csv
- AWARDS.csv
- ECONOMIC_OPERATOR.csv
- CONTRACT_START.csv
- CONTRACT_END.csv
- VARIANTS.csv
- SUSPENSIONS.csv
- TESTING.csv
- ECONOMIC_FRAME.csv
- ITH_db_catalogue.sql

Use this fallback only after confirming names match exactly, without suffixes like (1). Do not execute the SQL file; it is schema documentation. Resume with:
```powershell
python -m src.data_pipeline ith --root "$DataRoot" --offline --memory-gb 3 --threads 2
```

If any size or checksum check fails, stop and share the error; do not modify the raw source. Downloads use streamed blocks, verify existing files, and publish verified bytes without replacing existing raw files. On a filesystem where hard links are unsupported, download manually and use --offline.

Share the two aggregate report.json files (rename to bpi_report.json and ith_report.json if helpful) once completed. Never send raw ITH CSV, ITH Parquet or private records. For ITH join design, send ITH_db_catalogue.sql separately (schema text only). We will inspect the actual key layout before implementing joins, measure unmatched and duplicate relationships, then evaluate actual outcome coverage. Until then, ITH generic staging is not training-ready.

## BPI verified data dictionary
Original CSV headers and mapped names are stored in bpi_verified_profile.json and src/data_pipeline/pipeline.py. The pipeline retains leading zeros in IDs. Date parser is day-month-year with milliseconds. Windows-1252 0x96 en dashes were observed 242 times; strict streaming conversion to UTF-8 preserves the raw file. Header trimming is handled explicitly. A separate Python CSV reader reconciles logical records (including quoted commas/newlines) before DuckDB ingest. Malformed records hard-fail.

| Field group | Meaning |
|---|---|
| event_id, case_id, purchase_document, item_id | Source event, line item, purchase document and item identifiers; no event ID or case ID missing. For grouping only. |
| company, vendor, source_system | Anonymized organization/system identifiers; do not use raw ID as a leakage shortcut. |
| document_type, document_category, item_type, spend_area, sub_spend_area, spend_classification | Document and spend classifications. |
| workflow, gr_based_invoice, goods_receipt_required | Workflow and flags govern whether receipt is required and whether invoice can precede it. |
| activity | Recorded activity; cancellations are explicit observations. |
| cumulative_anonymized_eur, cumulative_anonymized_eur_value | Anonymized cumulative net worth. Not actual paid or invoice amount. |
| timestamp_raw, event_timestamp | Original timestamp text and parsed timestamp; no reliable promised-delivery date. |
| first_event, last_event, created_at, first_gr, first_ir, first_clear | Timeline summary derived from observed events, not promised dates. |
| goods_receipts, invoice_receipts, clear_invoices, cancelled_invoices, cancelled_goods_receipts, item_deletions | Outcome/audit counts computed from the full log; never use as pre-order features. |

Removed from derived Parquet: vendor name, human/batch user fields. Raw archive preserved locally. Document aggregation sums counts, not monetary amounts.

## Verified BPI results
See bpi_verified_profile.json for actual aggregate statistics, source SHA, missingness, cohorts and workflow audit. The original source's three published totals reconcile exactly with independent CSV, event, item and document counts. No duplicate event IDs and no unparsable timestamps. 318 events before 2018 in 264 items require review (earliest in 1948); source events extend to 2020-04-09. 3,289 items have varying/missing case attributes. Cohorts use creation-event attributes to avoid arbitrary future values; later variation is retained as an audit flag. 51,866 items have events before item creation, often legitimate requisition events; this is not proof of impossible order. 0 observed first GR/invoice/clear before item creation. 6,893 items have an explicit invoice cancellation, 2,470 goods receipt reversals, 8,839 item deletions. 28,086 items with an invoice receipt have no observed clear. Missing clear is not proven nonpayment, and repeat receipts may be legitimate. The four workflows are audited separately. True eligible prediction populations and outcome windows require Phase 3 decisions and more audit; no contractual lateness or quality failure inferred.

## Pending work
- Get ITH source files and SQL schema, verify hashes and exact source counts, inspect missingness, dates, currency, identifiers and CPV categories; join using documented keys and one-to-many aggregates. Keep personal fields local; remove unneeded identifiers from later joins. ITH preliminary stage profiles nine selected tables with strict width checks; additional tables may be needed based on actual coverage.
- BPI: explicitly validate invoice and receipt matching rules with amounts semantics; matching ambiguity cannot be resolved merely by earliest timestamp. Review censored observations, chronology and target-definition counts by cohort. A missing endpoint is not a negative or adverse label.
- Publish final two-source data dictionary, join audit and eligible-example counts with caveats. Only then mark Phase 2 complete and begin Phase 3.

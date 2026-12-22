# Phase 2 checkpoint 2: ITH CSV format and relational audit

## Evidence

- User's Windows download reached profiling after all nine selected CSVs and the catalogue had downloaded and passed checksum verification.
- Previously, comma-only parsing misread TENDER_NOTICE as one column. The actual CSV header was not supplied, so the precise delimiter on the user's machine is not assumed.
- Uploaded official SQL catalogue MD5: 01f324f7780d951a8d9dd7360009a8cc (matches registered release).
- The catalogue is parsed as text only, never executed. It contains table renames to the published English file names. Headers are matched case-insensitively to the actual catalogue columns. Supported delimiters are semicolon, comma, tab and pipe; a unique matching header is required.
- Full logical-record width check and strict DuckDB ingest still reject malformed records. Only UTF-8/UTF-8 BOM is accepted for ITH at this checkpoint, and no records are silently dropped.
- Test evidence: 46 total tests passed (28 Phase 1 + 18 pipeline tests). A separate integration test used the exact uploaded SQL catalogue with fictional nine-table CSV rows and verified the complete audit. Real ITH CSV data is not accessible in the development environment, so the Windows run is still required.

## Main schema relationships

| Table | Columns | Key |
|---|---:|---|
| TENDER_NOTICE | 31 | cig |
| AWARDS | 18 | cig, id_aggiudicazione |
| ECONOMIC_OPERATOR | 6 | cig, id_aggiudicazione, codice_fiscale |
| CONTRACT_START | 10 | cig, id_aggiudicazione |
| CONTRACT_END | 9 | cig, id_aggiudicazione |
| VARIANTS | 6 | cig, id_aggiudicazione, id_variante, cod_motivo_variante, data_approvazione_variante |
| SUSPENSIONS | 5 | cig, id_aggiudicazione, data_sospensione, descrizione_motivo |
| TESTING | 9 | cig, id_aggiudicazione |
| ECONOMIC_FRAME | 12 | cig, id_aggiudicazione, descrizione_evento, dettaglio_evento |

The audit uses the compound award key; each one-to-many child is grouped before joining. Missing and orphan keys, duplicate key groups, and duplicate-parent exposure are counted. Duplicate award keys are excluded from the unique-award audit; duplicate start/end keys contribute no dates. Exact nonmissing key strings are retained. The audit compares recorded contractual deadline to actual completion as descriptive coverage, not a validated label. Date and amount parse coverage and minima/maxima are included; no assumed final-spend definition. Missing outcomes are not negative labels.

## Windows resume

In the existing project folder, extract the fix archive. Then:

```powershell
conda activate procurement-risk
python -m pytest -q
$DataRoot = Join-Path $env:LOCALAPPDATA "PRP-data"
python -m src.data_pipeline ith --root "$DataRoot" --offline --memory-gb 3 --threads 2
```

The script re-verifies already downloaded bytes without a network request, identifies each table's delimiter, validates all records, converts to Parquet and generates an aggregate report, plus a local award-level audit Parquet. The raw files remain unchanged. Failed runs have no report.json. Upload only the aggregate report.json, not raw or derived row-level data. If schema or CSV parsing still fails, share the console error (redact any displayed source rows) and the CSV header only, not raw records.

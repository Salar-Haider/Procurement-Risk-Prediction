# Phase 02.6 — candidate feasibility screen

Both user Windows pipeline runs are verified: ITH `7c3c3bb59407` and BPI `c9d5802b7f39`. The BPI source archive and extracted CSV SHA-256 and all substantive report counts match the development run. Activity ties can appear in a different aggregate sort order. ITH and BPI remain separate populations.

## Install and run (Windows PowerShell)

Extract the overlay ZIP into the existing project folder, preserving its directory structure. No replacement of the pipeline, data files, dependencies or original model is needed. In the same Conda environment:

```powershell
conda activate procurement-risk
$DataRoot = Join-Path $env:LOCALAPPDATA "PRP-data"
python -m pytest -q
python -m src.data_pipeline.eligibility --root "$DataRoot" --ith-run 7c3c3bb59407 --bpi-run c9d5802b7f39 --memory-gb 3 --threads 2
```

Expected test count: 49. The audit prints its new `eligibility_report.json` path. Share only that aggregate report. It reads completed Parquet and report files, validates counts and creates a separate audit output directory below `data/processed/eligibility`. Nothing is downloaded again; neither original raw/staged data nor model artifacts are changed. If a run directory was removed, restore the completed run or explicitly provide the correct current run ID. The actual output counts are not known until the user's real-data audit is executed.

## Interpretation

- ITH: 2016–2023 conservative date-window sensitivity screen. One unambiguous tender and award with one start and one end record; valid award, actual start, recorded deadline and actual end within the window; chronology checks. Report first failed filter, screened candidate count, days after recorded deadline (>0, >30, >90), usable amount/operator coverage and observed other child rows, including by publication year and CPV.
- BPI: use recorded invoice cancellation events strictly after a unique item-creation timestamp. Exclude pre-2018/unparseable timestamps, varying case attributes and ambiguous before/at-creation outcomes. Retain normal pre-creation requisitions. Test 90/180/365-day observation windows against the last logged event, separately counting window-mature cases, observed cancellations, and cases without observed cancellation (with/without a later event). Report workflow/spend cohorts. This does not establish true negatives or continuous follow-up.
- The conservative ITH screen is not a representative training sample. A recorded contract deadline may have been revised. A source log end is not a verified censoring boundary for every BPI item. Modification/suspension/testing/economic rows are not confirmed class labels. Cost, quality, and original commitment-delay labels need semantic verification; they are not invented.
- No feature design, prediction horizon selection, threshold choice, training, or performance claims are made. These are Phase 2 feasibility counts; final target design and feature availability/event-time leakage audits are Phase 3.

## Verification

49 tests passed in a clean development run using the existing pinned DuckDB version. Three additional tests use fictional data and verify ITH missing/implausible dates, chronology, duplicate start, >30-day delay boundary; BPI exact window boundary, prior/tied cancellation, inconsistent attributes and maturity; invalid or missing run metadata. Real ITH/BPI Parquet audit execution remains to be performed on Windows.

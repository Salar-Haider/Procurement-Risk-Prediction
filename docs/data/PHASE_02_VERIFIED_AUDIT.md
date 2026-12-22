# Phase 2 — verified real-data feasibility audit
22 December 2026 · ITH Windows run 7c3c3bb59407 · BPI Windows run c9d5802b7f39 and verified development run

## Evidence and status
- The user's Windows offline ITH run completed under the configured 3 GB DuckDB memory limit and two threads. All nine CSV schemas matched the official catalogue, with semicolon delimiters; logical CSV counts reconcile with staged counts. No raw records were supplied to the assistant.
- ITH aggregate report SHA-256: `f38c0f618e719dd48390ba54d687be15956cfae3f12a437f0b6fc77baf088916`.
- ITH: Zenodo v1 DOI 10.5281/zenodo.12179651 (CC BY 4.0); selected files and catalogue were verified against published MD5. Source size includes all selected CSVs and catalogue.
- BPI Challenge 2019: DOI 10.4121/uuid:d06aff4b-79f0-45e6-8ec8-e19730c248f1 (CC BY 4.0); official CSV verified in the development environment and recorded in docs/data/bpi_verified_profile.json. The user completed Windows BPI run c9d5802b7f39; uploaded report matched development source/extracted checksums and substantive aggregate counts. Activity-count row ordering alone differs for tied frequencies.
- BPI Windows aggregate report SHA-256: `507db0e4fe0f2a3c0a588f95cac7acb02e8846ac02004ab2d8b2addde6d6234a`.
- Both populations remain independent: Italian public procurement contracts versus a private company's purchase-order workflow events. Training, performance, and generalizability have not been established.
- Original data retain personal or commercial identifiers locally; only aggregate evidence should be shared. No real-data model was trained.

## ITH — reconciliation and keys
| Table | Source rows | Missing full keys | Duplicate key groups | Excess duplicate rows |
|---|---:|---:|---:|---:|
| TENDER_NOTICE | 3,336,360 | 0 | 1 | 94 |
| AWARDS | 1,832,881 | 0 | 51 | 70 |
| ECONOMIC_OPERATOR | 2,228,649 | 24 | 14,510 | 43,525 |
| CONTRACT_START | 909,761 | 0 | 1 | 1 |
| CONTRACT_END | 556,274 | 0 | 0 | 0 |
| VARIANTS | 205,078 | 44,495 | 0 | 0 |
| SUSPENSIONS | 162,493 | 0 | 1,980 | 2,023 |
| TESTING | 312,480 | 0 | 0 | 0 |
| ECONOMIC_FRAME | 2,910,159 | 0 | 532 | 549 |

Total: **12,454,135 rows**; zero malformed CSV records; 2,953,767,862 source bytes.
Duplicate rows means excess rows beyond one per valid key, not every row participating in a duplicate group.

### Relationship audit
| Child → parent | Matched rows | Orphan rows | Child rows with duplicate parent key |
|---|---:|---:|---:|
| awards → tender_notice | 1,060,127 | 772,754 | 0 |
| economic_operator → awards | 2,227,861 | 788 | 65 |
| contract_start → awards | 907,692 | 2,069 | 31 |
| contract_end → awards | 554,950 | 1,324 | 18 |
| variants → awards | 204,614 | 464 | 15 |
| suspensions → awards | 162,409 | 84 | 21 |
| testing → awards | 312,051 | 429 | 0 |
| economic_frame → awards | 2,456,143 | 454,016 | 97 |

The award spine excludes every award key with multiple source rows (51 duplicated key groups, 121 total rows involved). Children are aggregated by compound award key before joining. A tender join uses exact CIG; duplicate tender keys supply no unique tender match. Missing child observations cannot be interpreted as absence of risk.

### Candidate outcome coverage (not training labels)
| Observable evidence | Unique awards |
|---|---:|
| Unambiguous award rows | 1,832,760 |
| Unique tender match | 1,060,010 |
| At least one operator row | 1,830,516 |
| One contract-start row | 907,659 |
| One contract-end row | 554,932 |
| Parsed recorded deadline | 798,002 |
| Parsed actual completion | 549,439 |
| Completion before start | 1,599 |
| Matched tender and comparable recorded dates | 252,429 |
| Completion after recorded deadline | 79,868 |
| Observed modification row | 138,767 |
| Observed suspension row | 90,920 |
| Observed testing row | 312,051 |
| Observed economic-frame row | 1,824,133 |
| Finite positive award amount | 1,827,921 |

Comparable date population: 252,429; after the recorded deadline: 79,868 (31.64%); on or before: 172,561. These are candidate observations, not confirmed late/on-time training examples. Only 13.77% of unique awards meet this initial date comparability screen.
The latest reported actual completion is 2050; the date minimum/maximum checks flag syntactically valid but implausible values. The extension-days field is empty (556,274/556,274). Do not assume zero extensions. Economic-frame dates are missing for 2,680,144/2,910,159 rows (92.096%). The award amount profile contains 357 negative values and a maximum of 78 billion in source units. Reject invalid values and investigate outliers; do not silently clip or convert them. Amount columns contain no explicit record-level currency field in the nine selected tables; confirm common units/currency before comparing across sources.

### Publication-year coverage
| Published year | Awards | Comparable dates | After recorded deadline |
|---|---:|---:|---:|
| 2016 | 133,262 | 37,597 | 12,059 |
| 2017 | 157,058 | 44,305 | 14,375 |
| 2018 | 167,153 | 50,798 | 16,586 |
| 2019 | 147,427 | 42,438 | 15,449 |
| 2020 | 155,905 | 36,202 | 11,069 |
| 2021 | 137,626 | 23,488 | 7,198 |
| 2022 | 152,463 | 17,295 | 3,122 |
| 2023 | 9,116 | 306 | 10 |
| Unknown | 772,750 | 0 | 0 |

2023 has only 306 comparable date observations; recency/completion coverage differs sharply by cohort. Do not assume comparable follow-up or use random splits.

### CPV division coverage — largest comparable cohorts
| CPV code | Awards | Comparable dates | After recorded deadline |
|---|---:|---:|---:|
| 45 | 242,974 | 94,513 | 50,263 |
| 33 | 301,786 | 47,325 | 6,487 |
| 90 | 44,153 | 11,265 | 2,298 |
| 50 | 41,899 | 8,821 | 2,108 |
| 85 | 32,491 | 7,932 | 995 |
| 79 | 38,601 | 7,683 | 1,152 |
| 72 | 31,514 | 6,477 | 1,152 |
| 34 | 28,983 | 5,931 | 1,800 |
| 71 | 51,560 | 5,645 | 2,161 |
| 30 | 19,713 | 5,530 | 1,048 |
| 09 | 21,014 | 5,149 | 610 |
| 65 | 11,271 | 3,485 | 377 |

The code-level coverage is suitable for initial feasibility review; detailed business-sector mapping and subgroup acceptance criteria belong to target design. The full aggregate run report retains all 361 year/CPV cohorts.

## ITH data dictionary (model-relevant groups)
| Source table | Fields | Meaning and handling |
|---|---|---|
| TENDER_NOTICE | cig, anno_pubblicazione, data_pubblicazione, cod_cpv, settore, oggetto_principale_contratto | Contract/tender identifier, publication timing, classification and sector; use only values known at prediction time. |
| TENDER_NOTICE | importo_lotto, importo_complessivo_gara, tipo_scelta_contraente | Lot/tender amounts and procedure; confirm meaning and unit; not interchangeable with award/final amounts. |
| AWARDS | cig, id_aggiudicazione, data_aggiudicazione_definitiva, importo_aggiudicazione, numero_offerte_ammesse, numero_offerte_escluse, ribasso_aggiudicazione | Compound key, award date/amount and competition fields; check timestamp availability and semantics. |
| ECONOMIC_OPERATOR | cig, id_aggiudicazione, codice_fiscale, tipo_soggetto, ruolo | Supplier/operator linkage, type and role; preserve local IDs for grouping only, no names/tax IDs in model features. Role missing in 84.356% of source rows. |
| CONTRACT_START | data_stipula_contratto, data_termine_contrattuale, data_inizio_effettiva | Signature, recorded deadline and recorded actual start; original revision history unverified. |
| CONTRACT_END | data_effettiva_ultimazione, data_conclusione_anticipata, cod_motivo_risoluzione, giorni_proroga | Completion, early closure/termination information and nominal extension days; extension field entirely missing. |
| VARIANTS | id_variante, data_approvazione_variante, cod_motivo_variante | Modification ID, approval date and reason; post-decision outcomes, not pre-decision features. |
| SUSPENSIONS | data_sospensione, data_ripresa, descrizione_motivo | Suspension/resumption and reason; distinguish event absence from missing reporting. |
| TESTING | esito_collaudo, data_cert_collaudo, data_regolare_esec | Acceptance/testing status and dates; validate code semantics before labeling failed quality. |
| ECONOMIC_FRAME | descrizione_evento, dettaglio_evento, data, importo_lavori, importo_servizi, importo_forniture, importo_progettazione, importo_sicurezza, somme_a_disposizione | Several snapshot/component amounts; neither sum all snapshots nor assume these are final actual spend. |

The observed source report includes full column profiles and date/amount ranges; the dictionary above focuses on modeling relevance, not all raw fields.

## BPI — verified event and line-item population
- 1,595,923 events, 251,734 line items, 76,349 purchase documents, 42 activity types; zero malformed records, duplicate event IDs or unparseable timestamps.
- 3,289 items have varying case attributes; 264 have pre-2018 events; 51,866 include pre-creation events, which can be legitimate requisitions.
- 12,678 multiple-receipt cases; 9,644 multiple-invoice cases. Repeats do not establish errors.
| Workflow | Items | First invoice before first GR | Invoice with no observed GR |
|---|---:|---:|---:|
| 3-way match, invoice before GR | 221,010 | 16,356 | 322 |
| 3-way match, invoice after GR | 15,182 | 0 | 0 |
| Consignment | 14,498 | 0 | 0 |
| 2-way match | 1,044 | 0 | 687 |

A two-way match does not require goods receipt; a three-way workflow allowing invoice before receipt must not be flagged merely for that order. Consignment is distinct. Exact invoice-to-receipt monetary pairing is unsupported by the anonymized cumulative event value and lack of verified line-level correspondence. This is a source limitation, not a completed monetary reconciliation.
| Candidate event outcome | Observed affected items |
|---|---:|
| Explicit invoice cancellation | 6,893 |
| Goods receipt reversal | 2,470 |
| Item deletion | 8,839 |
| Invoice receipt with no observed clear | 28,086 |

BPI model-relevant dictionary: case_id/purchase_document/item_id for grouping; company/vendor identifiers anonymized; workflow, gr_based_invoice, goods_receipt_required, spend_area and document/item categories for context; activity/event_timestamp for event chronology; cumulative_anonymized_eur for source-specific magnitude only, never actual payment or invoice amounts. Vendor names and resource/user identifiers are excluded from the derived event table. No contractual delivery due date is provided.

## Decision and remaining gate
- Verified data acquisition, count reconciliation, profiling and duplicate-safe ITH join design are complete. Workflow-level BPI timelines and indicative exception counts are verified; exact monetary pairing cannot responsibly be done with the supplied data.
- First target recommendation: investigate ITH contract-completion delay. Use the 252,429 comparable observations as an upper-level feasibility population, not a training count. Public construction, medical and other divisions are represented; validated dates, original deadline semantics, prediction-time availability and chronological maturity can reduce the population.
- Second candidate: BPI invoice cancellation/rework at order-item creation or another explicitly chosen decision time. Do not derive shipment delivery lateness from event timestamps.
- Cost overrun and quality models require validated comparable final costs and explicit failed acceptance outcome codes, respectively. Modifications and suspensions require mature, reliable reporting before negative labels can be specified.
- Phase 02.6 remains open for final eligible/adverse counts after outcome-specific checks. Retain preliminary counts above. Final task definitions, decision times, horizon, censoring, temporal availability and held-out split design are Phase 03 work. No model training should begin before these checks.
- The user completed both Windows runs. Do not rerun either ingestion. Apply the Phase 2.6 overlay and run the read-only candidate feasibility screen described in docs/data/PHASE_02_ELIGIBILITY.md.

## Source attribution
- Roberto Nai and Emilio Sulis, ITH: An open database on Italian tenders 2016–2023, Zenodo v1 (2024), https://doi.org/10.5281/zenodo.12179651.
- Boudewijn F. van Dongen, BPI Challenge 2019, 4TU.ResearchData (2019), https://doi.org/10.4121/uuid:d06aff4b-79f0-45e6-8ec8-e19730c248f1.
- Metadata records identify CC BY 4.0. Code and aggregate analysis are derived work; raw data and identifying information are not redistributed.

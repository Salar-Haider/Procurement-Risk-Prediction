"""ITH exploratory award-time recorded-overrun and completion-duration task."""
from pathlib import Path

from src.data_pipeline.eligibility import ith_screen
from src.data_pipeline.ith_audit import literal, one, many, date_expr, valid_key
from .common import ITH_FEATURES, clean_cat, positive_number, prior_counts, write_splits


def build_ith(conn, path: Path, source: dict, expected: dict, out: Path) -> dict:
    screen = ith_screen(conn,path,source)
    if screen["candidate_observations"] != expected["candidate_observations"]:
        raise ValueError("ITH screen differs from verified eligibility report")
    conn.execute(f"CREATE VIEW ith_tenders AS SELECT * FROM read_parquet({literal(path/'tender_notice.parquet')})")
    conn.execute(f"CREATE VIEW ith_operators AS SELECT * FROM read_parquet({literal(path/'economic_operator.parquet')})")
    supplier = clean_cat("codice_fiscale")
    # A single distinct, nonmissing operator is a linkage proxy, not a rank or verified lead contractor.
    conn.execute(f"""CREATE TEMP TABLE ith_suppliers AS
        SELECT cig,id_aggiudicazione,
        CASE WHEN count(DISTINCT {supplier})=1 AND count(*) FILTER(WHERE {supplier} IS NULL)=0
          THEN sha256('ith-supplier:'||min({supplier})) END AS supplier_key
        FROM ith_operators WHERE {valid_key(('cig','id_aggiudicazione'))}
        GROUP BY cig,id_aggiudicazione""")
    conn.execute(f"""CREATE TEMP TABLE ith_tender_features AS
        SELECT cig, max({date_expr('data_pubblicazione')}) AS published_at,
         max({clean_cat('oggetto_principale_contratto')}) AS contract_type,
         max({clean_cat('cod_tipo_scelta_contraente')}) AS procedure_code,
         max({clean_cat('settore')}) AS sector,
         max({positive_number('importo_lotto')}) AS lot_amount_source_units,
         max({positive_number('n_lotti_componenti',True)}) AS lot_count
        FROM ith_tenders WHERE {valid_key(('cig',))} GROUP BY cig HAVING count(*)=1""")
    conn.execute("""CREATE TEMP TABLE ith_awards_features AS
        SELECT sha256('ith-award:'||to_json(struct_pack(cig:=s.cig, award:=s.id_aggiudicazione))) AS row_key,
           sha256('ith-cig:'||s.cig) AS group_key, o.supplier_key,
           coalesce(s.cpv_division,'__UNKNOWN_CPV__') AS category_key,
           s.cpv_division, s.award_date::TIMESTAMP AS decision_at,
           s.actual_end::TIMESTAMP AS label_at, s.screen_stage,
           t.published_at,t.contract_type,t.procedure_code,t.sector,t.lot_amount_source_units,t.lot_count,
           CASE WHEN isfinite(s.award_amount) AND s.award_amount>0 THEN s.award_amount END AS award_amount_source_units,
           year(s.award_date) AS award_year,month(s.award_date) AS award_month,
           date_diff('day',t.published_at,s.award_date) AS publication_to_award_days,
           (s.actual_end>s.recorded_deadline)::INTEGER AS target_recorded_deadline_overrun,
           greatest(0,date_diff('day',s.recorded_deadline,s.actual_end)) AS target_recorded_overrun_days,
           date_diff('day',s.award_date,s.actual_end) AS target_award_to_completion_days
        FROM ith_screen s LEFT JOIN ith_suppliers o USING(cig,id_aggiudicazione)
        LEFT JOIN ith_tender_features t USING(cig)""")
    # Use only observed prior award dates; past outcome availability is not proven
    # in the static public snapshot, so no ITH outcome-based history is emitted.
    conn.execute("""CREATE TEMP TABLE ith_history AS
        SELECT supplier_key,group_key,category_key,decision_at AS history_at,1 AS history_count,0 AS history_positive
        FROM ith_awards_features
        WHERE decision_at>=TIMESTAMP '2016-01-01' AND decision_at<TIMESTAMP '2024-01-01'
          AND published_at IS NOT NULL AND published_at<=decision_at::DATE""")
    conn.execute("""CREATE TEMP TABLE ith_decisions AS
        SELECT * FROM ith_awards_features WHERE screen_stage='07_screen_pass'
          AND published_at IS NOT NULL AND published_at<=decision_at::DATE
          AND label_at>decision_at""")
    eligible = one(conn,"SELECT count(*) AS n FROM ith_decisions")["n"]
    exclusions = many(conn,"""SELECT CASE WHEN published_at IS NULL THEN 'missing_publication_date'
        WHEN published_at>decision_at::DATE THEN 'publication_after_award'
        WHEN label_at<=decision_at THEN 'completion_not_after_award' ELSE 'eligible' END AS stage,
        count(*) AS n FROM ith_awards_features WHERE screen_stage='07_screen_pass' GROUP BY 1 ORDER BY 1""")
    if sum(c["n"] for c in exclusions)!=screen["candidate_observations"]["candidate_awards"]:
        raise ValueError("ITH Phase 3 screening mismatch")
    prior_counts(conn,"ith_decisions","ith_history","ith_prior")
    prior_counts(conn,"ith_decisions","ith_history","ith_prior_cpv",category=True)
    conn.execute("""CREATE TEMP TABLE ith_experimental AS
       SELECT d.*,a.prior_count AS supplier_prior_awards,
        b.prior_count AS supplier_prior_same_cpv_awards,
        (d.supplier_key IS NOT NULL)::INTEGER AS supplier_identified
       FROM ith_decisions d JOIN ith_prior a USING(row_key) JOIN ith_prior_cpv b USING(row_key)""")
    result=write_splits(conn,"ith_experimental",out,ITH_FEATURES,
          ("target_recorded_deadline_overrun","target_recorded_overrun_days","target_award_to_completion_days"),
          "2020-01-01","2022-01-01","2024-01-01")
    return {"status":"experimental - not a validated contractual deadline or shipment risk",
            "phase2_screened":screen["candidate_observations"]["candidate_awards"],
            "extra_eligibility":exclusions,"before_partition_rows":eligible,
            "target_contract":{"prediction_time":"recorded award date, day precision",
                 "primary_binary":"actual completion after recorded deadline (retroactive proxy only)",
                 "severity":"nonnegative elapsed days beyond recorded deadline",
                 "alternative_duration":"award to recorded completion days (conditional on observed completion)",
                 "outcome_known_proxy":"recorded actual completion day; reporting delay not known"},
            "split":result,
            "limitations":["No historical revisions of original contract deadline are supplied; target may incorporate revisions.",
                 "Award/tender attributes are latest released snapshots rather than event-versioned observations.",
                 "Prior awarded-contract counts use event dates as proxies and same tender is excluded; no prior ITH outcome-based history without verified reporting availability.",
                 "Completion-only selection and partition label maturity exclude unknown and late-reported cases; not a representative risk estimate.",
                 "Amounts are source-specific units; do not combine with BPI or convert without verified currency. Raw identifiers are excluded from features."]}


def assess_secondary(conn, path: Path) -> dict:
    """Evidence coverage only; no arbitrary cost/quality/negative labels."""
    result={}
    for table,datecol in (("variants","data_approvazione_variante"),("suspensions","data_sospensione"),
                          ("economic_frame","data"),("testing","data_cert_collaudo")):
        conn.execute(f"CREATE VIEW sec_{table} AS SELECT * FROM read_parquet({literal(path/(table+'.parquet'))})")
        date=date_expr("c."+datecol if datecol!="data" else 'c."data"')
        result[table]=one(conn,f"""WITH event_groups AS (
            SELECT a.cig,a.id_aggiudicazione,count(*) AS rows,
              count(*) FILTER(WHERE {date} IS NOT NULL) AS dated,
              count(*) FILTER(WHERE {date}>a.award_date AND {date}<=a.actual_end) AS during_contract,
              count(*) FILTER(WHERE {date}<=a.award_date) AS at_or_before_award,
              count(*) FILTER(WHERE {date}>a.actual_end) AS after_completion
            FROM ith_screen a JOIN sec_{table} c USING(cig,id_aggiudicazione)
            WHERE a.screen_stage='07_screen_pass' GROUP BY a.cig,a.id_aggiudicazione)
            SELECT count(*) AS awards_with_rows, count(*) FILTER(WHERE dated>0) AS with_parseable_date,
              count(*) FILTER(WHERE during_contract>0) AS with_event_after_award_through_completion,
              count(*) FILTER(WHERE at_or_before_award>0) AS with_event_at_or_before_award,
              count(*) FILTER(WHERE after_completion>0) AS with_event_after_completion,
              count(*) FILTER(WHERE rows>1) AS multiple_rows FROM event_groups""")
    # Controlled field cardinality only. Never return raw category strings from
    # unverified source fields, nor infer failure/actual-spend code semantics.
    result["economic_frame"]["event_type_cardinality"]=one(conn,
        "SELECT count(DISTINCT descrizione_evento) AS n FROM sec_economic_frame")["n"]
    result["testing"]["outcome_cardinality"]=one(conn,
        "SELECT count(DISTINCT esito_collaudo) AS n FROM sec_testing")["n"]
    result["decisions"]={
        "cost_overrun":"blocked: comparable same-scope final spend, snapshot type, dates and monetary unit not established",
        "modification":"dated positive events observable; absence/reporting coverage and revisions not verified; no binary negative label",
        "suspension":"dated positive events observable; absence/reporting coverage not verified; no binary negative label",
        "quality_failure":"blocked: positive/negative acceptance status vocabulary and reporting completeness not established",
        "shipment_delivery_delay":"not supported by either release; contract completion and invoice events are different outcomes"}
    return result

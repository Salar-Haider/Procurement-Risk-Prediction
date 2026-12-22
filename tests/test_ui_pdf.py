"""Phase 8 PDF rendering contracts with synthetic text; no real model needed."""
from datetime import date, datetime, timezone
from types import SimpleNamespace
from src.procurement_ui.pdf import assessment_pdf

def test_pdf_long_inputs_and_withheld_result():
    result={"status":"insufficient_evidence","conditional_after30_probability":None,"conditional_receipt_duration":None,
            "conditional_definition":"Conditional on qualifying first ERP receipt within 90 days.",
            "support":{"issues":["Missing context: "+"A"*256],"interpretation":"Provisional support check, not model confidence.","training_context_rows":0},
            "probability_explanation":None,
            "recommendations":[{"rule_id":"R01","action":"Review evidence & source <document>","rationale":"A long verified reference: "+"Z"*1024}],
            "input":{"workflow":"<source> & verified "+"W"*230,"prior_orders":0,"prior_receipts_90":0,"prior_mean_days_90":None},
            "unavailable":{"quality":"Not validated"},"limitations":["Research only."]}
    row=SimpleNamespace(result=result,id="synthetic-test",created_at=datetime.now(timezone.utc),model_version_id="a"*64,
                        input_snapshot={"source_attested":True,"history_cutoff_date":"2020-01-01"})
    order=SimpleNamespace(reference="REF-"+"X"*96,decision_date=date(2020,1,1))
    supplier=SimpleNamespace(name="Example <supplier> & "+"Y"*150)
    payload=assessment_pdf(row,order,supplier)
    assert payload.startswith(b"%PDF-") and b"%%EOF" in payload and len(payload)>10000

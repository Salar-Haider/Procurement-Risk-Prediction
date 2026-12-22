import json
import pytest
import httpx
from src.procurement_language.cases import CASES, CUTOFF, VERBOSE, PROFILE
from src.procurement_language.client import Ollama, Reply
from src.procurement_language.extraction import draft, EvidencePlan, source_clauses, EVIDENCE_PROTOCOL
from src.procurement_language.benchmark import check
from src.procurement_language.report import report, ReportPlan
from src.receipt_intelligence.policy import CONDITION, UNAVAILABLE, LIMITATIONS

@pytest.mark.parametrize("name,prompt,expected,valid,conflict",CASES,ids=[x[0] for x in CASES])
def test_known_answer(name,prompt,expected,valid,conflict):
    r=draft(prompt,CUTOFF)
    assert check(r,expected,valid,conflict)==(12,0,True)
    assert r["source_attested"] is False and not r["assessment_created"]

class Fake:
    def __init__(self,value,status="ok"): self.value=value;self.status=status
    def ask(self,*_): return Reply(self.status,self.value)

def evidence(*rows):
    return EvidencePlan.model_validate({"evidence":[{"field":k,"source_id":i} for k,i in rows]})

def test_verified_verbose_evidence():
    p,w=VERBOSE
    f=Fake(evidence(("prior_orders",1),("workflow",2)))
    r=draft(p,CUTOFF,f)
    assert check(r,w,False,False)==(12,0,True)
    assert r["evidence_protocol"]==EVIDENCE_PROTOCOL
    assert any(e["source"]=="ollama_evidence" and e["quote"]==source_clauses(p)[1]
               for e in r["fields"]["prior_orders"]["evidence"])


def test_reject_invented_swapped_truncated_evidence_and_preserve_conflict():
    r=draft("prior orders: 45; prior orders: 55; prior receipts 90: 40",CUTOFF,Fake(evidence(
        ("prior_orders",3),("workflow",64),("prior_orders",1))))
    assert r["fields"]["prior_orders"]["status"]=="ambiguous"
    assert r["fields"]["workflow"]["status"]=="missing"
    assert r["rejected_evidence_count"]==2
    assert r["evidence_rejection_reasons"]=={"unknown_source":1,"unsupported_source_field":1}
    r=draft("prior orders documented in the ERP as 45-50",CUTOFF,Fake(evidence(("prior_orders",1))))
    assert r["fields"]["prior_orders"]["status"]=="invalid"


def test_source_references_preserve_literals_and_cannot_invent_values():
    narrative='prior orders: 1,234; spend area: "Office; Supplies"; after 30 rate: 0.35'
    sources=source_clauses(narrative)
    assert sources=={1:"prior orders: 1,234",2:'spend area: "Office; Supplies"',3:"after 30 rate: 0.35"}
    r=draft(narrative,CUTOFF,Fake(evidence(("prior_orders",1),("spend_area",2),("prior_late30_rate_90",3))))
    assert r["fields"]["prior_orders"]["value"]==1234
    assert r["fields"]["spend_area"]["value"]=="Office; Supplies"
    assert r["fields"]["prior_late30_rate_90"]["value"]==.35
    for k in ("prior_orders","spend_area","prior_late30_rate_90"):
        assert any(e["source"]=="ollama_evidence" for e in r["fields"][k]["evidence"])
    with pytest.raises(ValueError): EvidencePlan.model_validate({"evidence":[{"field":"prior_orders","source_id":1,"literal":"999"}]})
    with pytest.raises(ValueError): EvidencePlan.model_validate({"evidence":[{"field":"prior_orders","source_id":True}]})


def test_full_source_classification_covers_all_fields():
    from src.procurement_language.cases import FULL
    hands=tuple((field,i) for i,field in enumerate(PROFILE,1))
    r=draft(FULL,CUTOFF,Fake(evidence(*hands,("history_cutoff_date",13))))
    assert r["profile"]==PROFILE and r["review_complete"]
    assert all(any(e["source"]=="ollama_evidence" for e in r["fields"][k]["evidence"]) for k in PROFILE)
    assert r["rejected_evidence_count"]==0


@pytest.mark.parametrize("narrative",[
    "prior orders: 40\n-50",
    "prior orders documented in the ERP as 40\n-50",
    "prior orders documented in the ERP as 40 or 50",
    "prior orders documented in the ERP as 40 USD",
],ids=["direct-range","verbose-newline-range","verbose-alternative","verbose-currency"])
def test_reference_cannot_rescue_invalid_ranges_or_currency(narrative):
    r=draft(narrative,CUTOFF,Fake(evidence(("prior_orders",1))))
    assert r["fields"]["prior_orders"]["status"]=="invalid"
    assert r["rejected_evidence_count"]==1


def test_duplicate_and_unrelated_sources_are_rejected():
    r=draft("prior orders: 9; current order arrived in 18 days",CUTOFF,
            Fake(evidence(("prior_orders",1),("prior_orders",1),("prior_mean_days_90",2))))
    assert r["fields"]["prior_orders"]["value"]==9
    assert r["fields"]["prior_mean_days_90"]["status"]=="missing"
    assert r["evidence_rejection_reasons"]=={"duplicate_reference":1,"unsupported_source_field":1}


def test_synthetic_sources_are_bounded_and_not_parser_answers():
    raw="; ".join("note "+str(i) for i in range(100))
    assert len(source_clauses(raw))==64
    class Capture:
        def ask(self,schema,system,payload):
            assert schema is EvidencePlan
            assert payload=={"sources":[{"id":1,"text":"previous purchase orders: 67"},{"id":2,"text":"Total EUR 400"}]}
            return Reply("ok",evidence(("prior_orders",1)))
    assert draft("previous purchase orders: 67; Total EUR 400",CUTOFF,Capture())["fields"]["prior_orders"]["value"]==67

DIGEST="a"*64
def transport(raw=None,unavailable=False):
    def handler(request):
        assert request.url.host=="127.0.0.1" and request.url.port==11434
        if unavailable: raise httpx.ConnectError("private prompt must not leak")
        if request.url.path=="/api/tags":
            return httpx.Response(200,json={"models":[{"name":"llama3.2:3b","digest":DIGEST,"size":2_000_000_000}]})
        assert request.url.path=="/api/chat"
        payload=json.loads(request.content)
        assert payload["model"]=="llama3.2:3b" and payload["stream"] is False and "format" in payload
        assert "tools" not in payload
        return httpx.Response(200,json={"done":True,"done_reason":"stop","message":{"content":raw}})
    return httpx.MockTransport(handler)

@pytest.mark.parametrize("raw",['{"evidence":[],"evidence":[]}','{"evidence":NaN}','not json',
                               '{"evidence":[],"extra":"secret"}','x'*270000], ids=['duplicate-key','non-finite','invalid-json','extra-key','oversize-response'])
def test_invalid_ollama_fallback(raw):
    client=Ollama(transport=transport(raw))
    r=draft("prior orders: 45",CUTOFF,client)
    assert r["language_status"] in ("invalid_response","unavailable")
    assert r["fields"]["prior_orders"]["value"]==45

def test_ollama_local_success_outage_and_disable():
    llm=Ollama(transport=transport('{"evidence":[]}'))
    assert draft("prior orders: 45",CUTOFF,llm)["language_status"]=="ok"
    assert draft("prior orders: 45",CUTOFF,Ollama(transport=transport(unavailable=True)))["language_status"]=="model_unavailable"
    assert draft("prior orders: 45",CUTOFF,Ollama(enabled=False))["language_status"]=="disabled"
    with pytest.raises(ValueError): Ollama("cloud-model")

def saved(eligible=True):
    return {"status":"experimental_conditional_estimate" if eligible else "insufficient_evidence",
            "conditional_definition":CONDITION,"model_version":{"test":True},"rule_version":"test",
            "input":PROFILE,"support":{"eligible":eligible},
            "conditional_after30_probability":.23456 if eligible else None,
            "conditional_receipt_duration":{"days":19.876} if eligible else None,
            "probability_explanation":{"reference_probability":.2,"contributions":{"supplier_history":.04,"spend_context":-.00544}} if eligible else None,
            "raw_logit_diagnostic":{} if eligible else None,"supplier_history":{},
            "recommendations":[{"rule_id":"a","priority":"first","action":"Verify receipts","rationale":"Source review"},
                               {"rule_id":"b","priority":"standard","action":"Review dates"}],
            "unavailable":UNAVAILABLE,"limitations":LIMITATIONS}

def test_report_fidelity_and_fallback():
    s=saved();llm=Fake(ReportPlan(style="executive",factors=["spend_context","supplier_history"],actions=["1","0"]))
    r=report(s,llm)
    assert r["report_source"]=="ollama_plan" and r["numbers"]["conditional_after30_probability"]==s["conditional_after30_probability"]
    assert r["actions"][0]==s["recommendations"][0] and r["unavailable"]==UNAVAILABLE and r["limitations"]==LIMITATIONS
    assert "23.46%" in r["report_text"] and "19.88 days" in r["report_text"] and CONDITION in r["report_text"]
    bad=Fake(ReportPlan(style="executive",factors=["quality"],actions=["0","0"]))
    r=report(s,bad);assert r["report_source"]=="template" and r["language_status"]=="rejected_plan"
    assert report(s)["numbers"]==r["numbers"]
    r=report(saved(False));assert r["numbers"]["conditional_after30_probability"] is None and r["numbers"]["conditional_receipt_duration"] is None
    assert r["status"]=="insufficient_evidence" and "%" not in r["executive_summary"]

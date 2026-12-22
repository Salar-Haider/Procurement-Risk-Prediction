"""Phase 7 integration tests on a disposable PostgreSQL database."""
import os
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.engine import make_url
from src.enterprise.bootstrap import create_organization
from src.enterprise.config import Settings
from src.enterprise.model_service import ModelService
from src.procurement_language.app import create_app
from src.procurement_language.client import Ollama
from src.procurement_language.cases import FULL, PROFILE
from test_enterprise_api import Double, login, post, create_order, req, PW

OWNER=os.environ.get("PRP_TEST_OWNER_URL")
RUNTIME=os.environ.get("PRP_TEST_RUNTIME_URL")
pytestmark=pytest.mark.skipif(not OWNER or not RUNTIME,reason="Disposable database required")

def orgs(*slugs):
    assert make_url(OWNER).database.startswith("prp_test_")
    assert make_url(OWNER).database==make_url(RUNTIME).database
    eng=create_engine(OWNER,hide_parameters=True)
    with Session(eng) as db:
        for slug in slugs: create_organization(db,slug,slug,"admin",PW)
        db.commit()
    eng.dispose()

def test_language_tenant_roles_review_and_offline():
    orgs("language-alpha","language-beta")
    fake=Double();model=ModelService(fake,fake.provenance)
    app=create_app(Settings(RUNTIME),lambda _:model,Ollama(enabled=False))
    with TestClient(app) as c:
        assert c.get("/language-workbench").status_code==200
        assert c.post("/api/v1/language/extract",json={"narrative":FULL}).status_code==401
        a,b=login(c,"language-alpha"),login(c,"language-beta")
        post(c,"/users",{"username":"reviewer","password":PW,"role":"reviewer"},a)
        reader=login(c,"language-alpha","reviewer")
        _,_,o=create_order(c,a,"language")
        payload={"narrative":FULL,"order_id":o["id"]}
        post(c,"/language/extract",payload,b,expected=404)
        post(c,"/language/extract",payload,reader,expected=403)
        d=post(c,"/language/extract",payload,a,expected=200)
        assert d["profile"]==PROFILE and d["review_complete"] and not d["source_attested"]
        assert c.get("/api/v1/assessments",headers=a).json()==[]
        body=req(o,d["profile"])
        assert post(c,"/language/review",body,a,expected=200)["validated_request"]==body
        post(c,"/language/review",{**body,"source_attested":False},a,expected=422)
        post(c,"/language/review",body,b,expected=404)
        direct=post(c,"/assessments",req(o,PROFILE),a)
        derived=post(c,"/assessments",body,a)
        assert direct["result"]==derived["result"]
        path=f"/language/assessments/{derived['id']}/summary"
        post(c,path,{},b,expected=404)
        r=post(c,path,{},reader,expected=200)
        assert r["numbers"]["conditional_after30_probability"]==derived["result"]["conditional_after30_probability"]
        assert r["report_source"]=="template"
        secret="do-not-echo-sensitive-narrative"
        response=c.post("/api/v1/language/extract",json={"narrative":secret*200,"order_id":o["id"]},headers=a)
        assert response.status_code==422 and secret not in response.text

@pytest.mark.skipif(os.environ.get("PRP_TEST_REAL_MODEL")!="1",reason="Real model requested explicitly")
def test_real_language_model_prediction_parity():
    orgs("language-real")
    app=create_app(Settings(RUNTIME,Path(os.environ["PRP_DATA_ROOT"]),os.environ["PRP_MODEL_RUN"],True,2),language=Ollama(enabled=False))
    with TestClient(app) as c:
        assert c.get("/health/ready").status_code==200
        a=login(c,"language-real");_,_,o=create_order(c,a,"real-language")
        profile,_=app.state.model.engine.demo_profiles()
        # Use verified source-like explicit field names. Model path receives exactly the same floats.
        narrative="; ".join(f'{k}: {repr(v) if isinstance(v,str) else "null" if v is None else v}' for k,v in profile.items())
        # Some historical rates have floating precision; encoded decimal is exact Python representation.
        d=post(c,"/language/extract",{"narrative":narrative,"order_id":o["id"]},a,expected=200)
        assert d["profile"]==profile and d["review_complete"]
        one=post(c,"/assessments",req(o,profile),a)
        two=post(c,"/assessments",req(o,d["profile"]),a)
        assert one["result"]==two["result"] and one["result"]["status"]=="experimental_conditional_estimate"
        r=post(c,f"/language/assessments/{two['id']}/summary",{},a,expected=200)
        assert r["numbers"]["conditional_after30_probability"]==one["result"]["conditional_after30_probability"]
        assert r["actions"]==one["result"]["recommendations"] or sorted(r["actions"],key=lambda x:x["rule_id"])==sorted(one["result"]["recommendations"],key=lambda x:x["rule_id"])

"""Real PostgreSQL integration tests: deliberately require disposable test database."""
import csv
from concurrent.futures import ThreadPoolExecutor
import io
import os
from datetime import datetime,timedelta,timezone
from pathlib import Path
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine,select,text
from sqlalchemy.exc import DBAPIError,IntegrityError
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from src.enterprise.app import create_app
from src.enterprise.bootstrap import create_organization
from src.enterprise.config import Settings
from src.enterprise.db import tenant_context
from src.enterprise.models import Supplier,Assessment,AuthSession,User,AuditEvent,Organization,TENANT_TABLES
from src.enterprise.model_service import ModelService
from src.enterprise.batch import COLUMNS
from src.receipt_intelligence.policy import CONDITION,UNAVAILABLE,LIMITATIONS

OWNER=os.environ.get("PRP_TEST_OWNER_URL")
RUNTIME=os.environ.get("PRP_TEST_RUNTIME_URL")
pytestmark=pytest.mark.skipif(not OWNER or not RUNTIME,reason="Run via python -m src.enterprise.verify (disposable PostgreSQL)")
PW="unit-test-password-934!"

def profile(n=40,mean=18.,r30=.25,r60=.05):
    return {"prior_orders":n+5,"prior_receipts_90":n,"prior_mean_days_90":mean,
            "prior_late30_rate_90":r30,"prior_late60_rate_90":r60,
            "workflow":"A","spend_area":"A","sub_spend_area":"A","document_type":"A",
            "item_type":"A","document_category":"A","gr_based_invoice":"A"}

class Double:
    """Test-only deterministic predictor; never configured by real app."""
    provenance={"test_double":True}
    fail=False
    def assess(self,p):
        if self.fail: self.fail=False;raise RuntimeError("test failure")
        eligible=p["prior_receipts_90"]>=20
        probability=.1+.2*p["prior_late30_rate_90"] if eligible else None
        return {"status":"experimental_conditional_estimate" if eligible else "insufficient_evidence",
                "conditional_definition":CONDITION,"model_version":self.provenance,
                "rule_version":"test-only","input":p,"support":{"eligible":eligible},
                "conditional_after30_probability":probability,
                "conditional_receipt_duration":{"days":p["prior_mean_days_90"]} if eligible else None,
                "probability_explanation":{"score":probability} if eligible else None,
                "raw_logit_diagnostic":{} if eligible else None,"supplier_history":{},
                "recommendations":[{"action":"test only"}],"unavailable":UNAVAILABLE,"limitations":LIMITATIONS}

def post(c,path,data,auth=None,expected=201,headers=None):
    h={**(auth or {}),**(headers or {})}
    r=c.post("/api/v1"+path,json=data,headers=h)
    assert r.status_code==expected,(path,r.status_code,r.json())
    return r.json() if r.content else None

def login(c,slug,username="admin"):
    token=post(c,"/auth/login",{"organization":slug,"username":username,"password":PW},expected=200)["access_token"]
    return {"Authorization":"Bearer "+token}

def create_order(c,auth,ref="sample",decision="2018-03-01"):
    s=post(c,"/suppliers",{"reference":ref,"name":"Sample supplier"},auth)
    contract=post(c,"/contracts",{"supplier_id":s["id"],"reference":ref,"title":"Sample contract"},auth)
    o=post(c,"/orders",{"supplier_id":s["id"],"contract_id":contract["id"],"reference":ref,
                         "item_description":"Example item","decision_date":decision},auth)
    return s,contract,o

def req(order,p=None):
    return {"order_id":order["id"],"history_cutoff_date":order["decision_date"],"source_attested":True,"profile":p or profile()}

def csv_payload(order,profiles):
    s=io.StringIO(newline="")
    w=csv.writer(s);w.writerow(COLUMNS)
    for p in profiles:
        d={"order_id":order["id"],"history_cutoff_date":order["decision_date"],"source_attested":"true",**p}
        w.writerow([d[k] for k in COLUMNS])
    return s.getvalue()

@pytest.fixture(scope="module")
def dburls():
    assert make_url(OWNER).database.startswith("prp_test_")
    assert make_url(RUNTIME).database==make_url(OWNER).database
    return OWNER,RUNTIME

@pytest.fixture(scope="module")
def api(dburls):
    owner,runtime=dburls
    engine=create_engine(owner,hide_parameters=True)
    a,b="org-alpha","org-beta"
    with Session(engine) as db:
        aid=create_organization(db,a,"Alpha","admin",PW)
        bid=create_organization(db,b,"Beta","admin",PW)
        db.commit()
    fake=Double()
    model=ModelService(fake,fake.provenance)
    app=create_app(Settings(runtime),lambda _:model)
    with TestClient(app) as c:
        assert c.get("/health/live").status_code==200
        assert c.get("/health/ready").status_code==200
        h=login(c,a);other=login(c,b)
        post(c,"/users",{"username":"reviewer","password":PW,"role":"reviewer"},h)
        post(c,"/users",{"username":"analyst","password":PW,"role":"analyst"},h)
        reader=login(c,a,"reviewer");analyst=login(c,a,"analyst")
        yield c,h,other,reader,analyst,model,aid,bid,engine
    engine.dispose()

def test_authentication_roles_and_validation(api):
    c,h,b,reader,analyst,*_=api
    assert c.get("/api/v1/suppliers").status_code==401
    assert c.get("/api/v1/users",headers=reader).status_code==403
    assert c.get("/api/v1/users",headers=analyst).status_code==403
    post(c,"/suppliers",{"reference":"denied","name":"No"},reader,expected=403)
    post(c,"/users",{"username":"forbidden","password":PW,"role":"administrator"},analyst,expected=403)
    r=c.post("/api/v1/auth/login",json={"organization":"org-alpha","username":"admin","password":"Incorrect"})
    assert r.status_code==401 and "Incorrect" not in r.text
    r=c.post("/api/v1/auth/login",json={"organization":"org-alpha","username":"admin","password":"x"*129})
    assert r.status_code==422 and "x"*129 not in r.text
    assert c.post("/api/v1/suppliers",headers=h,content=b"x"*(1024*1024+1)).status_code==413

def test_assessment_scenario_and_tenant_api_boundaries(api):
    c,h,b,reader,analyst,*_=api
    s,contract,o=create_order(c,analyst,"single")
    a=post(c,"/assessments",req(o),analyst,headers={"Idempotency-Key":"once"})
    replay=post(c,"/assessments",req(o),analyst,headers={"Idempotency-Key":"once"})
    assert replay["id"]==a["id"] and a["result"]["conditional_after30_probability"]==pytest.approx(.15)
    post(c,"/assessments",req(o,profile(60,22,.4,.1)),analyst,expected=409,headers={"Idempotency-Key":"once"})
    post(c,"/assessments",{**req(o),"source_attested":False},analyst,expected=422)
    post(c,"/assessments",{**req(o),"source_attested":1},analyst,expected=422)
    post(c,"/assessments",{**req(o),"history_cutoff_date":"2018-03-02"},analyst,expected=422)
    post(c,"/assessments",req(o,{**profile(),"prior_late60_rate_90":.5}),analyst,expected=422)
    post(c,"/assessments",req(o,{**profile(),"quality_risk":.1}),analyst,expected=422)
    post(c,"/assessments",req(o),reader,expected=403)
    alt=post(c,f"/assessments/{a['id']}/scenarios",{"hypothetical":True,"profile":profile(60,22,.4,.1)},analyst)
    assert alt["result"]["baseline"]==a["result"]
    assert alt["result"]["conditional_after30_delta_percentage_points"]==pytest.approx(3.0)
    assert alt["result"]["conditional_duration_delta_days"]==4
    assert c.get(f"/api/v1/assessments/{a['id']}",headers=reader).json()==a
    unsupported=profile(0,None,None,None)
    abstain=post(c,"/assessments",req(o,unsupported),analyst)
    assert abstain["result"]["status"]=="insufficient_evidence"
    assert abstain["result"]["conditional_after30_probability"] is None
    assert abstain["result"]["conditional_receipt_duration"] is None
    abstain_scenario=post(c,f"/assessments/{a['id']}/scenarios",{"hypothetical":True,"profile":unsupported},analyst)
    assert abstain_scenario["result"]["conditional_after30_delta_percentage_points"] is None
    obs=post(c,f"/orders/{o['id']}/outcomes",{"kind":"first_erp_receipt","observed_date":"2018-03-15","evidence_reference":"test-source"},analyst)
    for path in (f"/suppliers/{s['id']}",f"/suppliers/{s['id']}/summary",f"/contracts/{contract['id']}",f"/orders/{o['id']}",
                 f"/orders/{o['id']}/outcomes",f"/assessments/{a['id']}",f"/assessments/{a['id']}/scenarios",f"/scenarios/{alt['id']}",
                 f"/assessments?supplier_id={s['id']}",f"/orders?supplier_id={s['id']}"):
        assert c.get("/api/v1"+path,headers=b).status_code==404,path
    for path in ("/suppliers","/orders","/contracts","/assessments"):
        assert c.get("/api/v1"+path,headers=b).json()==[]
    post(c,"/assessments",req(o),b,expected=404)
    post(c,f"/assessments/{a['id']}/scenarios",{"hypothetical":True,"profile":profile()},b,expected=404)
    post(c,"/contracts",{"supplier_id":s["id"],"reference":"bad","title":"Bad"},b,expected=404)
    post(c,"/orders",{"supplier_id":s["id"],"reference":"bad","item_description":"Bad","decision_date":"2018-03-01"},b,expected=404)
    assert c.get(f"/api/v1/suppliers/{s['id']}/summary",headers=h).json()["assessment_counts"]["experimental_conditional_estimate"]==1
    assert c.get("/api/v1/audit",headers=reader).status_code==403
    assert any(x["action"]=="assessment.created" for x in c.get("/api/v1/audit",headers=h).json())

def test_batch_preview_retry_parity_export(api):
    c,h,b,reader,analyst,model,*_=api
    s,contract,o=create_order(c,h,"batch")
    a=post(c,"/assessments",req(o),h)
    data=csv_payload(o,[profile(),profile(),profile(60,22,.4,.1),profile(40,18,.25,.5)])
    headers={**h,"Content-Type":"text/csv"}
    r=c.post("/api/v1/batches",content=data,headers=headers)
    assert r.status_code==201,r.text
    batch=r.json();bid=batch["id"]
    assert batch["counts"]=={"pending":2,"invalid":2,"succeeded":0,"failed":0}
    assert batch["rows"][0]["input_preview"]==req(o)
    assert batch["rows"][1]["input_preview"] is None
    assert c.post("/api/v1/batches",content=data,headers=headers).json()["id"]==bid
    assert c.post("/api/v1/batches",content=data,headers={**reader,"Content-Type":"text/csv"}).status_code==403
    assert c.post("/api/v1/batches",content=b"bad,column\n1,2",headers=headers).status_code==422
    assert c.get(f"/api/v1/batches/{bid}",headers=b).status_code==404
    assert c.get(f"/api/v1/batches/{bid}/export",headers=b).status_code==404
    assert c.get("/api/v1/batches",headers=b).json()==[]
    # Partial failures survive the step and can be explicitly retried.
    model.engine.fail=True
    prog=post(c,f"/batches/{bid}/process",{"limit":10},h,expected=200)
    assert prog["counts"]=={"pending":0,"invalid":2,"succeeded":1,"failed":1}
    post(c,f"/batches/{bid}/retry",{},h,expected=200)
    prog=post(c,f"/batches/{bid}/process",{"limit":10},h,expected=200)
    assert prog["counts"]=={"pending":0,"invalid":2,"succeeded":2,"failed":0}
    row=prog["rows"][0]
    assert row["attempts"]==2
    result=c.get(f"/api/v1/assessments/{row['assessment_id']}",headers=reader).json()
    assert result["result"]==a["result"]
    assert c.get(f"/api/v1/batches/{bid}/export",headers=reader).status_code==200
    assert post(c,f"/batches/{bid}/process",{"limit":1},h,expected=200)["rows"]==prog["rows"]
    post(c,f"/batches/{bid}/process",{"limit":1},reader,expected=403)
    post(c,f"/batches/{bid}/retry",{},b,expected=404)

def test_database_rls_and_cross_tenant_fks(api,dburls):
    c,h,b,reader,analyst,model,aid,bid,engine=api
    supplier,contract,order=create_order(c,h,"rls")
    runtime=create_engine(dburls[1],hide_parameters=True)
    with Session(runtime) as db:
        # Fail closed without tenant; transaction context removed on commit.
        for name in TENANT_TABLES:
            assert db.scalar(text(f"SELECT count(*) FROM {name}"))==0
        tenant_context(db,aid)
        assert db.get(Supplier,supplier["id"]).id==supplier["id"]
        db.commit()
        assert db.scalars(select(Supplier)).all()==[]
        tenant_context(db,bid)
        assert db.scalar(select(Supplier).where(Supplier.id==supplier["id"])) is None
        with pytest.raises(DBAPIError):
            db.add(Supplier(organization_id=aid,reference="foreign",name="Cross-org"));db.flush()
        db.rollback()
        tenant_context(db,bid)
        from src.enterprise.models import PurchaseOrder
        with pytest.raises(IntegrityError):
            db.add(PurchaseOrder(organization_id=bid,supplier_id=supplier["id"],reference="foreign",
                item_description="bad",decision_date=datetime.now().date()));db.flush()
        db.rollback()
        tenant_context(db,aid)
        with pytest.raises(DBAPIError):
            db.execute(text("DELETE FROM suppliers WHERE id=:id"),{"id":supplier["id"]})
    runtime.dispose()

def test_access_change_logout_and_expiry(api):
    c,h,b,reader,analyst,model,aid,bid,engine=api
    user=post(c,"/users",{"username":"temporary","password":PW,"role":"analyst"},h)
    temp=login(c,"org-alpha","temporary")
    assert c.patch(f"/api/v1/users/{user['id']}",headers=b,json={"role":"reviewer","active":True}).status_code==404
    assert c.patch(f"/api/v1/users/{user['id']}",headers=h,json={"role":"reviewer","active":True}).status_code==200
    assert c.get("/api/v1/auth/me",headers=temp).status_code==401
    my=c.get("/api/v1/auth/me",headers=h).json()
    assert c.patch(f"/api/v1/users/{my['user_id']}",headers=h,json={"role":"reviewer","active":False}).status_code==409
    new=login(c,"org-alpha","temporary")
    assert c.post("/api/v1/auth/logout",headers=new).status_code==204
    assert c.get("/api/v1/auth/me",headers=new).status_code==401
    exp=login(c,"org-beta")
    from src.enterprise.security import token_hash
    with Session(engine) as db:
        tenant_context(db,bid)
        s=db.scalar(select(AuthSession).where(AuthSession.token_hash==token_hash(exp["Authorization"].split(" ")[1])))
        s.expires_at=datetime.now(timezone.utc)-timedelta(seconds=1);db.commit()
    assert c.get("/api/v1/auth/me",headers=exp).status_code==401

def test_model_unavailable_does_not_fallback(api,dburls):
    c,h,*_=api
    app=create_app(Settings(dburls[1]),lambda _:None)
    with TestClient(app) as offline:
        assert offline.get("/health/live").status_code==200
        assert offline.get("/health/ready").status_code==503
        assert offline.get("/api/v1/model",headers=h).status_code==503
        assert offline.get("/api/v1/suppliers",headers=h).status_code==200
        _,_,o=create_order(offline,h,"offline")
        post(offline,"/assessments",req(o),h,expected=503)
    unsafe=create_app(Settings(dburls[0]),lambda _:None)
    with TestClient(unsafe) as refused:
        assert refused.get("/health/live").status_code==200
        assert refused.get("/health/ready").status_code==503
        assert refused.get("/api/v1/suppliers",headers=h).status_code==503

def test_concurrent_idempotency_and_batch_processing(api):
    c,h,b,reader,analyst,*_=api
    _,_,o=create_order(c,h,"concurrent")
    with ThreadPoolExecutor(max_workers=2) as pool:
        def one(_):
            return post(c,"/assessments",req(o),analyst,headers={"Idempotency-Key":"concurrent"})
        a1,a2=pool.map(one,range(2))
        assert a1["id"]==a2["id"]
        payload=csv_payload(o,[profile(),profile(60,22,.4,.1)])
        def preview(_):
            r=c.post("/api/v1/batches",content=payload,headers={**h,"Content-Type":"text/csv"})
            assert r.status_code==201,r.text
            return r.json()
        b1,b2=pool.map(preview,range(2))
        assert b1["id"]==b2["id"]
        def step(_):
            return post(c,f"/batches/{b1['id']}/process",{"limit":1},h,expected=200)
        list(pool.map(step,range(2)))
    result=c.get(f"/api/v1/batches/{b1['id']}",headers=h).json()
    assert result["counts"]=={"pending":0,"invalid":0,"succeeded":2,"failed":0}
    assert all(row["attempts"]==1 for row in result["rows"])
    assert len({row["assessment_id"] for row in result["rows"]})==2


@pytest.mark.skipif(os.environ.get("PRP_TEST_REAL_MODEL")!="1",reason="Enable --real-model for verified local artifact integration")
def test_real_frozen_model_api_and_batch(dburls):
    from src.receipt_intelligence.policy import CONDITION
    owner,runtime=dburls
    settings=Settings(runtime,Path(os.environ["PRP_DATA_ROOT"]),os.environ["PRP_MODEL_RUN"],True,2)
    engine=create_engine(owner,hide_parameters=True)
    with Session(engine) as db:
        create_organization(db,"real-model-test","Local artifact Test","admin",PW);db.commit()
    engine.dispose()
    app=create_app(settings)
    with TestClient(app) as c:
        assert c.get("/health/ready").status_code==200
        h=login(c,"real-model-test")
        model=app.state.model
        p,q=model.engine.demo_profiles()
        _,_,o=create_order(c,h,"conditional-example")
        result=post(c,"/assessments",req(o,p),h)
        direct=model.predict(p)
        assert result["result"]==direct and direct["status"]=="experimental_conditional_estimate"
        assert direct["conditional_definition"]==CONDITION
        sc=post(c,f"/assessments/{result['id']}/scenarios",{"hypothetical":True,"profile":q},h)
        assert sc["result"]["baseline"]==direct
        text_csv=csv_payload(o,[p])
        b=c.post("/api/v1/batches",content=text_csv,headers={**h,"Content-Type":"text/csv"})
        assert b.status_code==201,b.text
        output=post(c,f"/batches/{b.json()['id']}/process",{"limit":1},h,expected=200)
        assert output["counts"]["succeeded"]==1
        batch_result=c.get(f"/api/v1/assessments/{output['rows'][0]['assessment_id']}",headers=h).json()["result"]
        assert batch_result==direct

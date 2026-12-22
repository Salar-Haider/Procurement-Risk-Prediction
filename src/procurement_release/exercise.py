"""Independent live verification/load/recovery on a disposable test deployment only."""
import csv
import io
import json
import math
import os
from pathlib import Path
import statistics
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Thread
from uuid import uuid4
import httpx
import psutil
from sqlalchemy import create_engine, text, select
from sqlalchemy.orm import Session
from src.enterprise.bootstrap import create_organization
from src.enterprise.batch import COLUMNS
from src.enterprise.db import tenant_context
from src.enterprise.models import Assessment, AuthSession, User
from src.procurement_release.backup import backup, restore_rehearsal, connection
from src.procurement_release.retention import cleanup
from datetime import datetime, timedelta, timezone

def main():
    # Explicitly limited to host validation harness. Never use operational credentials.
    if os.environ.get("PRP_DISPOSABLE_RELEASE_TEST")!="1":raise RuntimeError("Disposable test opt-in required")
    base=os.environ["PRP_TEST_URL"]
    if base!="http://127.0.0.1:8765":raise RuntimeError("Unexpected disposable server")
    password=os.environ["PRP_TEST_PASSWORD"]
    profile=json.loads(os.environ["PRP_TEST_PROFILE"])
    owner=connection()
    slug="release-"+uuid4().hex[:10]
    engine=create_engine(owner,hide_parameters=True)
    with Session(engine) as db:
        org=create_organization(db,slug,"Disposable Release Test","admin",password);db.commit()
    client=httpx.Client(base_url=base,timeout=120,trust_env=False)
    def checked(method,path,code,**kwargs):
        r=client.request(method,path,**kwargs)
        if r.status_code!=code: raise RuntimeError(f"Unexpected result for {method} expected {code}, got {r.status_code}")
        return r
    token=checked("POST","/api/v1/auth/login",200,json={"organization":slug,"username":"admin","password":password}).json()["access_token"]
    client.headers["Authorization"]="Bearer "+token
    def post(path,data,code=201):return checked("POST","/api/v1"+path,code,json=data).json()
    supplier=post("/suppliers",{"reference":"RELEASE-S","name":"Release qualification supplier"})
    contract=post("/contracts",{"supplier_id":supplier["id"],"reference":"RELEASE-C","title":"Release qualification contract"})
    order=post("/orders",{"supplier_id":supplier["id"],"contract_id":contract["id"],"reference":"RELEASE-O","item_description":"Synthetic test item","decision_date":"2019-01-01"})
    payload={"order_id":order["id"],"history_cutoff_date":order["decision_date"],"source_attested":True,"profile":profile}
    first=post("/assessments",payload)
    assert first["result"]["status"]=="experimental_conditional_estimate"
    expected=first["result"]
    checked("GET",f"/api/v1/ui/assessments/{first['id']}/pdf",200)
    assert checked("GET","/api/v1/ui/history?search=%25",200).json()["total"]==0
    checked("GET","/api/v1/ui/overview?start=2020-01-01&end=2019-01-01",422)
    checked("POST","/api/v1/assessments",403,json=payload,headers={"Origin":"https://invalid.example"})
    checked("POST","/api/v1/assessments",413,content=b"x"*32769,headers={"Content-Type":"application/json"})
    proc=psutil.Process(int(os.environ["PRP_SERVER_PID"]))
    before=proc.memory_info().rss;peak=[before];stop=Event()
    def sample():
        while not stop.wait(.1):peak[0]=max(peak[0],proc.memory_info().rss)
    th=Thread(target=sample,daemon=True);th.start()
    result={}
    def load(name,n,concurrency,operation,budget):
        def timed(i):
            st=time.perf_counter();operation(i);return time.perf_counter()-st
        st=time.perf_counter()
        with ThreadPoolExecutor(max_workers=concurrency) as ex:times=list(ex.map(timed,range(n)))
        elapsed=time.perf_counter()-st;ordered=sorted(times)
        p95=ordered[math.ceil(.95*n)-1]
        result[name]={"requests":n,"concurrency":concurrency,"failures":0,
            "p50_ms":round(statistics.median(times)*1000,2),"p95_ms":round(p95*1000,2),
            "max_ms":round(max(times)*1000,2),"requests_per_second":round(n/elapsed,2),
            "budget_p95_s":budget,"budget_pass":p95<=budget}
    try:
        load("history_reads",40,8,lambda _:checked("GET","/api/v1/ui/history",200),2)
        def assess(i):
            r=checked("POST","/api/v1/assessments",201,json=payload,headers={"Idempotency-Key":f"release-verification-{i:04d}"})
            assert r.json()["result"]==expected
        load("real_predictions",12,4,assess,10)
        stream=io.StringIO(newline="");w=csv.writer(stream);w.writerow(COLUMNS)
        d={"order_id":order["id"],"history_cutoff_date":order["decision_date"],"source_attested":"true",**profile}
        for i in range(20):
            o=post("/orders",{"supplier_id":supplier["id"],"contract_id":contract["id"],
                "reference":f"RELEASE-BATCH-{i}","item_description":"Synthetic batch item","decision_date":"2019-01-01"})
            d["order_id"]=o["id"]
            w.writerow([d[k] for k in COLUMNS])
        b=checked("POST","/api/v1/batches",201,content=stream.getvalue(),headers={"Content-Type":"text/csv"}).json()
        def chunk(_):post(f"/batches/{b['id']}/process",{"limit":5},200)
        load("batch_chunks_5",4,1,chunk,30)
        done=checked("GET",f"/api/v1/batches/{b['id']}",200).json()
        assert done["counts"]["succeeded"]==20,done["counts"]
        checked("GET",f"/api/v1/batches/{b['id']}/export",200)
    finally:
        stop.set();th.join()
    # Confirm dry-run and explicit session retention only deletes old expired records.
    with Session(engine) as db:
        tenant_context(db,org)
        user=db.scalar(select(User).where(User.organization_id==org))
        db.add(AuthSession(organization_id=org,user_id=user.id,token_hash="a"*64,
                          expires_at=datetime.now(timezone.utc)-timedelta(days=45),revoked=True))
        db.commit()
    assert cleanup(slug)==1
    assert cleanup(slug)==1
    assert cleanup(slug,apply=True)==1
    assert cleanup(slug)==0
    checked("GET","/api/v1/auth/me",200)
    # Rehearse recovery using a separate DB, check real saved output and RLS.
    def verify(target,runtime):
        re=create_engine(runtime,hide_parameters=True)
        try:
            with Session(re) as db:
                assert db.scalar(select(Assessment).where(Assessment.id==first["id"])) is None
                tenant_context(db,org)
                saved=db.scalar(select(Assessment).where(Assessment.id==first["id"]))
                assert saved and saved.result==expected
        finally:re.dispose()
    with tempfile.TemporaryDirectory(prefix="prp-backup-test-") as tmp:
        path=Path(tmp)/"verify.dump"
        binfo=backup(path,os.environ["PRP_PG_BIN"])
        restore=restore_rehearsal(path,os.environ["PRP_PG_BIN"],verify=verify)
        assert restore["counts"]["assessments"]>=33 and restore["counts"]["model_versions"]>=1
    result_doc={"live_checks":"passed","load":result,"batch_rows":20,
        "rss_before_mib":round(before/2**20,2),"peak_rss_mib":round(peak[0]/2**20,2),
        "backup_bytes":binfo["bytes"],"restore":restore,"restored_prediction_and_rls":"passed","session_retention":"passed",
        "model_run":os.environ["PRP_MODEL_RUN"],"production_model_approved":False}
    Path(os.environ["PRP_REPORT_PATH"]).write_text(json.dumps(result_doc,indent=2),encoding="utf-8")
    print("Load/recovery aggregate report written")
    client.close();engine.dispose()
if __name__=="__main__":main()

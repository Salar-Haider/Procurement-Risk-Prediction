import asyncio
from fastapi import FastAPI
from fastapi.testclient import TestClient
from src.procurement_release.app import ReleaseBoundary

def app():
    a=FastAPI()
    @a.post("/api/v1/batches")
    def batch(): return {"ok":True}
    @a.post("/submit")
    def submit(): return {"ok":True}
    @a.get("/fail")
    def fail(): raise RuntimeError("sensitive test payload")
    a.add_middleware(ReleaseBoundary)
    return a

def test_release_headers_host_origin_and_error_redaction(caplog):
    with TestClient(app(),base_url="http://127.0.0.1") as c:
        assert c.post("/submit",json={}).status_code==200
        r=c.post("/submit",json={},headers={"Host":"malicious.example"})
        assert r.status_code==400
        assert r.headers["x-frame-options"]=="DENY"
        assert r.headers["cache-control"]=="no-store"
        assert r.headers["x-content-type-options"]=="nosniff"
        assert r.headers["referrer-policy"]=="no-referrer"
        assert c.post("/submit",json={},headers={"Origin":"https://malicious.example"}).status_code==403
        assert c.post("/submit",json={},headers={"Origin":"http://127.0.0.1"}).status_code==200
        r=c.get("/fail")
        assert r.status_code==500 and "sensitive" not in r.text and "sensitive" not in caplog.text

def test_release_size_and_content_type():
    with TestClient(app(),base_url="http://localhost") as c:
        assert c.post("/submit",content=b"x"*32769,headers={"Content-Type":"application/json"}).status_code==413
        assert c.post("/submit",content=iter([b"x"*16000,b"x"*16000,b"x"*1000]),headers={"Content-Type":"application/json"}).status_code==413
        assert c.post("/submit",content="xyz",headers={"Content-Type":"text/plain"}).status_code==415
        assert c.post("/submit",content=b"{}",headers={"Content-Type":"application/json","Content-Encoding":"gzip"}).status_code==415
        assert c.post("/api/v1/batches",content=b"x"*262145,headers={"Content-Type":"text/csv"}).status_code==413
        assert c.post("/api/v1/batches",content="a,b",headers={"Content-Type":"text/csv"}).status_code==200

def test_release_bounded_admission():
    async def scenario():
        entered=asyncio.Event(); finish=asyncio.Event(); messages=[]
        async def inner(scope,receive,send):
            entered.set();await finish.wait()
            await send({"type":"http.response.start","status":200,"headers":[]})
            await send({"type":"http.response.body","body":b"ok"})
        guard=ReleaseBoundary(inner,concurrency=1)
        scope={"type":"http","method":"GET","path":"/","scheme":"http","headers":[(b"host",b"localhost")]}
        async def recv():return {"type":"http.request","body":b""}
        async def send(msg):messages.append(msg)
        task=asyncio.create_task(guard(scope,recv,send));await entered.wait()
        await guard(scope,recv,send)
        assert messages[0]["status"]==503
        finish.set();await task
        assert guard.active==0
    asyncio.run(scenario())

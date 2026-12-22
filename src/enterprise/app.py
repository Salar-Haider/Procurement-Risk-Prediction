"""FastAPI v1 service factory. Original src.main:app remains demo-only."""
from contextlib import asynccontextmanager
import logging
import os
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError,SQLAlchemyError
from .config import Settings
from .db import create_database
from .model_service import ModelService
from .models import TENANT_TABLES
from .routes import router
from .security import LoginLimiter
from . import schemas

log=logging.getLogger("prp.enterprise")
REVISION="0001_enterprise"
LIMIT=1024*1024

class RequestGuard:
    """Cap body bytes before JSON parsing, including chunked requests."""
    def __init__(self,app): self.app=app
    async def __call__(self,scope,receive,send):
        if scope["type"]!="http":
            await self.app(scope,receive,send);return
        async def headers(message):
            if message["type"]=="http.response.start":
                h=message.setdefault("headers",[])
                if not any(k.lower()==b"cache-control" for k,v in h):h.append((b"cache-control",b"no-store"))
                h.append((b"x-content-type-options",b"nosniff"))
            await send(message)
        if scope["method"] in ("POST","PUT","PATCH"):
            raw=dict(scope.get("headers",[])).get(b"content-length")
            if raw is not None:
                try:
                    n=int(raw)
                    if n<0: raise ValueError()
                except ValueError:
                    await JSONResponse({"detail":"Invalid content length"},status_code=400)(scope,receive,headers);return
                if n>LIMIT:
                    await JSONResponse({"detail":"Request exceeds 1 MiB"},status_code=413)(scope,receive,headers);return
            data=bytearray()
            while True:
                msg=await receive()
                if msg["type"]=="http.disconnect": return
                data.extend(msg.get("body",b""))
                if len(data)>LIMIT:
                    await JSONResponse({"detail":"Request exceeds 1 MiB"},status_code=413)(scope,receive,headers);return
                if not msg.get("more_body",False): break
            done=False
            async def replay():
                nonlocal done
                if not done:
                    done=True
                    return {"type":"http.request","body":bytes(data),"more_body":False}
                return await receive()
            await self.app(scope,replay,headers)
        else: await self.app(scope,receive,headers)

def check_database(engine):
    with engine.connect() as c:
        # The runtime must not own tables or have privileges that bypass RLS.
        name,superuser,bypass,create_role,create_db=c.execute(text(
            "SELECT current_user,rolsuper,rolbypassrls,rolcreaterole,rolcreatedb FROM pg_roles WHERE rolname=current_user")).one()
        if name!="prp_runtime" or any((superuser,bypass,create_role,create_db)):
            raise RuntimeError("Unsafe database runtime role")
        if c.scalar(text("SELECT version_num FROM alembic_version"))!=REVISION:
            raise RuntimeError("Database migration missing or mismatched")
        r=c.execute(text("""SELECT relname,relrowsecurity,relforcerowsecurity,
                pg_has_role(current_user,relowner,'MEMBER')
            FROM pg_class JOIN pg_namespace ON pg_namespace.oid=pg_class.relnamespace
            WHERE nspname='public' AND relkind='r'""")).all()
        verified={name for name,rls,force,owner in r if rls and force and not owner}
        if not set(TENANT_TABLES)<=verified:
            raise RuntimeError("Tenant row isolation not enabled")
        policies=c.execute(text("""SELECT tablename FROM pg_policies
            WHERE schemaname='public' AND policyname='tenant_isolation'""")).scalars().all()
        if not set(TENANT_TABLES)<=set(policies):
            raise RuntimeError("Tenant isolation policy missing")

def create_app(settings:Settings|None=None,model_factory=None):
    settings=settings or Settings.from_env()
    engine,factory=create_database(settings.database_url)
    @asynccontextmanager
    async def lifespan(app):
        app.state.model=None;app.state.db_valid=False
        try:
            check_database(engine);app.state.db_valid=True
        except Exception as exc:
            log.warning("Database startup check failed (%s); protected routes disabled until restart",type(exc).__name__)
        try:
            for key in ("OMP_NUM_THREADS","OPENBLAS_NUM_THREADS","MKL_NUM_THREADS","NUMEXPR_NUM_THREADS"):
                os.environ[key]=str(settings.threads)
            from threadpoolctl import threadpool_limits
            with threadpool_limits(limits=settings.threads):
                app.state.model=(model_factory or ModelService.load)(settings)
        except Exception as exc:
            log.warning("Verified model not ready (%s); scoring disabled",type(exc).__name__)
        yield
        engine.dispose()
    app=FastAPI(title="Procurement Risk Intelligence — Enterprise API",version="1.0.0",
                description="Experimental conditional procurement receipt analysis. Not a production risk or SLA predictor.",
                lifespan=lifespan)
    app.state.session_factory=factory;app.state.login_limiter=LoginLimiter()
    app.state.model=None;app.state.db_valid=False
    app.add_middleware(RequestGuard)
    @app.exception_handler(RequestValidationError)
    async def validation(request,exc):
        # Never echo input values or free-form validation text (which may include passwords).
        allowed={"body","query","path","header"}
        for schema in vars(schemas).values():
            if isinstance(schema,type) and issubclass(schema,schemas.BaseModel):
                allowed.update(schema.model_fields)
        allowed.update(("limit","offset","assessment_id","order_id","supplier_id","contract_id","scenario_id","batch_id","user_id","status"))
        return JSONResponse({"detail":"Invalid request","errors":[
            {"location":[x if isinstance(x,int) or x in allowed else "field" for x in e["loc"]],
             "type":e["type"]} for e in exc.errors()]},status_code=422)
    @app.exception_handler(IntegrityError)
    async def conflict(request,exc):
        return JSONResponse({"detail":"Conflicting record or invalid reference"},status_code=409)
    @app.exception_handler(SQLAlchemyError)
    async def database_error(request,exc):
        log.warning("Database request failed (%s)",type(exc).__name__)
        return JSONResponse({"detail":"Database operation unavailable"},status_code=503)
    @app.get("/health/live")
    def liveness():return {"status":"alive"}
    @app.get("/health/ready")
    def readiness(response:Response):
        database=False
        if app.state.db_valid:
            try:check_database(engine);database=True
            except Exception:pass
        model=app.state.model is not None
        response.status_code=200 if database and model else 503
        return {"status":"ready" if database and model else "not_ready",
                "database":database,"experimental_model":model,"production_model_approved":False}
    app.include_router(router)
    return app

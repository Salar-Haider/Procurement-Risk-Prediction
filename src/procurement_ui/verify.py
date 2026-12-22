"""Run Phase 8 browser acceptance against a fresh, disposable local database."""
from datetime import datetime,timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import time
from uuid import uuid4
import httpx
from sqlalchemy import create_engine,text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session
from src.enterprise.bootstrap import create_organization
from src.enterprise.config import Settings
from src.enterprise.model_service import ModelService

def main():
    root=Path(__file__).resolve().parents[2]
    npm=shutil.which("npm.cmd" if os.name=="nt" else "npm")
    if not npm or not (root/"web/node_modules/@playwright/test").exists():
        print("Install UI test dependencies first: cd web; npm ci; npx playwright install chromium")
        return 1
    try:
        owner=make_url(os.environ["PRP_MIGRATION_DATABASE_URL"]);runtime=make_url(os.environ["PRP_DATABASE_URL"])
        settings=Settings.from_env()
        if owner.drivername!="postgresql+psycopg" or runtime.drivername!=owner.drivername or runtime.username!="prp_runtime" or (owner.host,owner.port,owner.query.get("host"))!=(runtime.host,runtime.port,runtime.query.get("host")) or not settings.trust_local_model or not settings.model_run:
            raise ValueError()
    except Exception:
        print("Configure Phase 6 database and trusted local model first.")
        return 1
    run=uuid4().hex[:12];name="prp_test_"+run
    out=Path(os.environ["PRP_DATA_ROOT"])/"data"/"processed"/"ui_verification"/run
    out.mkdir(parents=True,exist_ok=False)
    report={"run_id":run,"created_at_utc":datetime.now(timezone.utc).isoformat(),"model_run":settings.model_run,"status":"failed","production_model_approved":False}
    engine=create_engine(owner,hide_parameters=True,isolation_level="AUTOCOMMIT")
    created=False;server=None;start=time.perf_counter()
    try:
        with engine.connect() as c:
            report["postgresql_version"]=c.scalar(text("SHOW server_version"));c.execute(text(f'CREATE DATABASE "{name}"'));created=True
        env=dict(os.environ)
        env["PRP_MIGRATION_DATABASE_URL"]=owner.set(database=name).render_as_string(hide_password=False)
        env["PRP_DATABASE_URL"]=runtime.set(database=name).render_as_string(hide_password=False)
        env["PRP_LANGUAGE_ENABLED"]="0" # deterministic evidence paths; Phase 7B local model qualification separate.
        subprocess.run([sys.executable,"-m","alembic","-c","alembic-enterprise.ini","upgrade","head"],cwd=root,env=env,check=True)
        seed=create_engine(owner.set(database=name),hide_parameters=True)
        password=secrets.token_hex(18)
        try:
            for slug in ("phase8-test","phase8-other"):
                with Session(seed) as db:
                    create_organization(db,slug,"Disposable Test","admin",password);db.commit()
        finally:seed.dispose()
        model=ModelService.load(settings)
        profile,_=model.engine.demo_profiles()
        report["verified_model_version"]=model.version_id
        del model
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0));port=sock.getsockname()[1]
        env["PRP_TEST_URL"]=f"http://127.0.0.1:{port}"
        env["PRP_TEST_PASSWORD"]=password
        env["PRP_TEST_PROFILE"]=json.dumps(profile)
        env.pop("PRP_MIGRATION_DATABASE_URL")
        server=subprocess.Popen([sys.executable,"-m","uvicorn","src.procurement_ui.app:create_app","--factory","--host","127.0.0.1","--port",str(port),"--no-access-log","--no-proxy-headers"],env=env,cwd=root)
        for _ in range(160):
            if server.poll() is not None:raise RuntimeError("Server stopped")
            try:
                if httpx.get(env["PRP_TEST_URL"]+"/health/ready",timeout=3,trust_env=False).status_code==200:break
            except httpx.HTTPError:pass
            time.sleep(.5)
        else:raise RuntimeError("Server not ready")
        # Use npm as a native command on Windows; no shell interpolation or user input.
        command=[npm,"test","--","--reporter=line"]
        status=subprocess.run(command,env=env,cwd=root/"web",check=False).returncode
        report["playwright_exit_code"]=status
        report["status"]="passed" if status==0 else "failed"
    except Exception as exc:
        report["failure_type"]=type(exc).__name__
        print("Verification stopped:",type(exc).__name__)
    finally:
        if server:
            server.terminate()
            try:server.wait(timeout=20)
            except subprocess.TimeoutExpired:server.kill();server.wait()
        if created:
            try:
                with engine.connect() as c:c.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
                report["test_database_removed"]=True
            except Exception:
                report["test_database_removed"]=False;report["status"]="failed"
                print("Disposable database cleanup failed. Do not delete other databases.")
        engine.dispose()
    report["elapsed_seconds"]=round(time.perf_counter()-start,2)
    paths=[*Path(__file__).parent.glob("*.py"),*root.joinpath("web/src").glob("*.*"),*root.joinpath("web/dist").rglob("*"),*root.joinpath("web/tests").glob("*.ts"),root/"web/package-lock.json"]
    report["code_sha256"]={p.relative_to(root).as_posix():sha256(p.read_bytes()).hexdigest() for p in paths if p.is_file()}
    (out/"phase8_report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print("Phase 8 aggregate report:",out/"phase8_report.json")
    print("Share only this aggregate report. No production-model approval.")
    return 0 if report["status"]=="passed" else 1
if __name__=="__main__":raise SystemExit(main())

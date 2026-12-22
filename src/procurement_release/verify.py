"""Run integration tests in a freshly created disposable PostgreSQL database.

Never migrates, modifies, or drops the application database. Only generated test
database is dropped after the test process has exited.
"""
import argparse
from datetime import datetime,timezone
from hashlib import sha256
import json
from importlib.metadata import version
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from uuid import uuid4
from xml.etree import ElementTree as ET
from sqlalchemy import create_engine,text
from sqlalchemy.engine import make_url

def main():
    args=argparse.ArgumentParser(description=__doc__)
    args.add_argument("--real-model",action="store_true",help="Exercise own verified local model")
    a=args.parse_args()
    try:
        owner=make_url(os.environ.get("PRP_MIGRATION_DATABASE_URL",""))
        runtime=make_url(os.environ.get("PRP_DATABASE_URL",""))
    except Exception:
        args.error("Configure PostgreSQL owner and runtime connection URLs first")
    if owner.drivername!="postgresql+psycopg" or runtime.drivername!=owner.drivername or runtime.username!="prp_runtime":
        args.error("Configure separate owner/runtime PostgreSQL URLs")
    if (owner.host,owner.port,owner.query.get("host"))!=(runtime.host,runtime.port,runtime.query.get("host")):
        args.error("Both connections must target same configured server")
    if a.real_model and not (os.environ.get("PRP_TRUST_LOCAL_MODEL")=="1" and os.environ.get("PRP_DATA_ROOT") and os.environ.get("PRP_MODEL_RUN")):
        args.error("--real-model requires explicit trusted local model configuration")
    run=uuid4().hex[:12];name="prp_test_"+run
    eng=create_engine(owner,hide_parameters=True,isolation_level="AUTOCOMMIT")
    created=False;started=time.perf_counter();status=1
    report={"run_id":run,"created_at_utc":datetime.now(timezone.utc).isoformat(),"real_model_requested":a.real_model}
    try:
        with eng.connect() as con:
            server_version=con.scalar(text("SHOW server_version"))
            con.execute(text(f'CREATE DATABASE "{name}"'))
            created=True
        env=dict(os.environ)
        env.update(PRP_TEST_OWNER_URL=owner.set(database=name).render_as_string(hide_password=False),
                   PRP_TEST_RUNTIME_URL=runtime.set(database=name).render_as_string(hide_password=False),
                   PRP_TEST_REAL_MODEL="1" if a.real_model else "0",
                   OMP_NUM_THREADS="2",OPENBLAS_NUM_THREADS="2",MKL_NUM_THREADS="2",NUMEXPR_NUM_THREADS="2")
        env["PRP_MIGRATION_DATABASE_URL"]=env["PRP_TEST_OWNER_URL"]
        def alembic(*cmd):
            return subprocess.run([sys.executable,"-m","alembic","-c","alembic-enterprise.ini",*cmd],env=env,check=True)
        print("Migrating isolated disposable database...",flush=True)
        alembic("upgrade","head");alembic("upgrade","head");alembic("check")
        report["postgresql_version"]=server_version
        report["migration_and_schema_check"]="passed"
        with tempfile.TemporaryDirectory() as temp:
            xml=Path(temp)/"tests.xml"
            status=subprocess.run([sys.executable,"-m","pytest","-q","tests/test_enterprise_api.py",
                    "tests/test_receipt_intelligence.py","tests/test_receipt_models.py","tests/test_procurement_language.py","tests/test_language_api.py","tests/test_release_security.py","tests/test_ui_pdf.py","--junitxml",str(xml)],env=env).returncode
            if xml.is_file():
                root=ET.parse(xml).getroot()
                cases=list(root.iter("testcase"))
                report["tests"]={"total":len(cases),"failures":sum(x.find("failure") is not None for x in cases),
                        "errors":sum(x.find("error") is not None for x in cases),
                        "skipped":sum(x.find("skipped") is not None for x in cases)}
                report["real_model_test_passed"]=any(x.get("name")=="test_real_language_model_prediction_parity" and
                    all(x.find(k) is None for k in ("failure","error","skipped")) for x in cases)
        if status==0:
            alembic("downgrade","base");alembic("upgrade","head")
            report["disposable_downgrade_upgrade"]="passed"
            if a.real_model and report.get("real_model_test_passed"):
                from src.receipt_intelligence.artifacts import verify_artifacts
                *_,provenance=verify_artifacts(Path(os.environ["PRP_DATA_ROOT"]),os.environ["PRP_MODEL_RUN"])
                report["verified_model_provenance"]=provenance
        report["status"]="passed" if status==0 and (not a.real_model or report.get("real_model_test_passed")) else "failed"
    except Exception as exc:
        report["status"]="failed";report["failure_type"]=type(exc).__name__;status=1
        print("Verification stopped:",type(exc).__name__,flush=True)
    finally:
        if created:
            try:
                with eng.connect() as con:
                    con.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
                report["test_database_removed"]=True
            except Exception:
                report["test_database_removed"]=False
                report["status"]="failed";status=1
                print("Disposable database cleanup failed. Contact administrator; do not delete other databases.")
        eng.dispose()
    report["elapsed_seconds"]=round(time.perf_counter()-started,3)
    repo=Path(__file__).resolve().parents[2]
    files=[*Path(__file__).parent.glob("*.*"),repo/"tests/test_procurement_language.py",repo/"tests/test_language_api.py",repo/"tests/test_release_security.py",repo/"tests/test_ui_pdf.py",*repo.joinpath("scripts/phase9").glob("*.*"),*repo.joinpath("migrations").rglob("*.py"),
           repo/"tests/test_enterprise_api.py",repo/"requirements-enterprise.txt",repo/"alembic-enterprise.ini",
           repo/"compose.enterprise.yml",repo/"migrations/script.py.mako",*repo.joinpath("scripts/phase6").glob("*.*")]
    report["packages"]={name:version(name) for name in ("fastapi","pydantic","SQLAlchemy","alembic","psycopg","argon2-cffi","pytest")}
    report["code_sha256"]={x.relative_to(repo).as_posix():sha256(x.read_bytes()).hexdigest() for x in sorted(files)}
    out=Path(os.environ.get("PRP_DATA_ROOT",str(repo/"data")))/"data"/"processed"/"release_verification"/run
    out.mkdir(parents=True,exist_ok=False)
    (out/"phase9_report.json").write_text(json.dumps(report,indent=2,allow_nan=False),encoding="utf-8")
    print("Phase 9 aggregate report:",out/"phase9_report.json")
    print("Share only this aggregate report. No production-model approval.",flush=True)
    return 0 if status==0 and report.get("status")=="passed" else 1
if __name__=="__main__":raise SystemExit(main())

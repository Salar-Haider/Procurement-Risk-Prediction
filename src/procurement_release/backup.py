"""Owner-only backup and isolated restore rehearsal. Never overwrites a database."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
from uuid import uuid4
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from src.enterprise.app import REVISION

def connection():
    url=make_url(os.environ.get("PRP_MIGRATION_DATABASE_URL",""))
    if url.drivername!="postgresql+psycopg" or not url.database or url.username=="prp_runtime":
        raise ValueError("Dedicated database owner connection required")
    return url

def pg_command(tool,url,pg_bin=None,docker=False):
    env=dict(os.environ)
    for k in list(env):
        if k.startswith("PG") or k.startswith("PRP_"):
            env.pop(k)
    if docker:
        if url.host not in ("127.0.0.1","localhost") or url.port!=55432 or url.username!="prp_owner":
            raise ValueError("Docker mode is restricted to the existing Phase 6 local database")
        # The existing Phase 6 local container; never select another project.
        root=Path(os.environ["PRP_DATA_ROOT"])
        secret=root/"enterprise"/"phase6.env"
        prefix=["docker","compose","--project-name","prp_phase6","--env-file",str(secret),
                "-f","compose.enterprise.yml","exec","-T","postgres",tool]
        return prefix+["-U",url.username,"-d",url.database],env
    exe=str(Path(pg_bin)/tool) if pg_bin else tool
    env.update(PGHOST=url.host or "127.0.0.1",PGPORT=str(url.port or 5432),
               PGUSER=url.username or "",PGPASSWORD=url.password or "",PGDATABASE=url.database)
    return [exe],env

def backup(path,pg_bin=None,docker=False):
    url=connection()
    cmd,env=pg_command("pg_dump",url,pg_bin,docker)
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    # Exclusive creation; chmod is effective on POSIX; Windows uses inherited ACL.
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    try:
        with os.fdopen(fd,"wb") as stream:
            subprocess.run(cmd+["--format=custom"],stdout=stream,stderr=subprocess.DEVNULL,env=env,check=True)
        if path.stat().st_size<32:
            raise RuntimeError("Empty backup")
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    with path.open("rb") as stream:
        return {"bytes":path.stat().st_size,"sha256":hashlib.file_digest(stream,"sha256").hexdigest()}

def restore_rehearsal(path,pg_bin=None,docker=False,verify=None):
    source=connection()
    name="prp_restore_"+uuid4().hex[:12]
    engine=create_engine(source,isolation_level="AUTOCOMMIT",hide_parameters=True)
    created=False
    try:
        with engine.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{name}"'))
            created=True
        target=source.set(database=name)
        cmd,env=pg_command("pg_restore",target,pg_bin,docker)
        # Explicit database is necessary even when PGDATABASE is configured.
        if not docker: cmd+=["-d",name]
        with Path(path).open("rb") as stream:
            subprocess.run(cmd+["--exit-on-error","--single-transaction"],stdin=stream,
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env=env,check=True)
        restored=create_engine(target,hide_parameters=True)
        try:
            with restored.connect() as conn:
                if conn.scalar(text("SELECT version_num FROM alembic_version"))!=REVISION:
                    raise ValueError("Restored schema revision mismatch")
                from src.enterprise.models import TENANT_TABLES
                rows=conn.execute(text("SELECT relname,relrowsecurity,relforcerowsecurity FROM pg_class JOIN pg_namespace ON pg_namespace.oid=pg_class.relnamespace WHERE nspname='public' AND relkind='r'")).all()
                if not set(TENANT_TABLES)<={n for n,r,f in rows if r and f}:
                    raise ValueError("Restored RLS mismatch")
                # Count through explicit tenant contexts even if the owner has no BYPASSRLS.
                from src.enterprise.db import tenant_context
                orgs=conn.execute(text("SELECT id FROM organizations")).scalars().all()
                counts={table:0 for table in sorted(TENANT_TABLES)}
                for org in orgs:
                    tenant_context(conn,str(org))
                    for table in counts:
                        counts[table]+=conn.scalar(text(f'SELECT count(*) FROM "{table}" WHERE organization_id=:org'),{"org":org})
                counts["organizations"]=len(orgs)
                counts["model_versions"]=conn.scalar(text("SELECT count(*) FROM model_versions"))
            runtime=make_url(os.environ["PRP_DATABASE_URL"]).set(database=name)
            from src.enterprise.app import check_database
            rengine=create_engine(runtime,hide_parameters=True)
            try: check_database(rengine)
            finally: rengine.dispose()
            if verify: verify(target,runtime)
            # Runtime privileges, exact data and tenant boundaries can be exercised
            # using the callback in the dedicated verification harness.
            return {"status":"passed","schema":REVISION,"forced_rls":True,"counts":counts}
        finally:
            restored.dispose()
    finally:
        if created:
            with engine.connect() as conn:
                conn.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
        engine.dispose()

def main():
    import json
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=("backup","restore-rehearsal"));p.add_argument("path",type=Path)
    p.add_argument("--pg-bin");p.add_argument("--docker",action="store_true")
    a=p.parse_args()
    try:
        result=backup(a.path,a.pg_bin,a.docker) if a.action=="backup" else restore_rehearsal(a.path,a.pg_bin,a.docker)
        print(json.dumps(result,indent=2))
    except Exception as exc:
        print("Backup operation stopped:",type(exc).__name__)
        return 1
    return 0
if __name__=="__main__":raise SystemExit(main())

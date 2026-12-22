"""Dry-run by default: tenant-scoped purge of expired session rows only."""
import argparse
from datetime import datetime, timedelta, timezone
from sqlalchemy import create_engine, select, delete, func
from sqlalchemy.orm import Session
from src.enterprise.db import tenant_context
from src.enterprise.models import Organization, AuthSession
from .backup import connection

def cleanup(slug, days=30, apply=False):
    if days<30: raise ValueError("Minimum session retention is 30 days")
    engine=create_engine(connection(),hide_parameters=True)
    try:
        with Session(engine) as db:
            org=db.scalar(select(Organization).where(Organization.slug==slug))
            if not org: raise ValueError("Unknown organization")
            tenant_context(db,org.id)
            cutoff=datetime.now(timezone.utc)-timedelta(days=days)
            predicate=(AuthSession.organization_id==org.id,AuthSession.expires_at<cutoff)
            count=db.scalar(select(func.count(AuthSession.id)).where(*predicate))
            if apply:
                count=db.execute(delete(AuthSession).where(*predicate)).rowcount
                db.commit()
            return count
    finally:engine.dispose()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--org",required=True);p.add_argument("--days",type=int,default=30)
    p.add_argument("--apply",action="store_true")
    a=p.parse_args()
    try:
        n=cleanup(a.org,a.days,a.apply)
        print(("Deleted" if a.apply else "Eligible (dry run):"),n)
    except Exception as exc:
        print("Retention stopped:",type(exc).__name__);return 1
    return 0
if __name__=="__main__":raise SystemExit(main())

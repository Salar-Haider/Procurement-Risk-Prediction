"""Explicit tenant context; transaction-local PostgreSQL RLS setting."""
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker
from fastapi import HTTPException
from .models import AuditEvent

def create_database(url):
    engine = create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=2,
                           pool_timeout=15, hide_parameters=True, connect_args={"connect_timeout":5})
    return engine, sessionmaker(bind=engine,expire_on_commit=False,autoflush=False)

def tenant_context(db, org):
    # Bound value; transaction-local setting clears on commit/rollback and pool reuse.
    db.execute(text("SELECT set_config('prp.organization_id', :org, true)"), {"org":org})

def get_owned(db, model, org, identifier, lock=False):
    q=select(model).where(model.organization_id==org,model.id==identifier)
    if lock: q=q.with_for_update()
    row=db.scalar(q)
    if row is None: raise HTTPException(404,"Resource not found")
    return row

def audit(db, principal, action, resource_id):
    db.add(AuditEvent(organization_id=principal.organization_id,actor_id=principal.user_id,
                      action=action,resource_id=str(resource_id)))

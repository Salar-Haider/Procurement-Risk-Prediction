"""Offline administrator provisioning. No open signup, no default credential."""
from argparse import ArgumentParser
from getpass import getpass
import os
from sqlalchemy import create_engine,select
from sqlalchemy.orm import Session
from .db import tenant_context
from .models import Organization,User,AuditEvent
from .schemas import Login,NewUser,Name
from .security import hash_password
from pydantic import TypeAdapter

def create_organization(db,slug,name,username,password):
    normalized=Login(organization=slug,username=username,password=password)
    name=TypeAdapter(Name).validate_python(name)
    user=NewUser(username=username,password=password,role="administrator")
    if db.scalar(select(Organization).where(Organization.slug==normalized.organization)):
        raise ValueError("Organization already exists; use its administrator account")
    o=Organization(slug=normalized.organization,name=name);db.add(o);db.flush()
    tenant_context(db,o.id)
    u=User(organization_id=o.id,username=user.username,password_hash=hash_password(user.password),
           role="administrator",active=True);db.add(u);db.flush()
    db.add(AuditEvent(organization_id=o.id,actor_id=u.id,action="organization.bootstrapped",resource_id=o.id))
    db.flush()
    return o.id

def main():
    p=ArgumentParser(description=__doc__)
    p.add_argument("--org",required=True);p.add_argument("--name",required=True);p.add_argument("--username",required=True)
    a=p.parse_args()
    url=os.environ.get("PRP_MIGRATION_DATABASE_URL","")
    if not url.startswith("postgresql+psycopg://"):p.error("Set owner migration database URL")
    secret=getpass("New administrator password (12+ characters): ")
    if secret!=getpass("Confirm password: "):p.error("Passwords do not match")
    engine=create_engine(url,hide_parameters=True)
    try:
        with Session(engine) as db:
            create_organization(db,a.org,a.name,a.username,secret);db.commit()
        print("Organization and administrator created. Use /api/v1/auth/login.")
    except Exception as exc:
        print(f"Bootstrap failed ({type(exc).__name__}); check the arguments and database. No password printed.")
        return 1
    finally:engine.dispose()
    return 0
if __name__=="__main__":raise SystemExit(main())

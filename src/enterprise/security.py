"""Argon2id credentials and opaque, expiring, revocable bearer sessions."""
from collections import OrderedDict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hashlib
import secrets
import threading
import time
from uuid import UUID
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError, InvalidHashError
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from .db import tenant_context
from .models import AuthSession, Organization, User
from .schemas import Login

hasher=PasswordHasher(time_cost=3,memory_cost=65536,parallelism=2)
DUMMY_HASH=hasher.hash(secrets.token_urlsafe(32))
bearer=HTTPBearer(auto_error=False)
HASH_LOCK=threading.BoundedSemaphore(2)
SESSION_HOURS=8

def hash_password(password):
    with HASH_LOCK: return hasher.hash(password)

def verify_password(encoded,password):
    with HASH_LOCK:
        try: return hasher.verify(encoded,password)
        except (VerificationError,InvalidHashError): return False

def token_hash(raw): return hashlib.sha256(raw.encode()).hexdigest()

@dataclass(frozen=True)
class Principal:
    organization_id: str
    user_id: str
    username: str
    role: str
    session_id: str

class LoginLimiter:
    """Per-peer local defense; production deployment needs distributed limits."""
    def __init__(self):
        self.lock=threading.Lock()
        self.entries=OrderedDict()
    def check(self, peer):
        now=time.monotonic()
        with self.lock:
            # Retain only current 60-second windows; bounded dictionary, fail closed
            # at capacity rather than evicting an active attacker window.
            for k,(t,_) in list(self.entries.items()):
                if now-t>=60: self.entries.pop(k,None)
            if peer not in self.entries and len(self.entries)>=4096:
                raise HTTPException(429,"Too many login attempts",headers={"Retry-After":"60"})
            start,n=self.entries.get(peer,(now,0))
            if n>=8: raise HTTPException(429,"Too many login attempts",headers={"Retry-After":"60"})
            self.entries[peer]=(start,n+1)

def db_session(request:Request):
    if not request.app.state.db_valid:
        raise HTTPException(503,"Database startup verification required")
    with request.app.state.session_factory() as db:
        try: yield db
        finally: db.rollback()

def unauthorized():
    return HTTPException(401,"Invalid or expired credentials",headers={"WWW-Authenticate":"Bearer"})

def login(db, req:Login):
    org=db.scalar(select(Organization).where(Organization.slug==req.organization))
    user=None
    if org:
        tenant_context(db,org.id)
        user=db.scalar(select(User).where(User.organization_id==org.id,User.username==req.username))
    valid=verify_password(user.password_hash if user else DUMMY_HASH,req.password)
    if not user or not valid or not user.active: raise unauthorized()
    # Store only a digest; the org prefix identifies the RLS scope, not authority.
    raw=f"{org.id}.{secrets.token_urlsafe(32)}"
    expires=datetime.now(timezone.utc)+timedelta(hours=SESSION_HOURS)
    session=AuthSession(organization_id=org.id,user_id=user.id,token_hash=token_hash(raw),
                        expires_at=expires,revoked=False)
    db.add(session)
    db.flush()
    return raw,session,Principal(org.id,user.id,user.username,user.role,session.id)

def principal(credentials:HTTPAuthorizationCredentials | None=Depends(bearer), db=Depends(db_session)):
    if credentials is None: raise unauthorized()
    raw=credentials.credentials
    try:
        scope,secret=raw.split(".",1)
        org=str(UUID(scope))
        if scope!=org or len(secret)!=43 or len(raw)!=80: raise ValueError()
    except (ValueError,AttributeError): raise unauthorized()
    tenant_context(db,org)
    session=db.scalar(select(AuthSession).where(AuthSession.organization_id==org,
        AuthSession.token_hash==token_hash(raw),AuthSession.revoked.is_(False),
        AuthSession.expires_at>datetime.now(timezone.utc)))
    if not session: raise unauthorized()
    user=db.scalar(select(User).where(User.organization_id==org,User.id==session.user_id,User.active.is_(True)))
    if not user: raise unauthorized()
    return Principal(org,user.id,user.username,user.role,session.id)

def require(*roles):
    def guard(p:Principal=Depends(principal)):
        if p.role not in roles: raise HTTPException(403,"Insufficient role")
        return p
    return guard

writer=require("administrator","analyst")
admin=require("administrator")

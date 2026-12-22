"""PostgreSQL schema. Composite tenant foreign keys prevent cross-org references."""
from uuid import uuid4
from sqlalchemy import (Boolean, CheckConstraint, Date, DateTime, ForeignKey, ForeignKeyConstraint,
                        Index, Integer, String, Text, UniqueConstraint, Uuid, func)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

def uid(): return str(uuid4())

class Base(DeclarativeBase): pass

class Identity:
    id: Mapped[str] = mapped_column(Uuid(as_uuid=False), primary_key=True, default=uid)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

class Tenant(Identity):
    organization_id: Mapped[str] = mapped_column(Uuid(as_uuid=False), ForeignKey("organizations.id"), nullable=False)

def tenant_unique(name): return UniqueConstraint("organization_id", "id", name=f"uq_{name}_tenant_id")
def tenant_fk(column, table, name):
    return ForeignKeyConstraint(["organization_id",column], [f"{table}.organization_id",f"{table}.id"], name=f"fk_{name}")

class Organization(Identity, Base):
    __tablename__ = "organizations"
    slug: Mapped[str] = mapped_column(String(64), unique=True)
    name: Mapped[str] = mapped_column(String(180))

class User(Tenant, Base):
    __tablename__ = "users"
    username: Mapped[str] = mapped_column(String(120))
    password_hash: Mapped[str] = mapped_column(Text)
    role: Mapped[str] = mapped_column(String(20))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    __table_args__ = (tenant_unique("users"), UniqueConstraint("organization_id","username", name="uq_users_org_username"),
                      CheckConstraint("role in ('administrator','analyst','reviewer')",name="ck_user_role"))

class AuthSession(Tenant, Base):
    __tablename__ = "auth_sessions"
    user_id: Mapped[str] = mapped_column(Uuid(as_uuid=False))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[object] = mapped_column(DateTime(timezone=True))
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)
    __table_args__ = (tenant_unique("auth_sessions"), tenant_fk("user_id","users","auth_user"),
                      Index("ix_auth_user","organization_id","user_id"))

class Supplier(Tenant, Base):
    __tablename__ = "suppliers"
    reference: Mapped[str] = mapped_column(String(100))
    name: Mapped[str] = mapped_column(String(180))
    __table_args__ = (tenant_unique("suppliers"),UniqueConstraint("organization_id","reference",name="uq_supplier_ref"))

class Contract(Tenant, Base):
    __tablename__ = "contracts"
    supplier_id: Mapped[str] = mapped_column(Uuid(as_uuid=False))
    reference: Mapped[str] = mapped_column(String(100))
    title: Mapped[str] = mapped_column(String(180))
    original_due_date: Mapped[object | None] = mapped_column(Date,nullable=True)
    __table_args__ = (tenant_unique("contracts"),tenant_fk("supplier_id","suppliers","contract_supplier"),
                      UniqueConstraint("organization_id","reference",name="uq_contract_ref"),
                      UniqueConstraint("organization_id","supplier_id","id",name="uq_contract_supplier_id"))

class PurchaseOrder(Tenant, Base):
    __tablename__ = "purchase_orders"
    supplier_id: Mapped[str] = mapped_column(Uuid(as_uuid=False))
    contract_id: Mapped[str | None] = mapped_column(Uuid(as_uuid=False), nullable=True)
    reference: Mapped[str] = mapped_column(String(100))
    item_description: Mapped[str] = mapped_column(String(300))
    decision_date: Mapped[object] = mapped_column(Date)
    __table_args__ = (tenant_unique("purchase_orders"),tenant_fk("supplier_id","suppliers","order_supplier"),
        ForeignKeyConstraint(["organization_id","supplier_id","contract_id"],
                             ["contracts.organization_id","contracts.supplier_id","contracts.id"],name="fk_order_contract_supplier"),
        UniqueConstraint("organization_id","reference",name="uq_order_ref"),
        Index("ix_order_supplier","organization_id","supplier_id"))

class ModelVersion(Base):
    __tablename__ = "model_versions"
    id: Mapped[str] = mapped_column(String(64),primary_key=True)
    provenance: Mapped[dict] = mapped_column(JSONB)
    created_at: Mapped[object] = mapped_column(DateTime(timezone=True),server_default=func.now())

class Assessment(Tenant, Base):
    __tablename__ = "assessments"
    order_id: Mapped[str] = mapped_column(Uuid(as_uuid=False))
    created_by: Mapped[str] = mapped_column(Uuid(as_uuid=False))
    model_version_id: Mapped[str] = mapped_column(String(64),ForeignKey("model_versions.id"))
    status: Mapped[str] = mapped_column(String(50))
    input_snapshot: Mapped[dict] = mapped_column(JSONB)
    result: Mapped[dict] = mapped_column(JSONB)
    idempotency_key: Mapped[str | None] = mapped_column(String(160),nullable=True)
    request_digest: Mapped[str] = mapped_column(String(64))
    __table_args__ = (tenant_unique("assessments"),tenant_fk("order_id","purchase_orders","assessment_order"),
        tenant_fk("created_by","users","assessment_user"),
        UniqueConstraint("organization_id","idempotency_key",name="uq_assessment_idempotency"),
        CheckConstraint("status in ('experimental_conditional_estimate','insufficient_evidence')",name="ck_assessment_status"),
        Index("ix_assessment_org_created","organization_id","created_at"),
        Index("ix_assessment_order","organization_id","order_id"))

class Scenario(Tenant, Base):
    __tablename__ = "scenarios"
    assessment_id: Mapped[str] = mapped_column(Uuid(as_uuid=False))
    created_by: Mapped[str] = mapped_column(Uuid(as_uuid=False))
    profile: Mapped[dict] = mapped_column(JSONB)
    result: Mapped[dict] = mapped_column(JSONB)
    __table_args__ = (tenant_unique("scenarios"),tenant_fk("assessment_id","assessments","scenario_assessment"),
        tenant_fk("created_by","users","scenario_user"),Index("ix_scenario_assessment","organization_id","assessment_id"))

class Outcome(Tenant, Base):
    __tablename__ = "outcomes"
    order_id: Mapped[str] = mapped_column(Uuid(as_uuid=False))
    created_by: Mapped[str] = mapped_column(Uuid(as_uuid=False))
    kind: Mapped[str] = mapped_column(String(40))
    observed_date: Mapped[object] = mapped_column(Date)
    evidence_reference: Mapped[str] = mapped_column(String(300))
    note: Mapped[str | None] = mapped_column(String(500),nullable=True)
    __table_args__ = (tenant_unique("outcomes"),tenant_fk("order_id","purchase_orders","outcome_order"),
        tenant_fk("created_by","users","outcome_user"),Index("ix_outcome_order","organization_id","order_id"),
        CheckConstraint("kind in ('first_erp_receipt','complete_physical_delivery','quality_observation','contract_breach_observation','cost_observation')",name="ck_outcome_kind"))

class AuditEvent(Tenant, Base):
    __tablename__ = "audit_events"
    actor_id: Mapped[str] = mapped_column(Uuid(as_uuid=False))
    action: Mapped[str] = mapped_column(String(64))
    resource_id: Mapped[str] = mapped_column(String(80))
    __table_args__ = (tenant_unique("audit_events"),tenant_fk("actor_id","users","audit_actor"),
                      Index("ix_audit_org_created","organization_id","created_at"))

class Batch(Tenant, Base):
    __tablename__ = "batches"
    created_by: Mapped[str] = mapped_column(Uuid(as_uuid=False))
    model_version_id: Mapped[str] = mapped_column(String(64),ForeignKey("model_versions.id"))
    content_sha256: Mapped[str] = mapped_column(String(64))
    __table_args__ = (tenant_unique("batches"),tenant_fk("created_by","users","batch_user"),
                      UniqueConstraint("organization_id","content_sha256","model_version_id",name="uq_batch_content"))

class BatchRow(Tenant, Base):
    __tablename__ = "batch_rows"
    batch_id: Mapped[str] = mapped_column(Uuid(as_uuid=False))
    row_number: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20))
    input_snapshot: Mapped[dict | None] = mapped_column(JSONB,nullable=True)
    error: Mapped[str | None] = mapped_column(String(160),nullable=True)
    attempts: Mapped[int] = mapped_column(Integer,default=0)
    assessment_id: Mapped[str | None] = mapped_column(Uuid(as_uuid=False),nullable=True)
    __table_args__ = (tenant_unique("batch_rows"),tenant_fk("batch_id","batches","row_batch"),
        tenant_fk("assessment_id","assessments","row_assessment"),
        UniqueConstraint("organization_id","batch_id","row_number",name="uq_batch_row"),
        CheckConstraint("status in ('pending','invalid','succeeded','failed')",name="ck_batch_row_status"),
        Index("ix_batch_rows_status","organization_id","batch_id","status"))

TENANT_TABLES = ("users","auth_sessions","suppliers","contracts","purchase_orders","assessments",
                 "scenarios","outcomes","audit_events","batches","batch_rows")

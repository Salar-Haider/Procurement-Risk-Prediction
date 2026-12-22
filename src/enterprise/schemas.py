"""Shared API contracts: only Phase 5 registered features are predictive."""
from datetime import date, datetime
from typing import Annotated, Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator, field_validator

Role = Literal["administrator","analyst","reviewer"]
Short = Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=100)]
Name = Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=180)]
Username = Annotated[str,StringConstraints(strip_whitespace=True,to_lower=True,pattern=r"^[a-z0-9][a-z0-9._@+-]{2,119}$")]
Slug = Annotated[str,StringConstraints(strip_whitespace=True,to_lower=True,pattern=r"^[a-z0-9][a-z0-9-]{1,63}$")]
Password = Annotated[str,StringConstraints(min_length=12,max_length=128)]
Cat = Annotated[str,StringConstraints(min_length=1,max_length=256)]
Count=Annotated[int,Field(strict=True,ge=0,le=10**9)]
Rate=Annotated[float,Field(strict=True,ge=0,le=1,allow_inf_nan=False)]
Days=Annotated[float,Field(strict=True,gt=0,le=90,allow_inf_nan=False)]

class Strict(BaseModel):
    model_config=ConfigDict(extra="forbid",str_max_length=500)

class Login(Strict):
    organization: Slug
    username: Username
    password: Annotated[str,StringConstraints(min_length=1,max_length=128)]

class NewUser(Strict):
    username: Username
    password: Password
    role: Role

class UserChange(Strict):
    role: Role
    active: bool = Field(strict=True)

class UserInfo(Strict):
    id: UUID
    username: str
    role: Role
    active: bool
    created_at: datetime

class Token(Strict):
    access_token: str
    token_type: Literal["bearer"]="bearer"
    expires_at: datetime

class Me(Strict):
    user_id: UUID
    organization_id: UUID
    role: Role
    username: str

class SupplierCreate(Strict):
    reference: Short
    name: Name
class SupplierView(SupplierCreate):
    id: UUID
    created_at: datetime

class ContractCreate(Strict):
    supplier_id: UUID
    reference: Short
    title: Name
    original_due_date: date | None = None
class ContractView(ContractCreate):
    id: UUID
    created_at: datetime

class OrderCreate(Strict):
    supplier_id: UUID
    contract_id: UUID | None = None
    reference: Short
    item_description: Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=300)]
    decision_date: date
class OrderView(OrderCreate):
    id: UUID
    created_at: datetime

class OutcomeCreate(Strict):
    kind: Literal["first_erp_receipt","complete_physical_delivery","quality_observation","contract_breach_observation","cost_observation"]
    observed_date: date
    evidence_reference: Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=300)]
    note: str | None = None
class OutcomeView(OutcomeCreate):
    id: UUID
    order_id: UUID
    created_at: datetime

class ReceiptProfile(Strict):
    prior_orders: Count
    prior_receipts_90: Count
    prior_mean_days_90: Days | None
    prior_late30_rate_90: Rate | None
    prior_late60_rate_90: Rate | None
    workflow: Cat | None
    spend_area: Cat | None
    sub_spend_area: Cat | None
    document_type: Cat | None
    item_type: Cat | None
    document_category: Cat | None
    gr_based_invoice: Cat | None

    @model_validator(mode="after")
    def coherent(self):
        from src.receipt_intelligence.policy import validate_profile
        validate_profile(self.model_dump())
        return self

class AssessmentCreate(Strict):
    order_id: UUID
    history_cutoff_date: date
    # Explicit user attestation; not independent verification of source provenance.
    source_attested: Literal[True]
    profile: ReceiptProfile
    @field_validator("source_attested",mode="before")
    @classmethod
    def explicit_attestation(cls,v):
        if v is not True: raise ValueError("Explicit true attestation required")
        return v

class ScenarioCreate(Strict):
    hypothetical: Literal[True]
    profile: ReceiptProfile
    @field_validator("hypothetical",mode="before")
    @classmethod
    def explicit_scenario(cls,v):
        if v is not True: raise ValueError("Explicit hypothetical confirmation required")
        return v

AssessmentStatus = Literal["experimental_conditional_estimate","insufficient_evidence"]
class AssessmentResult(Strict):
    status: AssessmentStatus
    conditional_definition: str
    model_version: dict
    rule_version: str
    input: ReceiptProfile
    support: dict
    conditional_after30_probability: Rate | None
    conditional_receipt_duration: dict | None
    probability_explanation: dict | None
    raw_logit_diagnostic: dict | None
    supplier_history: dict
    recommendations: list[dict]
    unavailable: dict[str,str]
    limitations: list[str]

    @model_validator(mode="after")
    def no_unqualified_score(self):
        from src.receipt_intelligence.policy import CONDITION, UNAVAILABLE
        if self.conditional_definition!=CONDITION or self.unavailable!=UNAVAILABLE:
            raise ValueError("Unsupported risk definition or unavailable dimensions")
        permitted=self.status=="experimental_conditional_estimate"
        for value in (self.conditional_after30_probability,self.conditional_receipt_duration,
                      self.probability_explanation,self.raw_logit_diagnostic):
            if (value is not None)!=permitted:
                raise ValueError("Inconsistent availability of model outputs")
        if self.support.get("eligible") is not permitted:
            raise ValueError("Inconsistent evidence support")
        return self

class AssessmentView(Strict):
    id: UUID
    order_id: UUID
    model_version_id: str
    created_at: datetime
    status: AssessmentStatus
    input_snapshot: dict
    result: AssessmentResult

class AssessmentSummary(Strict):
    id: UUID
    order_id: UUID
    model_version_id: str
    created_at: datetime
    status: AssessmentStatus

class ScenarioResult(Strict):
    baseline_assessment_id: UUID
    baseline: AssessmentResult
    scenario: AssessmentResult
    changed_values: dict
    conditional_after30_delta_percentage_points: float | None
    conditional_duration_delta_days: float | None
    comparison_status: Literal["experimental","insufficient_evidence"]
    interpretation: str

class ScenarioView(Strict):
    id: UUID
    assessment_id: UUID
    created_at: datetime
    result: ScenarioResult

class BatchRowView(Strict):
    row_number: int
    status: Literal["pending","invalid","succeeded","failed"]
    error: str | None
    attempts: int
    assessment_id: UUID | None
    input_preview: AssessmentCreate | None

class BatchView(Strict):
    id: UUID
    created_at: datetime
    model_version_id: str
    counts: dict[str,int]
    rows: list[BatchRowView]

class BatchStep(Strict):
    limit: int = Field(default=5,strict=True,ge=1,le=10)

"""Tenant-scoped assessment and scenario persistence; immutable snapshots."""
from copy import deepcopy
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from .db import get_owned,audit
from .models import Assessment, PurchaseOrder, Scenario
from .schemas import AssessmentCreate, ScenarioResult
from .model_service import digest

def view(row,fields):
    return {c:getattr(row,c) for c in fields}

def assessment_view(row):
    return view(row,("id","order_id","model_version_id","created_at","status","input_snapshot","result"))

def scenario_view(row):
    return view(row,("id","assessment_id","created_at","result"))

def prepare_input(db,p,request:AssessmentCreate):
    order=get_owned(db,PurchaseOrder,p.organization_id,str(request.order_id))
    if request.history_cutoff_date!=order.decision_date:
        raise HTTPException(422,"History cutoff must equal order decision date; exclude all same-day events/current document")
    # Store order metadata as it existed at submission; only registered profile enters model.
    snapshot=request.model_dump(mode="json")
    snapshot["order"]={"reference":order.reference,"supplier_id":order.supplier_id,
                       "contract_id":order.contract_id,"decision_date":order.decision_date.isoformat(),
                       "item_description":order.item_description}
    return snapshot

def safe_predict(model,profile):
    try:
        return model.predict(profile)
    except Exception as exc:
        # No model exceptions, feature values, or local paths in HTTP response.
        raise HTTPException(503,"Experimental model could not complete this assessment") from None

def save_assessment(db,p,request,model,key=None):
    snapshot=prepare_input(db,p,request)
    fingerprint=digest(snapshot)
    def existing():
        if not key: return None
        return db.scalar(select(Assessment).where(Assessment.organization_id==p.organization_id,Assessment.idempotency_key==key))
    def check(old):
        if old.request_digest!=fingerprint or old.model_version_id!=model.version_id:
            raise HTTPException(409,"Idempotency key already used with different input or model")
        return old
    old=existing()
    if old: return check(old)
    model.register(db)
    result=safe_predict(model,snapshot["profile"])
    row=Assessment(organization_id=p.organization_id,order_id=str(request.order_id),
                   created_by=p.user_id,model_version_id=model.version_id,status=result["status"],
                   input_snapshot=snapshot,result=result,idempotency_key=key,request_digest=fingerprint)
    try:
        # Database uniqueness protects concurrent duplicate requests.
        with db.begin_nested():
            db.add(row)
            db.flush()
            audit(db,p,"assessment.created",row.id)
            db.flush()
    except IntegrityError:
        old=existing()
        if old: return check(old)
        raise
    return row

def save_scenario(db,p,baseline_id,request,model):
    baseline=get_owned(db,Assessment,p.organization_id,baseline_id)
    if baseline.model_version_id!=model.version_id:
        raise HTTPException(409,"Original model not active; scenario must use identical model version")
    before=deepcopy(baseline.result)
    profile=request.profile.model_dump(mode="json")
    after=safe_predict(model,profile)
    changes={k:{"baseline":v,"scenario":profile[k]} for k,v in before["input"].items() if v!=profile[k]}
    available=(before["status"]==after["status"]=="experimental_conditional_estimate")
    comp=ScenarioResult.model_validate({
        "baseline_assessment_id":baseline.id,"baseline":before,"scenario":after,"changed_values":changes,
        "conditional_after30_delta_percentage_points":100*(after["conditional_after30_probability"]-before["conditional_after30_probability"]) if available else None,
        "conditional_duration_delta_days":after["conditional_receipt_duration"]["days"]-before["conditional_receipt_duration"]["days"] if available else None,
        "comparison_status":"experimental" if available else "insufficient_evidence",
        "interpretation":"Hypothetical alternative complete profile, not an intervention or causal change. Do not alter factual supplier histories to manufacture lower risk."
    }).model_dump(mode="json")
    row=Scenario(organization_id=p.organization_id,assessment_id=baseline.id,created_by=p.user_id,
                 profile=profile,result=comp)
    db.add(row);db.flush();audit(db,p,"scenario.created",row.id)
    return row

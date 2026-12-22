"""Additive Phase 7 API factory; Phase 6 scoring remains the only prediction path."""
import os
from pathlib import Path
from fastapi.responses import HTMLResponse
from typing import Annotated
from uuid import UUID
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, StringConstraints
from src.enterprise.app import create_app as enterprise_app
from src.enterprise.db import get_owned
from src.enterprise.models import Assessment, PurchaseOrder
from src.enterprise.security import Principal, db_session, principal, writer
from src.enterprise.schemas import AssessmentCreate
from src.enterprise.services import prepare_input
from .client import Ollama
from .extraction import draft
from .report import report, Style

router=APIRouter(prefix="/api/v1/language",tags=["Local language assistance"])


class ExtractRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    narrative: Annotated[str,StringConstraints(strip_whitespace=True,min_length=1,max_length=2500)]
    order_id: UUID | None = None


class ReportRequest(BaseModel):
    model_config=ConfigDict(extra="forbid")
    style: Style = "executive"


@router.get("/status")
def status(request:Request,p:Principal=Depends(principal)):
    client=request.app.state.language
    return {"enabled":client.enabled,"configured_model":client.model,
            "installed":client.model in client.inventory() if client.enabled else False,
            "qualification":"human-reviewed experimental assistance; run local benchmark",
            "predictive_scoring":"unchanged Phase 6 ML; no language model scores"}


@router.post("/extract")
def extract(body:ExtractRequest,request:Request,p:Principal=Depends(writer),db=Depends(db_session)):
    cutoff=None
    if body.order_id:
        cutoff=get_owned(db,PurchaseOrder,p.organization_id,str(body.order_id)).decision_date.isoformat()
    # Release tenant-scoped transaction before potentially slow Ollama call.
    db.rollback()
    result=draft(body.narrative,cutoff,request.app.state.language)
    result["order_id"]=str(body.order_id) if body.order_id else None
    return result


@router.post("/review")
def review(body:AssessmentCreate,p:Principal=Depends(writer),db=Depends(db_session)):
    # Same Pydantic schema and persisted-order cutoff checks as /assessments.
    prepare_input(db,p,body)
    return {"validated_request":body.model_dump(mode="json"),"assessment_created":False,
            "next":"Submit the reviewed request to POST /api/v1/assessments."}


@router.post("/assessments/{assessment_id}/summary")
def summarize(assessment_id:UUID,body:ReportRequest,request:Request,
              p:Principal=Depends(principal),db=Depends(db_session)):
    stored=get_owned(db,Assessment,p.organization_id,str(assessment_id)).result
    db.rollback()
    result=report(stored,request.app.state.language,body.style)
    result["assessment_id"]=str(assessment_id)
    return result


def create_app(settings=None,model_factory=None,language=None):
    app=enterprise_app(settings,model_factory)
    app.state.language=language or Ollama(os.environ.get("PRP_OLLAMA_MODEL","llama3.2:3b"),
                                        enabled=os.environ.get("PRP_LANGUAGE_ENABLED","0")=="1")
    app.include_router(router)
    @app.get("/language-workbench",response_class=HTMLResponse,include_in_schema=False)
    def workbench():
        return HTMLResponse(Path(__file__).with_name("workbench.html").read_text(encoding="utf-8"),
            headers={"Content-Security-Policy":"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'"})
    return app

"""Same-origin frontend and tenant-scoped read-only analytics. No new scoring."""
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy import Float, and_, cast, case, func, select
from src.enterprise.db import audit, get_owned
from src.enterprise.models import Assessment as A, PurchaseOrder as O, Supplier as S, Contract
from src.enterprise.security import Principal, principal, db_session
from src.procurement_language.app import create_app as language_app
from .pdf import assessment_pdf

router = APIRouter(prefix="/api/v1/ui", tags=["Workspace analytics"])
P = cast(A.result["conditional_after30_probability"].astext, Float)
SCORED = A.status == "experimental_conditional_estimate"

def bounds(p, start, end):
    if start and end and start > end:
        raise HTTPException(422, "Start date must not follow end date")
    rules = [A.organization_id == p.organization_id]
    if start: rules.append(A.created_at >= datetime.combine(start, time.min, timezone.utc))
    if end:
        if end == date.max: raise HTTPException(422, "End date outside supported range")
        rules.append(A.created_at < datetime.combine(end + timedelta(days=1), time.min, timezone.utc))
    return rules

def joined(q):
    return q.select_from(A).join(O, and_(A.order_id == O.id, A.organization_id == O.organization_id)).join(
        S, and_(O.supplier_id == S.id, O.organization_id == S.organization_id))

def history_rows(db, rules, limit, offset=0):
    q = joined(select(A.id, A.created_at, A.status, A.model_version_id, O.id.label("order_id"),
        O.reference.label("order_reference"), S.id.label("supplier_id"), S.name.label("supplier_name"),
        case((SCORED, P), else_=None).label("probability"),
        case((SCORED, cast(A.result["conditional_receipt_duration"]["days"].astext, Float)), else_=None).label("days")))
    return [dict(r) for r in db.execute(q.where(*rules).order_by(A.created_at.desc(), A.id).limit(limit).offset(offset)).mappings()]

@router.get("/overview")
def overview(start: date | None = None, end: date | None = None, p: Principal = Depends(principal), db=Depends(db_session)):
    rules = bounds(p, start, end)
    total, scored, average = db.execute(select(func.count(A.id), func.count(A.id).filter(SCORED),
        func.avg(P).filter(SCORED)).where(*rules)).one()
    bins = []
    for i in range(5):
        b = [SCORED, P >= i/5, P < (i+1)/5 if i<4 else P <= 1]
        bins.append(func.count(A.id).filter(*b))
    counts = db.execute(select(*bins).where(*rules)).one()
    # UTC monthly buckets, latest 24 recorded months in selected scope.
    month = func.date_trunc("month", func.timezone("UTC", A.created_at))
    months = db.execute(select(month.label("month"), func.count(A.id).label("total"),
        func.count(A.id).filter(SCORED).label("scored")).where(*rules).group_by(month).order_by(month.desc()).limit(24)).all()
    def count(m): return db.scalar(select(func.count(m.id)).where(m.organization_id == p.organization_id))
    return {"total":total,"scored":scored,"insufficient":total-scored,"average_probability":average,
        "suppliers":count(S),"orders":count(O),"contracts":count(Contract),
        "distribution":[{"band":f"{20*i}–{20*(i+1)}%","count":counts[i]} for i in range(5)],
        "months":[{"month":r.month.strftime("%Y-%m"),"total":r.total,"scored":r.scored,"insufficient":r.total-r.scored} for r in reversed(months)],
        "recent":history_rows(db,rules,8),"timezone":"UTC"}

@router.get("/history")
def history(start: date | None = None, end: date | None = None,
            status: Literal["experimental_conditional_estimate","insufficient_evidence"] | None = None,
            supplier_id: UUID | None = None, search: Annotated[str, Query(max_length=100)] = "",
            limit: Annotated[int, Query(ge=1,le=100)] = 25,
            offset: Annotated[int, Query(ge=0,le=100000)] = 0,
            p: Principal = Depends(principal), db=Depends(db_session)):
    rules = bounds(p,start,end)
    if status: rules.append(A.status == status)
    if supplier_id: rules.append(S.id == str(supplier_id))
    if search.strip():
        from sqlalchemy import or_
        rules.append(or_(O.reference.icontains(search.strip(), autoescape=True), S.name.icontains(search.strip(), autoescape=True),
                         S.reference.icontains(search.strip(), autoescape=True)))
    total = db.scalar(joined(select(func.count(A.id))).where(*rules))
    return {"total":total,"rows":history_rows(db,rules,limit,offset)}

@router.get("/assessments/{assessment_id}/pdf")
def export_pdf(assessment_id:UUID,p:Principal=Depends(principal),db=Depends(db_session)):
    row=get_owned(db,A,p.organization_id,str(assessment_id))
    order=get_owned(db,O,p.organization_id,row.order_id)
    supplier=get_owned(db,S,p.organization_id,order.supplier_id)
    payload=assessment_pdf(row,order,supplier)
    audit(db,p,"assessment.exported",row.id);db.commit()
    return Response(payload,media_type="application/pdf",headers={"Content-Disposition":f'attachment; filename=PRP-{assessment_id}.pdf'})

def create_app(settings=None,model_factory=None,language=None):
    app=language_app(settings,model_factory,language)
    app.include_router(router)
    dist=Path(__file__).resolve().parents[2]/"web"/"dist"
    if not (dist/"index.html").is_file():
        raise RuntimeError("Phase 8 frontend build missing. Install the complete update or run npm ci and npm run build in web.")
    @app.middleware("http")
    async def ui_headers(request:Request, call_next):
        response=await call_next(request)
        if request.url.path.startswith("/ui/") or request.url.path=="/ui":
            response.headers["Content-Security-Policy"]="default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; img-src 'self' data:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
            response.headers["Referrer-Policy"]="no-referrer"
        return response
    @app.get("/",include_in_schema=False)
    def index(): return RedirectResponse("/ui/")
    app.mount("/ui",StaticFiles(directory=dist,html=True),name="workspace")
    return app

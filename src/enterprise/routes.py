"""Versioned application routes. All resource queries are organization-scoped."""
from datetime import date
from typing import Annotated
from uuid import UUID
from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query, Request, Response
from sqlalchemy import select, func, update, text
from sqlalchemy.exc import IntegrityError
from . import batch
from .db import audit,get_owned
from .models import *
from .schemas import *
from .security import db_session,principal,admin,writer,login,hash_password,Principal
from .model_service import ready_model
from .services import assessment_view,save_assessment,save_scenario,scenario_view,view

router=APIRouter(prefix="/api/v1")
PageLimit=Annotated[int,Query(ge=1,le=100)]
Offset=Annotated[int,Query(ge=0,le=100000)]
def rows(db,model,p,limit,offset,extra=()):
    return list(db.scalars(select(model).where(model.organization_id==p.organization_id,*extra)
                           .order_by(model.created_at.desc(),model.id).offset(offset).limit(limit)))
def save(db,row,p,action):
    db.add(row);db.flush();audit(db,p,action,row.id);db.commit();return row
def values(row,schema): return view(row,list(schema.model_fields))
def org(p): return p.organization_id

@router.post("/auth/login", response_model=Token)
def authenticate(body:Login,request:Request,response:Response,db=Depends(db_session)):
    request.app.state.login_limiter.check(request.client.host if request.client else "unknown")
    raw,session,p=login(db,body)
    audit(db,p,"auth.login",session.id)
    db.commit()
    response.headers["Cache-Control"]="no-store"
    return {"access_token":raw,"expires_at":session.expires_at}

@router.post("/auth/logout",status_code=204)
def logout(p:Principal=Depends(principal),db=Depends(db_session)):
    s=get_owned(db,AuthSession,org(p),p.session_id)
    s.revoked=True;audit(db,p,"auth.logout",s.id);db.commit()
    return Response(status_code=204)

@router.get("/auth/me",response_model=Me)
def me(p:Principal=Depends(principal)):
    return {"user_id":p.user_id,"organization_id":org(p),"role":p.role,"username":p.username}

@router.post("/users",response_model=UserInfo,status_code=201)
def create_user(body:NewUser,p:Principal=Depends(admin),db=Depends(db_session)):
    row=User(organization_id=org(p),username=body.username,password_hash=hash_password(body.password),
             role=body.role,active=True)
    return values(save(db,row,p,"user.created"),UserInfo)

@router.get("/users",response_model=list[UserInfo])
def list_users(limit:PageLimit=50,offset:Offset=0,p:Principal=Depends(admin),db=Depends(db_session)):
    return [values(r,UserInfo) for r in rows(db,User,p,limit,offset)]

@router.patch("/users/{user_id}",response_model=UserInfo)
def change_user(user_id:UUID,body:UserChange,p:Principal=Depends(admin),db=Depends(db_session)):
    # Serialize administrator changes. No self-deactivation/demotion, and
    # recheck actor under lock so concurrent changes cannot remove all admins.
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:org, 0))"),{"org":org(p)})
    actor=db.scalar(select(User).where(User.organization_id==org(p),User.id==p.user_id).execution_options(populate_existing=True))
    if actor is None or actor.role!="administrator" or not actor.active: raise HTTPException(403,"Insufficient role")
    if str(user_id)==p.user_id: raise HTTPException(409,"Cannot change your own role or active state")
    row=get_owned(db,User,org(p),str(user_id))
    row.role=body.role;row.active=body.active
    db.execute(update(AuthSession).where(AuthSession.organization_id==org(p),AuthSession.user_id==row.id).values(revoked=True))
    audit(db,p,"user.access_changed",row.id);db.commit()
    return values(row,UserInfo)

@router.post("/suppliers",response_model=SupplierView,status_code=201)
def create_supplier(body:SupplierCreate,p:Principal=Depends(writer),db=Depends(db_session)):
    return values(save(db,Supplier(organization_id=org(p),**body.model_dump()),p,"supplier.created"),SupplierView)

@router.get("/suppliers",response_model=list[SupplierView])
def list_suppliers(limit:PageLimit=50,offset:Offset=0,p:Principal=Depends(principal),db=Depends(db_session)):
    return [values(r,SupplierView) for r in rows(db,Supplier,p,limit,offset)]

@router.get("/suppliers/{supplier_id}",response_model=SupplierView)
def supplier(supplier_id:UUID,p:Principal=Depends(principal),db=Depends(db_session)):
    return values(get_owned(db,Supplier,org(p),str(supplier_id)),SupplierView)

@router.get("/suppliers/{supplier_id}/summary")
def supplier_summary(supplier_id:UUID,p:Principal=Depends(principal),db=Depends(db_session)):
    row=get_owned(db,Supplier,org(p),str(supplier_id))
    order_ids=select(PurchaseOrder.id).where(PurchaseOrder.organization_id==org(p),PurchaseOrder.supplier_id==row.id)
    n=db.scalar(select(func.count()).select_from(PurchaseOrder).where(PurchaseOrder.organization_id==org(p),PurchaseOrder.supplier_id==row.id))
    grouped=dict(db.execute(select(Assessment.status,func.count()).where(Assessment.organization_id==org(p),Assessment.order_id.in_(order_ids)).group_by(Assessment.status)).all())
    return {"supplier":values(row,SupplierView),"orders_registered":n,"assessment_counts":grouped,
            "interpretation":"Descriptive activity counts only; no supplier reliability or composite risk score."}

@router.post("/contracts",response_model=ContractView,status_code=201)
def create_contract(body:ContractCreate,p:Principal=Depends(writer),db=Depends(db_session)):
    get_owned(db,Supplier,org(p),str(body.supplier_id))
    row=Contract(organization_id=org(p),**body.model_dump(exclude={"supplier_id"}),supplier_id=str(body.supplier_id))
    return values(save(db,row,p,"contract.created"),ContractView)

@router.get("/contracts",response_model=list[ContractView])
def list_contracts(limit:PageLimit=50,offset:Offset=0,p:Principal=Depends(principal),db=Depends(db_session)):
    return [values(r,ContractView) for r in rows(db,Contract,p,limit,offset)]

@router.get("/contracts/{contract_id}",response_model=ContractView)
def contract(contract_id:UUID,p:Principal=Depends(principal),db=Depends(db_session)):
    return values(get_owned(db,Contract,org(p),str(contract_id)),ContractView)

@router.post("/orders",response_model=OrderView,status_code=201)
def create_order(body:OrderCreate,p:Principal=Depends(writer),db=Depends(db_session)):
    supplier_id=str(body.supplier_id);get_owned(db,Supplier,org(p),supplier_id)
    contract_id=str(body.contract_id) if body.contract_id else None
    if contract_id:
        contract=get_owned(db,Contract,org(p),contract_id)
        if contract.supplier_id!=supplier_id: raise HTTPException(422,"Contract does not belong to supplier")
    row=PurchaseOrder(organization_id=org(p),supplier_id=supplier_id,contract_id=contract_id,
        **body.model_dump(exclude={"supplier_id","contract_id"}))
    return values(save(db,row,p,"order.created"),OrderView)

@router.get("/orders",response_model=list[OrderView])
def list_orders(supplier_id:UUID | None=None,limit:PageLimit=50,offset:Offset=0,p:Principal=Depends(principal),db=Depends(db_session)):
    extra=()
    if supplier_id:
        get_owned(db,Supplier,org(p),str(supplier_id))
        extra=(PurchaseOrder.supplier_id==str(supplier_id),)
    return [values(r,OrderView) for r in rows(db,PurchaseOrder,p,limit,offset,extra)]

@router.get("/orders/{order_id}",response_model=OrderView)
def order(order_id:UUID,p:Principal=Depends(principal),db=Depends(db_session)):
    return values(get_owned(db,PurchaseOrder,org(p),str(order_id)),OrderView)

@router.post("/orders/{order_id}/outcomes",response_model=OutcomeView,status_code=201)
def add_outcome(order_id:UUID,body:OutcomeCreate,p:Principal=Depends(writer),db=Depends(db_session)):
    row=get_owned(db,PurchaseOrder,org(p),str(order_id))
    if not row.decision_date<=body.observed_date<=date.today(): raise HTTPException(422,"Observation date must be between decision and today")
    outcome=Outcome(organization_id=org(p),order_id=row.id,created_by=p.user_id,**body.model_dump())
    return values(save(db,outcome,p,"outcome.recorded"),OutcomeView)

@router.get("/orders/{order_id}/outcomes",response_model=list[OutcomeView])
def outcomes(order_id:UUID,limit:PageLimit=50,offset:Offset=0,p:Principal=Depends(principal),db=Depends(db_session)):
    get_owned(db,PurchaseOrder,org(p),str(order_id))
    return [values(r,OutcomeView) for r in rows(db,Outcome,p,limit,offset,(Outcome.order_id==str(order_id),))]

@router.get("/model")
def model_info(request:Request,p:Principal=Depends(principal)):
    m=ready_model(request)
    return {"model_version_id":m.version_id,"provenance":m.provenance,"status":"experimental_only"}

@router.post("/assessments",response_model=AssessmentView,status_code=201)
def create_assessment(body:AssessmentCreate,request:Request,
        key:Annotated[str | None,Header(alias="Idempotency-Key",min_length=1,max_length=120)]=None,
        p:Principal=Depends(writer),db=Depends(db_session)):
    m=ready_model(request)
    row=save_assessment(db,p,body,m,key=f"single:{key}" if key else None)
    result=assessment_view(row);db.commit();return result

@router.get("/assessments",response_model=list[AssessmentSummary])
def assessment_history(order_id:UUID|None=None,supplier_id:UUID|None=None,status:AssessmentStatus|None=None,
        limit:PageLimit=50,offset:Offset=0,p:Principal=Depends(principal),db=Depends(db_session)):
    extra=[]
    if order_id:
        get_owned(db,PurchaseOrder,org(p),str(order_id))
        extra.append(Assessment.order_id==str(order_id))
    if supplier_id:
        get_owned(db,Supplier,org(p),str(supplier_id))
        ids=select(PurchaseOrder.id).where(PurchaseOrder.organization_id==org(p),PurchaseOrder.supplier_id==str(supplier_id))
        extra.append(Assessment.order_id.in_(ids))
    if status: extra.append(Assessment.status==status)
    return [values(r,AssessmentSummary) for r in rows(db,Assessment,p,limit,offset,extra)]

@router.get("/assessments/{assessment_id}",response_model=AssessmentView)
def assessment(assessment_id:UUID,p:Principal=Depends(principal),db=Depends(db_session)):
    return assessment_view(get_owned(db,Assessment,org(p),str(assessment_id)))

@router.post("/assessments/{assessment_id}/scenarios",response_model=ScenarioView,status_code=201)
def scenario(assessment_id:UUID,body:ScenarioCreate,request:Request,p:Principal=Depends(writer),db=Depends(db_session)):
    row=save_scenario(db,p,str(assessment_id),body,ready_model(request))
    result=scenario_view(row);db.commit();return result

@router.get("/assessments/{assessment_id}/scenarios",response_model=list[ScenarioView])
def scenario_list(assessment_id:UUID,limit:PageLimit=50,offset:Offset=0,p:Principal=Depends(principal),db=Depends(db_session)):
    get_owned(db,Assessment,org(p),str(assessment_id))
    return [scenario_view(r) for r in rows(db,Scenario,p,limit,offset,(Scenario.assessment_id==str(assessment_id),))]

@router.get("/scenarios/{scenario_id}",response_model=ScenarioView)
def get_scenario(scenario_id:UUID,p:Principal=Depends(principal),db=Depends(db_session)):
    return scenario_view(get_owned(db,Scenario,org(p),str(scenario_id)))

@router.get("/batches/template")
def batch_template(p:Principal=Depends(principal)):
    return Response(",".join(batch.COLUMNS)+"\r\n",media_type="text/csv",headers={"Content-Disposition":"attachment; filename=assessment_template.csv"})

@router.post("/batches",response_model=BatchView,status_code=201)
def batch_preview(request:Request,data:Annotated[bytes,Body(media_type="text/csv")],
                  p:Principal=Depends(writer),db=Depends(db_session)):
    if request.headers.get("content-type","").split(";")[0].strip().lower()!="text/csv":
        raise HTTPException(415,"Use text/csv")
    b=batch.preview(db,p,data,ready_model(request))
    result=batch.batch_view(db,p,b);db.commit();return result

@router.get("/batches")
def batches(limit:PageLimit=20,offset:Offset=0,p:Principal=Depends(principal),db=Depends(db_session)):
    return [view(r,("id","model_version_id","created_at")) for r in rows(db,Batch,p,limit,offset)]

@router.get("/batches/{batch_id}",response_model=BatchView)
def batch_status(batch_id:UUID,p:Principal=Depends(principal),db=Depends(db_session)):
    return batch.batch_view(db,p,get_owned(db,Batch,org(p),str(batch_id)))

@router.post("/batches/{batch_id}/process",response_model=BatchView)
def process(batch_id:UUID,body:BatchStep,request:Request,p:Principal=Depends(writer),db=Depends(db_session)):
    b=batch.step(db,p,str(batch_id),ready_model(request),body.limit)
    result=batch.batch_view(db,p,b);db.commit();return result

@router.post("/batches/{batch_id}/retry",response_model=BatchView)
def retry(batch_id:UUID,request:Request,p:Principal=Depends(writer),db=Depends(db_session)):
    b=batch.retry(db,p,str(batch_id),ready_model(request))
    result=batch.batch_view(db,p,b);db.commit();return result

@router.get("/batches/{batch_id}/export")
def export(batch_id:UUID,p:Principal=Depends(principal),db=Depends(db_session)):
    b=get_owned(db,Batch,org(p),str(batch_id))
    result=batch.export_csv(db,p,b);audit(db,p,"batch.exported",b.id);db.commit()
    return Response(result,media_type="text/csv",headers={"Content-Disposition":"attachment; filename=assessment_results.csv"})

@router.get("/audit")
def audit_history(limit:PageLimit=50,offset:Offset=0,p:Principal=Depends(admin),db=Depends(db_session)):
    return [view(r,("id","actor_id","action","resource_id","created_at")) for r in rows(db,AuditEvent,p,limit,offset)]

"""Bounded durable CSV workflow. Processing steps commit independently; no untracked tasks."""
import csv
import hashlib
import io
from datetime import date
from fastapi import HTTPException
from sqlalchemy import select,text
from sqlalchemy.exc import IntegrityError
from .db import audit,get_owned
from .models import Batch,BatchRow,Assessment
from .schemas import AssessmentCreate, ReceiptProfile
from .services import prepare_input,save_assessment,view
from .model_service import digest

COLUMNS=("order_id","history_cutoff_date","source_attested",*ReceiptProfile.model_fields)
MAX_ROWS=250
MAX_BYTES=256*1024
MAX_ATTEMPTS=3

def parse_row(raw):
    fields=list(ReceiptProfile.model_fields)
    if len(raw)!=len(COLUMNS): raise ValueError("column count")
    d=dict(zip(COLUMNS,raw))
    if d["source_attested"].lower()!="true": raise ValueError("attestation required")
    profile={}
    for c in fields:
        v=d[c]
        if c in ("prior_orders","prior_receipts_90"):
            if not v.isascii() or not v.isdigit() or len(v)>10: raise ValueError("invalid count")
            profile[c]=int(v)
        elif c.startswith("prior_"):
            profile[c]=float(v) if v else None
        else: profile[c]=v if v else None
    if len(d["history_cutoff_date"])!=10: raise ValueError("invalid date")
    return AssessmentCreate.model_validate({"order_id":d["order_id"],
        "history_cutoff_date":date.fromisoformat(d["history_cutoff_date"]),"source_attested":True,"profile":profile})

def preview(db,p,data,model):
    if not data or len(data)>MAX_BYTES: raise HTTPException(413,"CSV must contain at most 256 KiB")
    try:
        content=data.decode("utf-8-sig")
        if "\x00" in content: raise ValueError()
        reader=csv.reader(io.StringIO(content,newline=""),strict=True)
        header=next(reader)
        if tuple(header)!=COLUMNS: raise HTTPException(422,"CSV header must match the documented template exactly")
        rows=[]
        for row in reader:
            if len(rows)>=MAX_ROWS: raise HTTPException(413,"CSV exceeds 250 records")
            rows.append(row)
    except (UnicodeError,csv.Error,ValueError,StopIteration):
        raise HTTPException(422,"Invalid UTF-8 CSV structure")
    if not rows: raise HTTPException(422,"CSV has no records")
    sha=hashlib.sha256(data).hexdigest()
    def find():
        return db.scalar(select(Batch).where(Batch.organization_id==p.organization_id,
            Batch.content_sha256==sha,Batch.model_version_id==model.version_id))
    old=find()
    if old: return old
    model.register(db)
    b=Batch(organization_id=p.organization_id,created_by=p.user_id,
            model_version_id=model.version_id,content_sha256=sha)
    try:
        with db.begin_nested():
            db.add(b);db.flush()
            seen=set()
            for number,raw in enumerate(rows,1):
                status="pending"; error=None; snapshot=None
                try:
                    req=parse_row(raw)
                    candidate=prepare_input(db,p,req)
                    fingerprint=digest(candidate)
                    if fingerprint in seen:
                        status="invalid";error="duplicate_input_within_batch"
                    else:
                        seen.add(fingerprint); snapshot=req.model_dump(mode="json")
                except (ValueError,OverflowError,HTTPException):
                    status="invalid"; error="invalid_profile_order_cutoff_or_attestation"
                db.add(BatchRow(organization_id=p.organization_id,batch_id=b.id,row_number=number,
                                status=status,input_snapshot=snapshot,error=error,attempts=0))
            audit(db,p,"batch.previewed",b.id)
            db.flush()
    except IntegrityError:
        old=find()
        if old: return old
        raise
    return b

def batch_rows(db,p,b):
    return list(db.scalars(select(BatchRow).where(BatchRow.organization_id==p.organization_id,
                    BatchRow.batch_id==b.id).order_by(BatchRow.row_number)))

def batch_view(db,p,b):
    rows=batch_rows(db,p,b)
    counts={s:sum(r.status==s for r in rows) for s in ("pending","invalid","succeeded","failed")}
    return {"id":b.id,"created_at":b.created_at,"model_version_id":b.model_version_id,
        "counts":counts,"rows":[{**view(r,("row_number","status","error","attempts","assessment_id")),
                                 "input_preview":r.input_snapshot} for r in rows]}

def step(db,p,batch_id,model,limit):
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:batch, 1))"),{"batch":p.organization_id+":"+batch_id})
    b=get_owned(db,Batch,p.organization_id,batch_id)
    if b.model_version_id!=model.version_id: raise HTTPException(409,"Original batch model is not active")
    rows=list(db.scalars(select(BatchRow).where(BatchRow.organization_id==p.organization_id,
             BatchRow.batch_id==b.id,BatchRow.status=="pending").order_by(BatchRow.row_number).limit(limit)))
    for r in rows:
        try:
            with db.begin_nested():
                req=AssessmentCreate.model_validate(r.input_snapshot)
                a=save_assessment(db,p,req,model,key=f"batch:{b.id}:{r.row_number}")
                r.status="succeeded";r.error=None;r.assessment_id=a.id;r.attempts+=1
                db.flush()
        except Exception:
            # Savepoint rollback leaves no dangling assessment; persist generic
            # retryable error, without raw input, SQL, or exception details.
            r.status="failed";r.error="processing_failed";r.attempts+=1
        db.flush()
    if rows: audit(db,p,"batch.processed",b.id)
    return b

def retry(db,p,batch_id,model):
    db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:batch, 1))"),{"batch":p.organization_id+":"+batch_id})
    b=get_owned(db,Batch,p.organization_id,batch_id)
    if b.model_version_id!=model.version_id: raise HTTPException(409,"Original batch model is not active")
    for r in batch_rows(db,p,b):
        if r.status=="failed" and r.attempts<MAX_ATTEMPTS:
            r.status="pending";r.error=None
    db.flush();audit(db,p,"batch.retry_requested",b.id)
    return b

def export_csv(db,p,b):
    stream=io.StringIO(newline="")
    out=csv.writer(stream)
    out.writerow(["row_number","status","attempts","assessment_id","conditional_after30_probability","conditional_duration_days","error"])
    for r in batch_rows(db,p,b):
        result={}
        if r.assessment_id:
            result=get_owned(db,Assessment,p.organization_id,r.assessment_id).result
        duration=result.get("conditional_receipt_duration")
        out.writerow([r.row_number,r.status,r.attempts,r.assessment_id or "",
                      result.get("conditional_after30_probability"),duration["days"] if duration else None,r.error or ""])
    return stream.getvalue()

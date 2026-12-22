"""One verified local model; no synthetic fallback or remote model import."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from threading import Lock
from fastapi import HTTPException
from sqlalchemy.dialects.postgresql import insert
from .models import ModelVersion
from .schemas import AssessmentResult

def digest(data):
    return sha256(json.dumps(data,sort_keys=True,separators=(",",":"),allow_nan=False,ensure_ascii=False).encode()).hexdigest()

class ModelService:
    def __init__(self, engine, provenance):
        self.engine=engine
        self.provenance=deepcopy(provenance)
        self.version_id=digest(self.provenance)
        self.lock=Lock()
    @classmethod
    def load(cls,settings):
        from src.receipt_intelligence.artifacts import load_engine_inputs
        from src.receipt_intelligence.engine import Intelligence
        from src.data_pipeline.sources import digest_file
        if not (settings.data_root and settings.model_run and settings.trust_local_model):
            raise ValueError("Verified local model is not configured")
        train,bundle,p,_=load_engine_inputs(settings.data_root,settings.model_run,settings.trust_local_model,settings.threads)
        p["phase5_code_sha256"]={f.name:digest_file(f) for f in sorted(Path(__file__).parents[1].joinpath("receipt_intelligence").glob("*.py"))}
        return cls(Intelligence(train,bundle,p,settings.threads),p)
    def predict(self,profile):
        # Serialize CatBoost native work to avoid oversubscription and preserve model state.
        with self.lock:
            payload=AssessmentResult.model_validate(self.engine.assess(profile)).model_dump(mode="json")
        if payload["model_version"]!=self.provenance or payload["input"]!=profile:
            raise ValueError("Result provenance or input identity mismatch")
        return payload
    def register(self,db):
        db.execute(insert(ModelVersion).values(id=self.version_id,provenance=self.provenance)
                   .on_conflict_do_nothing(index_elements=["id"]))
        record=db.get(ModelVersion,self.version_id)
        if record is None or record.provenance!=self.provenance:
            raise RuntimeError("Model-version identity mismatch")

def ready_model(request):
    service=request.app.state.model
    if not service: raise HTTPException(503,"Verified experimental model is not ready")
    return service

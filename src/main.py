"""FastAPI application for purchase-order risk predictions."""
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

from fastapi import FastAPI, HTTPException

from src.risk_engine import RiskEngine
from src.schemas import PurchaseOrderInput, WhatIfRequest

engine: RiskEngine | None = None


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Load the trained model when the API starts."""
    global engine
    try:
        engine = RiskEngine()
    except FileNotFoundError:
        engine = None
    yield


app = FastAPI(
    title="Procurement Risk Prediction API",
    description=(
        "Estimates purchase-order risk from supplier performance, delivery history, "
        "lead times and contract information. Demo model uses synthetic data."
    ),
    version="1.0.0",
    lifespan=lifespan,
)


def get_engine() -> RiskEngine:
    if engine is None:
        raise HTTPException(
            status_code=503,
            detail="Model is not trained yet. Run: python -m src.generate_data && python -m src.train_model",
        )
    return engine


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "procurement-risk-prediction"}


@app.get("/model-info")
def model_info() -> dict[str, str]:
    model = get_engine()
    return {
        "model": "RandomForestClassifier",
        "framework": "Scikit-learn",
        "dataset_type": model.dataset_type,
        "target": "high_risk",
    }


@app.post("/predict")
def predict(order: PurchaseOrderInput) -> dict:
    model = get_engine()
    return model.predict(order.model_dump())


@app.post("/predict/what-if")
def predict_what_if(request: WhatIfRequest) -> dict:
    model = get_engine()
    return model.what_if(
        request.purchase_order.model_dump(),
        request.scenario.model_dump(),
    )

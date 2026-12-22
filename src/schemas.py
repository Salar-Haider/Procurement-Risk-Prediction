"""Validated request and response models for the FastAPI service."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class PurchaseOrderInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    supplier_category: Literal[
        "electronics", "raw_materials", "packaging", "logistics", "office_supplies"
    ]
    supplier_on_time_rate: float = Field(ge=0, le=1)
    quality_acceptance_rate: float = Field(ge=0, le=1)
    previous_late_orders: int = Field(ge=0, le=1000)
    average_delay_days: float = Field(ge=0, le=365)
    orders_last_12_months: int = Field(ge=1, le=1000)
    required_lead_time_days: int = Field(ge=1, le=365)
    supplier_average_lead_time_days: int = Field(ge=1, le=365)
    order_value_usd: float = Field(gt=0, le=100_000_000)
    quantity: int = Field(ge=1, le=10_000_000)
    contract_type: Literal["fixed_price", "framework", "time_and_materials"]
    payment_terms: Literal["advance", "net_30", "net_60"]
    penalty_clause: bool
    single_source: bool

    @model_validator(mode="after")
    def validate_order_history(self):
        if self.previous_late_orders > self.orders_last_12_months:
            raise ValueError("previous_late_orders must not exceed orders_last_12_months")
        return self


class WhatIfScenario(BaseModel):
    model_config = ConfigDict(extra="forbid")

    additional_lead_time_days: int = Field(default=0, ge=0, le=180)
    add_penalty_clause: bool | None = None


class WhatIfRequest(BaseModel):
    purchase_order: PurchaseOrderInput
    scenario: WhatIfScenario

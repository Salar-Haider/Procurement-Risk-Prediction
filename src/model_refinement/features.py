"""Deterministic, allowlisted transformations; no label/identifier features."""
import numpy as np
import pandas as pd
from src.model_training.data import FEATURES

def create_features(name, frame, mode):
    raw=frame[list(FEATURES[name])].copy()
    schema=FEATURES[name].copy()
    if mode=="conservative":
        # Sensitivity, not proof of historical availability.
        remove=(["cpv_division","contract_type","procedure_code","sector","lot_amount_source_units",
                 "award_amount_source_units","award_year","award_month","lot_count"] if name=="ith"
                else ["receipt_month","supplier_prior_resolutions","supplier_prior_cancellations",
                      "supplier_prior_cancel_rate","spend_area","sub_spend_area","document_type",
                      "document_category"])
        for c in remove:
            raw=raw.drop(columns=c); schema.pop(c)
        return raw,schema
    if mode=="original": return raw,schema
    if mode!="engineered": raise ValueError("Unknown feature mode")
    def number(c): return pd.to_numeric(raw[c],errors="raise").astype(float)
    def add(c,v):
        raw[c]=v; schema[c]="numeric"
    def interaction(a,b,c):
        # Preserve explicit missing context; never concatenate arbitrary IDs.
        raw[c]=raw[a].fillna("__missing__").astype(str)+"|"+raw[b].fillna("__missing__").astype(str)
        schema[c]="categorical"
    for col,kind in FEATURES[name].items():
        if kind=="numeric" and col not in {"award_year","award_month","receipt_month","supplier_identified","supplier_prior_cancel_rate"}:
            add("log_"+col,np.log1p(number(col).clip(lower=0)))
    month=number("award_month" if name=="ith" else "receipt_month")
    add("month_sin",np.sin(2*np.pi*(month-1)/12))
    add("month_cos",np.cos(2*np.pi*(month-1)/12))
    if name=="ith":
        lot=number("lot_amount_source_units"); aw=number("award_amount_source_units")
        add("award_lot_ratio",(aw/lot.where(lot>0)).clip(0,10))
        past=number("supplier_prior_awards"); same=number("supplier_prior_same_cpv_awards")
        add("same_cpv_share",(same/(past.where(past>0))).clip(0,1))
        interaction("sector","cpv_division","sector_cpv")
        interaction("contract_type","procedure_code","contract_procedure")
    else:
        n=number("supplier_prior_resolutions"); c=number("supplier_prior_cancellations")
        # Fixed weak prior: one cancellation per 100 resolutions, not learned from later labels.
        add("stabilized_prior_cancel_rate",((c+1)/(n+100)).clip(0,1))
        goods=number("prior_goods_receipts"); reversal=number("prior_goods_receipt_reversals")
        add("net_prior_goods_receipts",goods-reversal)
        add("prior_change_count",number("prior_price_changes")+number("prior_quantity_changes"))
        add("prior_reversal_fraction",(reversal/(goods.where(goods>0))).clip(0,1))
        interaction("workflow","spend_area","workflow_spend")
        interaction("workflow","document_type","workflow_document")
    return raw,schema

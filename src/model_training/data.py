"""Immutable Phase 3 inputs and validation-only role assignment."""
from pathlib import Path
import hashlib
import json
import re
import duckdb
import numpy as np
import pandas as pd
from src.model_data.common import ITH_FEATURES, BPI_FEATURES

FEATURES = {"ith": ITH_FEATURES, "bpi": BPI_FEATURES}
LABELS = {"ith": ("target_recorded_deadline_overrun", "target_recorded_overrun_days",
                  "target_award_to_completion_days"), "bpi": ("target_first_resolution_cancelled",)}
META = ["row_key", "group_key", "supplier_key", "decision_at", "label_at", "partition"]
PARTITIONS = ("train", "validation", "test", "test_unseen_supplier")
LIMITATIONS = {
    "ith": "Retrospective recorded deadline proxy, completed awards only. Original deadline versions and point-in-time availability unverified.",
    "bpi": "First recorded invoice receipt; conditional on first unambiguous observed clearance or cancellation within 90 days. Not pre-order risk or all invoice outcomes.",
}

def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024*1024), b""):
            h.update(block)
    return h.hexdigest()

def run_id(value):
    if not re.fullmatch(r"[0-9a-f]{12}", value):
        raise ValueError("Expected 12-digit hexadecimal run ID")
    return value

def load_source(root, source_id, threads):
    folder = root / "data/processed/model_data" / run_id(source_id)
    report_path = folder / "phase3_report.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    if report["status"] != "experimental prepared datasets; no training or deployment approval":
        raise ValueError("Phase 3 completion marker missing or incorrect")
    for name, suffix, key, hashkey in (
        ("eligibility", "eligibility_report.json", "eligibility_run", "eligibility_report_sha256"),
        ("ith", "report.json", "ith_run", "ith_input_report_sha256"),
        ("bpi", "report.json", "bpi_run", "bpi_input_report_sha256"),
    ):
        path = root / "data/processed" / name / run_id(report[key]) / suffix
        if sha256(path) != report[hashkey]:
            raise ValueError(f"Upstream report hash mismatch: {name}")
    frames = {}
    with duckdb.connect() as conn:
        conn.execute(f"SET threads={int(threads)}")
        conn.execute("SET memory_limit='2GB'")
        for name in FEATURES:
            spec = report[name]["split"]
            path = folder / f"{name}_experimental.parquet"
            if spec["file"] != path.name or sha256(path) != spec["file_sha256"]:
                raise ValueError(f"Prepared data hash mismatch: {name}")
            frame = conn.execute("SELECT * FROM read_parquet(?)", [str(path)]).df()
            validate_frame(name, frame, spec)
            frames[name] = frame
    return report, sha256(report_path), frames

def normalize_features(frame, features, *, strict=False):
    if strict and set(frame.columns) != set(features):
        raise ValueError("Prediction requires exactly the registered feature schema")
    result = pd.DataFrame(index=frame.index)
    for col, kind in features.items():
        value = frame[col]
        if kind == "numeric":
            numeric = pd.to_numeric(value, errors="raise").astype(float)
            if np.isinf(numeric.to_numpy()).any():
                raise ValueError(f"Nonfinite feature: {col}")
            result[col] = numeric
        else:
            if not value.dropna().map(lambda x: isinstance(x, str)).all():
                raise ValueError(f"Non-string categorical feature: {col}")
            result[col] = value.map(lambda x: "__missing__" if pd.isna(x) else "v:" + x).astype(object)
    return result

def validate_frame(name, frame, spec):
    schema, labels = FEATURES[name], LABELS[name]
    expected = set(META) | set(labels) | set(schema)
    if (spec["features"] != schema or spec["labels"] != list(labels)
            or set(frame.columns) != expected or len(frame) != spec["output_rows"]):
        raise ValueError(f"Schema/count mismatch: {name}")
    if frame[["row_key", "group_key", "decision_at", "label_at", "partition"]].isna().any().any() or not frame.row_key.is_unique:
        raise ValueError("Missing metadata or duplicate rows")
    if not frame[labels[0]].isin([0, 1]).all():
        raise ValueError("Nonbinary target")
    for label in labels[1:]:
        v = frame[label].to_numpy(dtype=float)
        if not np.isfinite(v).all() or (v < 0).any():
            raise ValueError("Invalid regression target")
    if name == "ith" and ((frame[labels[2]] <= 0).any() or not ((frame[labels[1]] > 0) == (frame[labels[0]] == 1)).all()):
        raise ValueError("Inconsistent ITH severity/duration")
    if set(frame.partition) != set(PARTITIONS) or (frame.groupby("group_key").partition.nunique() > 1).any():
        raise ValueError("Partition mismatch or group leakage")
    unseen = set(frame.loc[frame.partition == "test_unseen_supplier", "supplier_key"].dropna())
    seen = set(frame.loc[frame.partition != "test_unseen_supplier", "supplier_key"].dropna())
    if unseen & seen or frame.loc[frame.partition == "test_unseen_supplier", "supplier_key"].isna().any():
        raise ValueError("Unseen supplier overlap or missing identifier")
    if (frame.label_at <= frame.decision_at).any():
        raise ValueError("Label chronology failed")
    starts = spec["boundaries"]
    a, b, c = [pd.Timestamp(starts[k]) for k in ("validation_start", "test_start", "end_exclusive")]
    bounds = {"train": (None, a), "validation": (a, b), "test": (b,c), "test_unseen_supplier": (b,c)}
    for p, (lo, hi) in bounds.items():
        f = frame[frame.partition == p]
        n, pos = len(f), int(f[labels[0]].sum())
        support = spec["class_support"][p]
        if n != support["rows"] or pos != support["positive"] or not 0 < pos < n:
            raise ValueError(f"Class support mismatch: {name}/{p}")
        if (f.decision_at >= hi).any() or (f.label_at >= hi).any() or (lo is not None and (f.decision_at < lo).any()):
            raise ValueError(f"Temporal split or label maturity failed: {name}/{p}")
    normalize_features(frame, schema)

def validation_roles(frame, label):
    """Chronological decision-time roles; drop entire groups crossing a cut."""
    val = frame.loc[frame.partition == "validation"].sort_values(["decision_at","row_key"]).copy()
    cuts = [val.decision_at.iloc[int(len(val)*fraction)] for fraction in (0.5, 0.75)]
    if cuts[0] >= cuts[1]:
        raise ValueError("Validation decision dates cannot form distinct roles")
    val["role"] = np.where(val.decision_at < cuts[0], "tune", np.where(val.decision_at < cuts[1], "calibrate", "policy"))
    crossing = val.groupby("group_key").role.nunique()
    dropped = val.group_key.isin(crossing[crossing > 1].index)
    parts = {"train": frame.loc[frame.partition == "train"].copy()}
    for role in ("tune", "calibrate", "policy"):
        parts[role] = val.loc[(val.role == role) & ~dropped].drop(columns="role").copy()
        pos = int(parts[role][label].sum())
        if min(pos, len(parts[role])-pos) < 10:
            raise ValueError(f"Insufficient independent validation support for {role}; stop before test")
    audit = {"cuts": [str(x) for x in cuts], "dropped_crossing_rows": int(dropped.sum()),
             "dropped_crossing_groups": int((crossing > 1).sum()),
             "dropped_positive": int(val.loc[dropped,label].sum()),
             "roles": {k: {"rows":len(v), "positive":int(v[label].sum()), "groups":int(v.group_key.nunique()),
                           "first_decision":str(v.decision_at.min()), "last_decision":str(v.decision_at.max()),
                           "last_observed_label":str(v.label_at.max())} for k,v in parts.items()}}
    return parts, audit

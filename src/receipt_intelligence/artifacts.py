"""Read only the locally generated, pinned Phase 4D artifacts.

Joblib is executable serialization. Hashes detect inconsistent bytes, not
malicious provenance. Explicit trust in one's own locally generated run is required.
"""
from importlib.metadata import version
import json
from pathlib import Path
import re
import math

from src.data_pipeline.sources import BPI, digest_file
from .policy import CONDITION, FEATURES


def read_json(path):
    def unique(pairs):
        result = {}
        for k,v in pairs:
            if k in result:
                raise ValueError(f"Duplicate JSON key: {k}")
            result[k] = v
        return result
    def invalid(token):
        raise ValueError(f"Invalid JSON constant: {token}")
    return json.loads(path.read_text(encoding="utf-8-sig"),
                      object_pairs_hook=unique, parse_constant=invalid)


def require_hash(path, expected):
    if not isinstance(expected,str) or not re.fullmatch("[0-9a-f]{64}",expected) or digest_file(path) != expected:
        raise ValueError(f"Artifact fingerprint mismatch: {path.name}")


def local_file(folder, name):
    path = folder/name
    if not path.is_file() or path.is_symlink() or path.resolve().parent != folder:
        raise ValueError(f"Missing or redirected local artifact: {name}")
    return path


def verify_artifacts(root, run_id):
    if not re.fullmatch("[0-9a-f]{12}",run_id):
        raise ValueError("Expected 12-character lowercase hex Phase 4D run ID")
    parent = root.resolve()/"data"/"processed"/"receipt_models"
    folder = parent/run_id
    if not folder.is_dir() or folder.resolve() != folder:
        raise ValueError("Missing or redirected Phase 4D run directory")
    report_path = local_file(folder,"phase4d_report.json")
    report = read_json(report_path)
    if (report.get("run_id") != run_id or report.get("status") != "experimental only; no production or SLA claim"
            or report.get("conditional_definition") != CONDITION):
        raise ValueError("Unsupported experiment identity or definition")
    prep_path = local_file(folder,"receipt_model_data_report.json")
    frozen_path = local_file(folder,"selection_frozen.json")
    bundle_path = local_file(folder,"receipt_experimental.joblib")
    require_hash(prep_path,report["model_data_report_sha256"])
    require_hash(frozen_path,report["selection_frozen_sha256"])
    require_hash(bundle_path,report["experimental_bundle_sha256"])
    prep, frozen = read_json(prep_path), read_json(frozen_path)
    if (prep.get("source_sha256") != BPI.digest or prep.get("definition") != CONDITION or
        prep.get("fixed_followup_days") != 90 or prep.get("feature_schema") != FEATURES or
        prep.get("file") != "receipt_model_data.parquet" or
        any(prep.get(k)!=report.get(k) for k in ("bpi_run","receipt_run"))):
        raise ValueError("Unsupported source or feature definition")
    dataset = local_file(folder,"receipt_model_data.parquet")
    require_hash(dataset,prep["file_sha256"])
    src = Path(__file__).resolve().parents[1]
    known = {"receipt_models/__main__.py","receipt_models/data.py","receipt_models/experiment.py",
             "model_training/models.py","model_training/data.py","model_data/common.py"}
    code = {k.replace(chr(92),"/"):v for k,v in prep["code_sha256"].items()}
    if set(code) != known:
        raise ValueError("Training code manifest differs from Phase 4D")
    for k,v in code.items():
        require_hash(src/k,v)
    if (frozen.get("winners") != report.get("winners") or frozen.get("temperature") != report.get("temperature")
            or frozen.get("test_not_used_for_selection") is not True):
        raise ValueError("Frozen winner manifest mismatch")
    winners = frozen["winners"]
    if (winners["duration"]["family"],winners["duration"]["features"],
        winners["distribution"]["family"],winners["distribution"]["features"]) != (
            "supplier_history","baseline","catboost","history_and_context"):
        raise ValueError("This explanation layer supports only the verified Phase 4D winner pair")
    if not math.isfinite(report["temperature"]) or not 0 < report["temperature"] <= 4:
        raise ValueError("Invalid calibration temperature")
    packages = ("numpy","pandas","scipy","scikit-learn","duckdb","catboost","xgboost-cpu","lightgbm","joblib")
    for name in packages:
        if version(name) != report["packages"].get(name):
            raise ValueError(f"Package version differs from local training run: {name}")
    provenance = {"phase4d_run":run_id,"bpi_run":report["bpi_run"],"receipt_run":report["receipt_run"],
                  "phase4d_report_sha256":digest_file(report_path),"model_data_report_sha256":report["model_data_report_sha256"],
                  "selection_sha256":report["selection_frozen_sha256"],"bundle_sha256":report["experimental_bundle_sha256"],
                  "training_parquet_sha256":prep["file_sha256"],"source_sha256":BPI.digest,
                  "winners":winners,"temperature":report["temperature"],
                  "packages":report["packages"]}
    return report, prep, frozen, bundle_path, dataset, provenance


def load_engine_inputs(root, run_id, trust_local, threads):
    if not trust_local:
        raise ValueError("Use --trust-local-model only for your own locally generated Phase 4D bundle. Never load downloaded joblib.")
    report, prep, frozen, bundle_path, dataset, provenance = verify_artifacts(root,run_id)
    import joblib
    import duckdb
    import numpy as np
    from catboost import CatBoostClassifier
    # Only after provenance checks, on explicitly trusted local artifacts.
    bundle = joblib.load(bundle_path)
    if (bundle["status"]!="experimental" or bundle["conditional_followup_days"]!=90 or
        bundle["feature_schema"]!=FEATURES or bundle["temperature"]!=frozen["temperature"]):
        raise ValueError("Bundle metadata mismatch")
    specs = bundle["selected"]
    for name in ("duration","distribution"):
        if {k:v for k,v in specs[name].items() if k not in ("model","preprocessor","schema")} != frozen["winners"][name]:
            raise ValueError("Bundle winner mismatch")
    if (specs["duration"]["model"] is not None or not isinstance(specs["distribution"]["model"],CatBoostClassifier)
            or specs["distribution"]["schema"] != FEATURES or
            list(specs["distribution"]["model"].classes_) != [0,1,2]):
        raise ValueError("Unsupported bundle internals")
    # Only training rows and fields. Labels needed solely to reconcile the
    # previously frozen baseline constants, not refit anything.
    columns = ", ".join([*FEATURES,"duration_days","receipt_bin"])
    with duckdb.connect() as conn:
        conn.execute(f"SET threads={threads}; SET memory_limit='3GB'")
        train=conn.execute(f"SELECT {columns} FROM read_parquet(?) WHERE partition='train' ORDER BY row_key",
                           [str(dataset)]).df()
    train_count = next(r["items"] for r in prep["partitions"] if r["partition"]=="train")
    if len(train)!=train_count:
        raise ValueError("Training reference count mismatch")
    constants = bundle["constants"]
    expected = np.bincount(train.receipt_bin.to_numpy(int),minlength=3)/len(train)
    if (not np.allclose(constants["train_frequencies"],expected,atol=1e-12,rtol=0) or
        not np.isclose(constants["train_median"],train.duration_days.median(),atol=1e-12,rtol=0) or
        constants["history_shrinkage"]!=20.0):
        raise ValueError("Frozen baseline constants do not reconcile")
    return train, bundle, provenance, report

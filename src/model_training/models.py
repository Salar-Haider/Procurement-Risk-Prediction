"""Train-only transforms, bounded CPU candidates and experimental bundle inference."""
import numpy as np
from scipy import sparse
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.utils.class_weight import compute_sample_weight
from catboost import CatBoostClassifier, CatBoostRegressor
from xgboost import XGBClassifier, XGBRegressor
from lightgbm import LGBMClassifier, LGBMRegressor
from .data import normalize_features

def make_preprocessor(features):
    nums = [k for k,v in features.items() if v == "numeric"]
    cats = [k for k,v in features.items() if v == "categorical"]
    return ColumnTransformer([
        ("num", Pipeline([("impute", SimpleImputer(strategy="median", keep_empty_features=True, add_indicator=True)),
                          ("scale", StandardScaler())]), nums),
        ("cat", OneHotEncoder(handle_unknown="infrequent_if_exist", min_frequency=8, dtype=np.float32), cats),
    ], sparse_threshold=1.0)

def transform(preprocessor, frame, features):
    return sparse.csr_matrix(preprocessor.transform(normalize_features(frame, features)), dtype=np.float32)

def candidates(task, seed, threads, smoke=False):
    # The bounded grid is fixed before looking at validation or test outcomes.
    for family in ("logistic" if task == "classification" else "ridge", "random_forest", "catboost", "xgboost", "lightgbm"):
        for variant in (0,1) if task == "classification" else (0,):
            yield {"family": family, "variant":variant, "weighted":bool(variant and task=="classification"),
                   "seed":seed,"threads":threads, "smoke":smoke}

def estimator(task, config):
    family, v, seed, threads = [config[x] for x in ("family","variant","seed","threads")]
    binary = task == "classification"
    n = 8 if config["smoke"] else (160 if v == 0 else 260)
    if family == "logistic":
        return LogisticRegression(C=(0.2,1.0)[v], max_iter=1000, random_state=seed)
    if family == "ridge":
        return Ridge(alpha=10., solver="lsqr")
    if family == "random_forest":
        cls = RandomForestClassifier if binary else RandomForestRegressor
        return cls(n_estimators=n, max_depth=(8,14)[v], min_samples_leaf=(12,8)[v], n_jobs=threads, random_state=seed)
    if family == "catboost":
        cls = CatBoostClassifier if binary else CatBoostRegressor
        return cls(iterations=n, depth=(4,6)[v], learning_rate=.06, random_seed=seed,
                   thread_count=threads, verbose=False, allow_writing_files=False, task_type="CPU")
    if family == "xgboost":
        cls = XGBClassifier if binary else XGBRegressor
        return cls(n_estimators=n, max_depth=(4,6)[v], learning_rate=.06, subsample=.85,
                   colsample_bytree=.85, tree_method="hist", n_jobs=threads, random_state=seed, device="cpu",
                   # CSR absent entries are treated as missing by XGBoost; consistent at fit/inference.
                   verbosity=0)
    if family == "lightgbm":
        cls = LGBMClassifier if binary else LGBMRegressor
        return cls(n_estimators=n, num_leaves=(15,31)[v], learning_rate=.06, min_child_samples=20,
                   n_jobs=threads, random_state=seed, verbosity=-1, deterministic=True, force_col_wise=True)
    raise ValueError("Unknown model family")

def fit(task, config, X, y):
    model = estimator(task, config)
    kwargs = {"sample_weight":compute_sample_weight("balanced", y)} if config["weighted"] else {}
    model.fit(X, y, **kwargs)
    return model

def predict(task, model, X):
    if task == "classification":
        pred = (np.asarray(model.booster_.predict(X)) if isinstance(model,LGBMClassifier)
                else np.asarray(model.predict_proba(X))[:,1])
        if not np.isfinite(pred).all() or not ((0 <= pred) & (pred <= 1)).all():
            raise ValueError("Invalid probabilities")
    else:
        raw = model.booster_.predict(X) if isinstance(model,LGBMRegressor) else model.predict(X)
        pred = np.maximum(np.asarray(raw), 0.)
        if not np.isfinite(pred).all():
            raise ValueError("Invalid regression prediction")
    return pred

def logit(p):
    p = np.clip(p, 1e-6, 1-1e-6)
    return np.log(p/(1-p)).reshape(-1,1)

def fit_calibrator(y, p):
    if np.ptp(p) < 1e-10:
        return None, "identity: constant raw score"
    model = LogisticRegression(C=1000., max_iter=1000)
    model.fit(logit(p),y)
    if model.coef_[0,0] <= 0:
        return None, "identity: nonpositive calibration slope"
    return model, "sigmoid on clipped log-odds"

def calibrated(model, p):
    return p if model is None else model.predict_proba(logit(p))[:,1]

def predict_bundle(bundle, frame):
    """Trusted local joblib bundle only. No API integration or deployment approval."""
    schema = bundle["features"]
    x = sparse.csr_matrix(bundle["preprocessor"].transform(normalize_features(frame, schema, strict=True)), dtype=np.float32)
    p = predict(bundle["task"],bundle["model"],x)
    return calibrated(bundle["calibrator"],p) if bundle["task"]=="classification" else p

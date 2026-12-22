# Procurement Risk Intelligence Platform

Phase 1 — reproducible synthetic purchase-order risk demonstration.

This is the preserved FastAPI + Random Forest baseline for the enterprise project.
It is not a production procurement risk model. The original data generator
simulates 5,000 purchase orders. The model estimates whether one or more simulated
delivery, quality or contract issues occur; it does not predict the individual
outcomes separately. The risk factors and actions are rule-based, not SHAP
contributions. Never compare the synthetic metrics with real-data models as
evidence of business accuracy.

## Fresh installation (Linux / Zorin OS)

Open a terminal inside this folder (where `requirements.txt` is located).
Use Python 3.12; the verified environment used Python 3.12.16.
If `python3.12` is not available, use a Conda environment with `python=3.12`
instead of the venv commands.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pip check
python -m src.generate_data
python -m src.train_model
python -m pytest -q
python -m uvicorn src.main:app --host 127.0.0.1 --port 8000
```

Conda alternative (if already installed): `conda create -n procurement-risk python=3.12 -y`,
then `conda activate procurement-risk` and run the commands from pip install onward.

Windows PowerShell alternative (not tested here):
```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m src.generate_data
.\.venv\Scripts\python.exe -m src.train_model
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m uvicorn src.main:app --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000/docs> and use Try it out. Stop with Ctrl+C.
The training command automatically produces seven plots; rerun
`python -m src.plot_training_graphs` if needed.

## API contract

| Method | Route | Meaning |
|---|---|---|
| GET | /health | Process liveness, independent of the model |
| GET | /model-info | Random Forest, framework, dataset type and target |
| POST | /predict | Synthetic risk score, risk level, probability, rule-based factors, actions and notice |
| POST | /predict/what-if | Original and adjusted predictions plus score difference |

Use `examples/sample_request.json` for prediction.
Use `examples/sample_what_if_request.json` for what-if.
Actual request/response examples are in `examples/responses/`.

Scores are rounded to one decimal on a 0–100 scale. Demo thresholds are Low
below 30, Medium from 30 through 64.9, High from 65. The number of earlier late
orders refers to the same 12-month window as the total orders and cannot exceed
it. Invalid bodies receive HTTP 422; a missing configured model returns HTTP
503 on prediction routes and model-info. Liveness remains 200.
Scenario changes in lead time are capped at 365 days; a missing penalty flag
leaves that input unchanged. Scenario differences are not causal estimates.

## Configuration

Training and graph regeneration use the fixed synthetic directories described
below. The API optionally loads a different *trusted demo* artifact by setting
the environment variable `PROCUREMENT_DEMO_MODEL_PATH` to its absolute path.
Unset it to return to the default. `.env.example` documents this option; an
env file is only read when explicitly supplied via Uvicorn's `--env-file`.

Do not accept joblib files from unknown sources. This baseline is intended for
local use only; it has no authentication or organization isolation yet.

## Layout

- `src/` — generation, training, plotting, engine, schemas and API.
- `tests/` — original and expanded baseline regression checks.
- `examples/` — API requests and recorded responses.
- `data/synthetic/` — generated demonstration data (ignored).
- `data/raw/`, `data/processed/` — real data reserved for Phase 2 (ignored).
- `artifacts/synthetic/` — generated synthetic artifacts (ignored).
- `docs/baseline/` — original and rebuilt metrics, test evidence and baseline notes.
- `.github/workflows/baseline.yml` — automated GitHub Actions checks (local
  equivalent verified, hosted workflow not yet run).

## Git history

The delivered repository has a local `phase-01-baseline` branch, an original
snapshot tag `demo-original-v1.0`, and a verified phase tag `demo-phase1-v1.0`.
No remote was updated. Generated data artifacts were removed from active
tracking; the original tag preserves its supplied files.

## Next

Phase 2: acquire and profile the selected real datasets. Actual prediction
targets, decision time, labels and leakage-safe splits follow in Phase 3.
Enterprise authentication, database, language interface and UI remain later phases.

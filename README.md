# Procurement Risk Intelligence Platform

An AI-powered procurement intelligence platform that integrates predictive
machine learning, explainable AI, and local large language models to support
data-driven procurement decisions.

The platform enables users to assess procurement risks, analyze supplier
history, compare hypothetical scenarios, and generate evidence-based
recommendations through a modern, responsive web application.

## Key Features

- **Predictive Analytics:** Machine learning-based receipt-timing probability
  and duration estimation.
- **Explainable AI:** SHAP-based prediction explanations and identification
  of influential factors.
- **Natural Language Interface:** Procurement assessment through structured
  forms or conversational input using Llama 3.2.
- **Scenario Analysis:** What-if comparisons between original and alternative
  procurement profiles.
- **Supplier Management:** Supplier records, historical summaries, purchase
  orders, and contract management.
- **Interactive Dashboard:** Real-time assessment visualizations, analytics,
  and searchable prediction history.
- **Batch Processing:** Bulk CSV assessment, validation, and results export.
- **Automated Reporting:** Professional PDF reports and executive summaries.
- **Enterprise Security:** Role-based access control, organization isolation,
  audit logs, and database recovery.

## Technology Stack

| Category | Technologies |
|---|---|
| Frontend | React, TypeScript, Tailwind CSS, Vite |
| UI and Visualization | Recharts, Motion, Radix UI, Lucide |
| Backend | Python, FastAPI, Pydantic |
| Database | PostgreSQL, SQLAlchemy, Alembic |
| Machine Learning | CatBoost, Scikit-learn, XGBoost, LightGBM |
| Explainable AI | TreeSHAP, Grouped Shapley |
| Large Language Model | Ollama, Llama 3.2 3B |
| Data Engineering | DuckDB, Parquet, pandas, NumPy |
| Experiment Tracking | MLflow |
| Testing | Pytest, Playwright |
| DevOps | Docker, Docker Compose, GitHub Actions |

## System Architecture

```text
React / TypeScript Frontend
            |
       FastAPI Backend
            |
    +-------+-------+
    |               |
Predictive ML    Local LLM
    |               |
Explainable AI   NLP Processing
    |               |
    +-------+-------+
            |
 Recommendations & Reports
            |
       PostgreSQL
```

The architecture separates predictive machine learning from language
generation. Numerical predictions are produced by validated ML models,
while the LLM assists with information extraction and report generation.

## Datasets

The project utilizes real-world procurement datasets for data engineering,
machine learning, and experimental evaluation.

| Dataset | Scale |
|---|---:|
| BPI Challenge 2019 | 1,595,923 events |
| Purchase-order items | 251,734 |
| Purchase documents | 76,349 |
| Italian Tender Hub | 12.45 million source records |
| Final receipt-model development and evaluation cohort | 90,988 records |

The predictive receipt model is trained on BPI data using point-in-time
feature engineering, temporal partitioning, supplier-group isolation,
and separate model calibration.

## Model Performance

### Conditional 30-Day Receipt Prediction

| Metric | Temporal Holdout | Reserved-Supplier Holdout |
|---|---:|---:|
| ROC-AUC | 0.8432 | 0.8246 |
| Average Precision | 0.4758 | 0.2661 |
| Brier Score | 0.08919 | 0.07581 |

### Conditional Receipt Duration Estimation

| Metric | Temporal Holdout | Reserved-Supplier Holdout |
|---|---:|---:|
| Baseline MAE | 9.922 days | 9.265 days |
| Selected Model MAE | 7.017 days | 6.600 days |
| Error Reduction | 29.3% | 28.8% |

The current predictive implementation estimates first recorded ERP
goods-receipt timing conditional on a qualifying receipt within 90 days.
Results are experimental and support human review rather than automated
procurement decisions.

## Project Structure

```text
procurement-risk-prediction/
├── src/
│   ├── data_pipeline/
│   ├── dataset_qualification/
│   ├── model_data/
│   ├── model_training/
│   ├── receipt_models/
│   ├── receipt_intelligence/
│   ├── enterprise/
│   ├── procurement_language/
│   ├── procurement_ui/
│   └── procurement_release/
├── web/
├── migrations/
├── tests/
├── scripts/
├── docs/
├── .github/workflows/
├── Dockerfile.release
├── compose.enterprise.yml
├── requirements-release.txt
└── README.md
```

## Installation and Setup

### Prerequisites

- Python 3.12
- Conda
- Docker Desktop
- Git
- Compatible, locally trained model artifacts
- Ollama (optional)

### Create the Environment

```powershell
conda create -n procurement-risk-training python=3.12 -y
conda activate procurement-risk-training

python -m pip install -r requirements-training.txt -r requirements-release.txt
```

For model preparation and training, refer to the documentation
under `docs/modeling/`.

### Configure PostgreSQL

Start Docker Desktop and configure the database using your verified
local model run ID:

```powershell
$ModelRun = Read-Host "Enter your verified model run ID"

. .\scripts\phase6\configure.ps1 -StartDatabase -ModelRun "$ModelRun"

python -m alembic -c alembic-enterprise.ini upgrade head
```

### Configure Ollama

```powershell
ollama pull llama3.2:3b
```

### Create the Administrator

For a new installation:

```powershell
python -m src.enterprise.bootstrap --org procurement-lab --name "Procurement Lab" --username admin
```

### Run the Application

```powershell
.\scripts\phase9\run.ps1 -EnableOllama
```

| Service | URL |
|---|---|
| Web Application | http://127.0.0.1:8080/ui/ |
| API Documentation | http://127.0.0.1:8080/docs |

## Testing and Performance

| Verification | Result |
|---|---|
| Automated regression tests | 153/153 passed |
| End-to-end browser testing | Passed |
| Database integration | Passed |
| Model prediction consistency | Passed |
| Organization isolation | Passed |
| Database recovery rehearsal | Passed |
| ML prediction latency (P95) | 2.53 seconds |
| Peak API memory usage | Approximately 356 MiB |

These results were recorded during development-host verification,
before production deployment certification.

## Security

- Argon2id password hashing.
- Role-based access control.
- Secure, expiring authentication sessions.
- PostgreSQL row-level security.
- Request validation and rate controls.
- Organization-specific audit logs.
- Database backup and restoration.

## Future Roadmap

- Independent model validation.
- Model monitoring and drift detection.
- Advanced supplier analytics.
- Additional qualified procurement-risk models.
- ERP integration.
- Automated procurement alerts.
- Production deployment and scalability.

## Dataset References

- [BPI Challenge 2019](https://doi.org/10.4121/uuid:d06aff4b-79f0-45e6-8ec8-e19730c248f1)
- [Italian Tender Hub](https://doi.org/10.5281/zenodo.12179651)

## Project Status

**Local Release Candidate — Functionally Verified**

An end-to-end procurement intelligence platform demonstrating real-world
data engineering, predictive machine learning, explainable AI, local
LLM integration, full-stack development, and enterprise-oriented
software engineering practices.
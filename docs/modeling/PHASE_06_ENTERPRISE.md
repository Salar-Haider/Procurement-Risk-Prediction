# Phase 06 · Enterprise backend — development implementation
22 December 2026 · Windows setup and PostgreSQL integration verification

The new FastAPI service is deliberately separate from the existing synthetic demo (src.main:app).
It uses the locally verified Phase 04D + Phase 05 receipt model, never a synthetic fallback. No
retraining, new dataset, Ollama, frontend, or GPU is required. The supported predictions are conditional
first ERP goods-receipt posting timing only; they do not predict actual delivery, contractual delay, no
receipt, quality, cost or universal procurement risk.

## 1. Windows setup

Use the existing Python 3.12 procurement-risk-training Conda environment. Download the Phase 6 ZIP to
Downloads and extract into the project root (not into an extra nested directory).

```powershell
cd "$env:USERPROFILE\OneDrive\Desktop\PRP\procurement-risk-prediction-phase1"
conda activate procurement-risk-training
Expand-Archive -LiteralPath "$env:USERPROFILE\Downloads\Procurement_Phase6_Update.zip" -DestinationPath (Get-Location).Path -Force
python -m pip install -r requirements-enterprise.txt
python -m pip check
```

### PostgreSQL (recommended local Docker Desktop path)
Run `docker --version` and `docker compose version`. If Docker Desktop is not installed, use the
official Windows installer/instructions: https://docs.docker.com/desktop/setup/install/windows-install/
Start Docker Desktop using Linux containers and WSL 2. Verify virtualization/WSL requirements before
installation. Your 16 GB RAM is reasonable for this local development workload; no GPU required.
A native dedicated PostgreSQL installation is also possible, but this package's automated
configuration targets Docker Compose. Ask for native provisioning instructions if Docker is unavailable.

```powershell
. .\scripts\phase6\configure.ps1 -StartDatabase
python -m alembic -c alembic-enterprise.ini upgrade head
```

The dot followed by a space is important: the script sets environment variables in the current
PowerShell session. It generates two independent random passwords in
%LOCALAPPDATA%\PRP-data\enterprise\phase6.env (not in OneDrive), initializes a dedicated
database and non-owner runtime role, exposes only 127.0.0.1:55432, and selects your own Phase 4D run
e96d74cc822f. The Compose definition uses the supported postgres:16 minor-release track, not a pinned
image digest. Do not replace the passwords after the volume is initialized. If PowerShell blocks the
reviewed script, enable it only for the current session with
`Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass`. Do not change machine-wide policy.
Keep credentials private. Do not share the environment file, URLs, login password, bearer tokens,
assessment contents or model data.

### Run the actual integration verification
```powershell
python -m src.enterprise.verify --real-model
```

This command creates a fresh random-name disposable database on the configured server, migrates it,
checks schema drift, runs the new real-PostgreSQL backend integration tests plus the prior receipt
tests, tests the actual trusted model and API/batch prediction parity, verifies migration downgrade
and re-upgrade **only on the disposable database**, and removes it. It does not change or drop
the application database or user's existing data. Owner database connection needs permission to
create/drop the generated disposable test DB and the runtime role must be provisioned. The
aggregate phase6_report.json is written beneath
%LOCALAPPDATA%\PRP-data\data\processed\enterprise_verification\<run_id>.
Share only that report and nonsensitive terminal summary. If a cleanup or migration fails, do not
delete your database volume, rerun destructive migration commands, or weaken the checks. Report
the error for diagnosis.

### Create your actual administrator and start the API
After the verification succeeds:
```powershell
python -m src.enterprise.bootstrap --org procurement-lab --name "Procurement Lab" --username admin
.\scripts\phase6\run.ps1
```

Choose and confirm your own strong password (at least 12 characters); it is prompted privately,
not added to a command or echoed. Provisioning refuses an existing organization; do not create
duplicate administrators or default credentials. The launch script temporarily removes the
owner URL from the API subprocess environment, hosts on 127.0.0.1:8080 with one worker, and
does not trust forwarded proxy headers.

Open http://127.0.0.1:8080/health/ready and http://127.0.0.1:8080/docs. The first must
return database=true, experimental_model=true, production_model_approved=false. The second
is the interactive API reference; it is not the future premium frontend.

Use POST /api/v1/auth/login with organization procurement-lab, username admin and your local
password. Copy the access_token into Swagger's Authorize dialog (HTTP Bearer). Do not put it
in URLs or share it in the chat. Tokens expire after 8 hours, can be revoked with logout, and
are revoked on access changes. Use the admin endpoint to create an analyst or reviewer account.
The enterprise API has no unauthenticated registration and no default login.

For subsequent sessions, activate the environment and dot-source configure.ps1 without
-StartDatabase if the database is still running; run with -StartDatabase if stopped. The script
reuses the saved passwords. Stop the API with Ctrl+C. To stop the database without deleting its
persistent volume, use the same compose project:
```powershell
docker compose --project-name prp_phase6 --env-file (Join-Path $env:PRP_DATA_ROOT "enterprise\phase6.env") -f compose.enterprise.yml stop
```
Do not remove the database volume. Retention and backup/restore policies remain future release work.

## 2. API and role matrix
All routes below are under /api/v1, except the two health endpoints.

| Capability | Administrator | Analyst | Reviewer |
| --- | --- | --- | --- |
| Login, logout, own identity | Yes | Yes | Yes |
| Create/change access and list organization users | Yes | No | No |
| Read suppliers, orders, contracts, outcomes, supplier summaries | Yes | Yes | Yes |
| Register suppliers, orders, contracts, append observed outcomes | Yes | Yes | No |
| Save assessment, scenario, CSV preview, process/retry | Yes | Yes | No |
| Read assessment history, scenarios, batches, export | Yes | Yes | Yes |
| Read organization audit | Yes | No | No |

The organization is resolved from the authenticated opaque session, never a caller-supplied
organization_id in a resource request. Tenant tables carry organization_id and database-enforced
RLS plus composite foreign keys. Random UUIDs are resource identifiers, **not** permission checks.
Cross-tenant reads and writes return not found; role violations return forbidden. User and session
records are tenant scoped. Passwords use Argon2id and are never returned. The runtime login role is
not a table owner or superuser and cannot delete data or update immutable assessments/audit events.
Owner credentials are for local bootstrap/migrations/testing only.

| Method/path | Function |
| --- | --- |
| GET /health/live, /health/ready | Separate liveness and DB/model readiness |
| POST /auth/login, /auth/logout; GET /auth/me | Expiring opaque sessions |
| GET/POST /users; PATCH /users/{id} | Administrator role and activation management |
| GET/POST /suppliers; GET /suppliers/{id}, /suppliers/{id}/summary | Registry and descriptive counts |
| GET/POST /contracts; GET /contracts/{id} | Register and retrieve linked contracts |
| GET/POST /orders; GET /orders/{id} | Register and retrieve purchase-order items |
| GET/POST /orders/{id}/outcomes | Evidence-referenced reported observations |
| GET /model | Active model fingerprint and research-only status |
| POST /assessments; GET /assessments, /assessments/{id} | Persist exact input, model version, results; filter by supplier/order/status |
| GET/POST /assessments/{id}/scenarios; GET /scenarios/{id} | Immutable baseline and independent hypothetical input |
| GET /batches/template, GET/POST /batches | CSV template, preview, and batch list |
| GET /batches/{id}; POST /batches/{id}/process, /retry | Durable bounded processing and row progress |
| GET /batches/{id}/export | CSV statuses and supported conditional numerical estimates |
| GET /audit | Organization activity audit for admins |

Schema paths, Pydantic validation, status codes and Swagger request structures come from generated
OpenAPI. All 12 model fields follow Phase 5 validation. Assessments must reference an existing
organization-owned order. Set history_cutoff_date to the registered decision_date and only attest
source_attested=true if confirmed against strictly prior records, excluding same-day events and
the current document. This is **user attestation**, not independently verified real-time data.
Do not guess history or report unsupported dimensions as valid.

Metadata (supplier name, contract due date, description, outcome notes) is not fed into the model.
Observed outcomes are manual evidence-referenced records, not automatically qualified ground truth,
model features, or training labels. The supplier summary is activity counts, not a general supplier
risk score. Business objects are create/list/retrieve and append-only for outcomes; edit/archive,
full purchasing workflows and structured outcome qualification are not implemented.

A single assessment optionally accepts an Idempotency-Key HTTP header; reuse the same key only
for identical order/profile/model. It returns the existing assessment on replay. A scenario uses a
complete hypothetical profile, compares to the exact saved baseline without recomputing it, must
use identical active model provenance, and suppresses differences if either side is unsupported.
Factual records and baseline estimates are unchanged.

## 3. Batch workflow
GET /batches/template returns exact UTF-8 CSV header. Use the exact order of columns, UUID
order_id belonging to your organization, ISO cutoff date, source_attested=true, and 12 profile
features. Blank nullable profile fields become null. Rates use fractions, not percentages.
Send the file as the raw text/csv request body (not multipart or Excel workbook).

POST /batches validates, creates a preview and returns per-row status, normalized valid input,
error category, counts and batch ID. Limits: 256 KiB, 250 records, 1 MiB overall API body limit.
Invalid rows never get model scores. Identical file bytes plus same organization and model return
the same batch; normalized duplicate input rows in the same batch are marked invalid. Different
files can intentionally produce distinct assessments; this is not universal deduplication.

POST /batches/{id}/process with {"limit":5} processes up to five pending rows per request
(max ten). Each successful call commits durable progress; failures use savepoints and generic errors.
A crashed/interrupted uncommitted step rolls back, not silently producing half-saved results.
POST /retry requeues retryable failed rows up to three attempts, not invalid rows; process again.
GET /batches/{id} gives current status and row results; export contains row metadata, assessment IDs,
numbers and error codes, and never creates an additional score. All routes are role-checked and
tenant-scoped. Parallel requests for the same batch serialize via transaction advisory lock.
No independent task queue, background worker, spreadsheet formulas or distributed job scheduler.

## 4. Architecture and files
- src/enterprise/app.py: factory, request byte bounds, liveness/readiness and sanitized errors.
- config.py: runtime settings; db.py: sessions/RLS scope, resource ownership, audit helpers.
- models.py + migrations/: 13 relational tables with tenant foreign keys, checks, row policies,
  initial migration, schema drift control and Alembic template. Model versions are shared,
  provenance-only catalog entries; organizations are looked up internally for authentication.
- schemas.py: Pydantic contracts, receipt profile validation and explicit abstention result.
- security.py: Argon2id, SHA-256 digests of high-entropy opaque tokens, 8-hour expiry,
  logout, current role/activation, local per-peer login throttling.
- model_service.py: Phase 4D verification + Phase 5 adapter, one locked native inference engine,
  version hash, no fallback; services.py: saved typed assessments and scenarios.
- routes.py: v1 endpoints; batch.py: CSV preview, retry, bounded transactional processing, export.
- bootstrap.py: local organization/admin; verify.py: disposable-DB reconciliation and aggregate report.
- compose.enterprise.yml and scripts/phase6/: Windows Docker development setup.
- tests/test_enterprise_api.py: real PostgreSQL route, cross-tenant and SQL constraint/RLS,
  role, session, concurrency, abstention, retry and real model integration tests.

## 5. Evidence and remaining gates
Host verification uses PostgreSQL 16.2 via a temporary local TCP-only test cluster; app dependencies
are pinned, DB owner and prp_runtime credentials distinct. The real frozen host Phase 4D artifact
5fa4f07aeff6 is loaded, not trained. Tests verify single/batch parity, original baseline preservation,
invalid inputs, model unavailability, direct RLS with no context and cross-tenant attempts,
cross-tenant composite FKs, roles, expiry, revocation, request limits, partial failure and retry,
simultaneous duplicate single/batch requests, exports, and database migration/schema compatibility.
Other project demo/API and full data suite not rerun; the relevant 25 prior receipt tests are included.
One Starlette TestClient/httpx deprecation warning was observed; tests pass. Docker Desktop and the
PowerShell scripts have not been executed on Windows here. The Compose YAML and shell syntax were
checked; your Windows verification is required.

This is enterprise-oriented **local-development backend**, not public-production certification.
No internet exposure, TLS gateway, distributed login limits, MFA/SSO, service-wide secret vault,
backup/restore validation, password reset/account recovery workflow, retention jobs, tamper-evident
audit storage, penetration/load testing, or distributed worker queue yet. Database administrator
access remains privileged; RLS is not protection against a trusted DB superuser or compromised
application runtime. No cross-platform hardware performance promise. Review those controls in
Phase 9 before deployment. Keep the current service bound to localhost and do not proxy it publicly.
Report only aggregate verification. Phase 7 will consume the validated backend contracts to parse
human-language inputs and verbalize only verified numbers and recommendations.

**Final host evidence:** run 531f521a7d2b; 33 tests passed (8 grouped enterprise integration tests and 25 prior receipt tests), no failures or skips, 12.65 seconds for tests and 24.944 seconds for full disposable verification. PostgreSQL 16.2, schema drift check, downgrade/re-upgrade and test DB removal passed. The generated report contains exact code hashes and model provenance.

Design references: [PostgreSQL row security](https://www.postgresql.org/docs/current/ddl-rowsecurity.html), [FastAPI authentication and Argon2 guidance](https://fastapi.tiangolo.com/tutorial/security/oauth2-jwt/), [SQLAlchemy session transactions](https://docs.sqlalchemy.org/en/20/orm/session_transaction.html), [Docker Compose up](https://docs.docker.com/reference/cli/docker/compose/up/).

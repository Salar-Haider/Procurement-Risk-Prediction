# Procurement Risk Intelligence Platform — Phase 09
## Local release candidate | Windows PowerShell | 22 December 2026

The Phase 8 UI was accepted visually by the user. Phase 9 extends it with independent functional verification, local service hardening, a patched frontend build, performance evidence, recovery rehearsal, repeatable CI and optional isolated container staging. No model retraining, schema change, dataset replacement, or second LLM is required.

**Use only for an experimental, human-reviewed conditional estimate:** probability that the **first recorded ERP goods receipt** occurs after 30 days, and conditional duration, among a qualified population with an observed receipt within 90 days. This is not a prediction of physical delivery, contractual lateness, overall procurement risk, failure, quality, price loss, or supplier reliability. Do not automatically approve or reject suppliers using the estimate.

## 1. Install on your existing Windows project (recommended)

1. Stop the existing Phase 8 Uvicorn server with Ctrl+C. Leave Docker Desktop and its existing PostgreSQL volume intact.
2. Download the Phase 9 ZIP to Downloads. Open PowerShell in your **existing** project. Extract the additive update into that project; it contains the precompiled frontend and all new code.

```powershell
cd "$env:USERPROFILE\OneDrive\Desktop\PRP\procurement-risk-prediction-phase1"
Expand-Archive -LiteralPath "$env:USERPROFILE\Downloads\Procurement_Phase9_Update.zip" -DestinationPath "." -Force
conda activate procurement-risk-training
. .\scripts\phase6\configure.ps1 -StartDatabase
.\scripts\phase9\run.ps1 -EnableOllama
```

Open http://127.0.0.1:8080/ui/ and sign in with the existing organization and account. Your model run e96d74cc822f and locally installed llama3.2:3b are reused. The update includes a built UI, so **no npm installation or build is required for normal use**. The existing Phase 6 configuration preserves established passwords. If Docker Desktop is stopped, start it and wait for its engine before rerunning the configure command. No new migration is needed for this release candidate.

Use a second PowerShell window for administration. Do not type the connection URL or credentials into a chat. This is a local-only release candidate: the browser and API must be reached using localhost, 127.0.0.1, or [::1]. Do not forward ports, share the URL externally, or expose the API to your network.

## 2. What is new

- Request boundary: rejects untrusted hosts/origins, ambiguous framing, compressed request bodies, non-JSON bodies on JSON endpoints, and file bodies above 256 KiB. Normal writable JSON endpoints allow 32 KiB; request body deadline is 15 seconds. A process-local 24-request ceiling prevents unlimited concurrent application work. Overload yields 503 with a retry hint.
- Global no-store, frame protection, referrer restriction, nosniff and permissions-policy headers. Unexpected request exceptions return a generic response, and the launcher disables Uvicorn access logs. This is not a complete security audit.
- Existing tenant isolation, permission boundaries, validated history attestations, immutable recorded model evidence, CSV row limits, audit trails and fail-closed model load remain.
- Vite 7.3.8 replaces 7.2.2, based on the dependency audit; prebuilt frontend preserves the accepted visual interface.
- Local PostgreSQL backup, isolated restore rehearsal and expired session retention. All business records are retained by default; no automatic business-data deletion.
- Optional separate staging container deployment. It uses port 8081, a separate database volume and independent credentials, so the existing database is not replaced.
- Test-only release verification workflow and reproducible security tests. Pinned ML model versions remain unchanged.

## 3. Backup and safe recovery

Optional: while the Phase 6 DB is running, open a second PowerShell window in the same project:

```powershell
conda activate procurement-risk-training
. .\scripts\phase6\configure.ps1
.\scripts\phase9\backup.ps1 -Rehearse
```

The backup uses PostgreSQL's custom dump format and its restore utility. The rehearsal creates a unique disposable database, verifies schema, forced RLS, runtime role checks and counts, then removes **only** that generated database. It never overwrites or drops the operational database. The native PostgreSQL tool path was exercised on the development host; the Docker Desktop execution wrapper has not been run in this host. Restore only archives created by you and trusted as authentic, not files from unknown sources. The dump contains confidential business records and session/password hashes; keep it protected under local AppData, not OneDrive or Git. Use appropriately restricted Windows ACLs and encrypted backup storage; the archive itself is **not encrypted**. The SHA-256 printed at backup is a file integrity fingerprint, not encryption. Record it separately if maintaining backup inventory.

For a real recovery: stop writes; preserve the failed database and volume; restore a known clean backup into a new dedicated database; verify owner/runtime permissions, tenant isolation, counts, known recovered assessments and backup checksum. Revoke restored sessions before opening it to users. Only after a reviewer signs off, point a separately configured API at that recovered database. Phase 9 does not automate production cutover or destructive restores.

Optional expired session cleanup (dry run, explicit organization slug):
```powershell
python -m src.procurement_release.retention --org YOUR_ORGANIZATION_SLUG --days 30
```
Only add `--apply` after reviewing the count. It deletes sessions whose expiry is older than 30 days, not users/orders/assessments or audit records. Choose a longer retention period if required. Business retention policies need a separate decision.

## 4. Optional isolated container staging (not required on laptop)

The native Windows route above is preferred: your Llama model is already installed and working. Docker staging is provided separately but the container build/run was not available on the verification host and is **not certified**.

```powershell
.\scripts\phase9\staging.ps1 -Start
.\scripts\phase9\staging.ps1 -Provision
```
Provision an administrator with a new strong password; use organization `staging` at http://127.0.0.1:8081/ui/. It is a fresh database, not a copy of existing business data. The image uses a nonroot API user, read-only filesystem, dropped capabilities, dedicated network and read-only model mount. It does not bake in the model, private dataset or passwords. Native and container environments require matching Python package versions. Model verification must pass before readiness becomes healthy.

Optionally include the local-only Ollama sidecar by using `-EnableOllama` with the staging launcher. This uses a separate Ollama model volume, not the host's installed model. It accesses only the fixed internal service endpoint and does not publish an Ollama port. A model must be present inside the container volume; use the native launcher instead to avoid a separate model download. No sidecar model execution or real container build has been verified here.

To stop staging without removing its named volume:
```powershell
.\scripts\phase9\staging.ps1 -Stop
```
If optional Ollama was enabled, use `-Stop -EnableOllama`. Do not use `down -v`. Do not change generated passwords or reuse the Phase 6 database.

## 5. Verification and rollback

The companion JSON records actual host test counts, browser results, load, recovery and remaining release gates. The user is not asked to manually reproduce the functional test suite. A future maintainer can run `python -m src.procurement_release.verify --real-model` after configuring the established owner/runtime connections: it creates and removes its own disposable test database and leaves the application database untouched. It uses the local trusted ML artifact; private input data is not transferred. The release CI workflow runs separate disposable business fixtures, not private data. Hosted CI has not been executed by us.

To revert the local hardening without changing the database, stop Phase 9 and run `scripts/phase8/run.ps1 -EnableOllama` (same API/schema and accepted frontend; assets were rebuilt with patched Vite). Do not roll back to the vulnerable Vite dev server. To restore a prior UI build, use the previously supplied Phase 8 ZIP offline, but recognize its old build-tool advisory; rebuilding from the patched lockfile is preferable.

Release is **not approved for public deployment or unreviewed operational decisions**. The remaining Python dependency advisories, actual Docker image/Windows staging deployment, external user pilot, and model validity in real deployment cohorts remain gates. No claims are made about measured performance on the Ryzen laptop, external hardware, or connected systems. Current results are host measurements with a disposable database and independently verified reference model. The actual installed Windows LLM passed earlier Phase 7B checks but the host browser run used deterministic language fallback; this is not a second real-Llama benchmark.

References: PostgreSQL documentation https://www.postgresql.org/docs/16/app-pgdump.html and https://www.postgresql.org/docs/16/app-pgrestore.html. Dependency advisories are listed in the companion report.

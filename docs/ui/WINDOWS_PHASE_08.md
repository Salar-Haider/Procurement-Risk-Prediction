# Phase 8 — PRP Intelligence | Windows implementation

## What is included
This is an additive update to the project that completed Phase 7B. It includes the entire React/TypeScript frontend source and pinned npm lockfile; the production build is already bundled. It adds a premium local workspace with light/dark mode, animated page and navigation transitions, responsive layout, real overview analytics and search, structured/natural-language assessment workbench, recommendation and explanation report, PDF export, scenarios, supplier comparison, contracts/POs/outcomes, CSV batch workflow, account roles and audit logs.

**No retraining, new LLM download, dataset download, schema migration or existing database reset is required.** It reuses your trained model run e96d74cc822f and installed llama3.2:3b. Conditional receipt scope and no-production-approval status remain unchanged.

## 1. Apply the ZIP overlay
Download the update ZIP to Downloads. Close any running Uvicorn server with Ctrl+C. Make sure you are in your existing project folder, not an extra nested folder.
Open PowerShell:

```powershell
cd "$env:USERPROFILE\OneDrive\Desktop\PRP\procurement-risk-prediction-phase1"
conda activate procurement-risk-training
$Zip = Join-Path $env:USERPROFILE "Downloads\Procurement_Phase8_Update.zip"
Expand-Archive -LiteralPath "$Zip" -DestinationPath "." -Force
python -m pip install -r requirements-ui.txt
```

If the browser gave the ZIP another filename, set $Zip to that exact downloaded path. This ZIP contains only additive Phase 8 files. The existing data and model outside OneDrive remain untouched.

## 2. Start the services
Open Docker Desktop and wait until its engine is running. Ensure Ollama is running, then:

```powershell
docker info
ollama list
. .\scripts\phase6\configure.ps1 -StartDatabase
.\scripts\phase8\run.ps1 -EnableOllama -Model llama3.2:3b
```

The server must remain running. Open another PowerShell window or your browser:

```powershell
Start-Process "http://127.0.0.1:8080/"
```

Use the same organization slug, username and password you set in Phase 6. If the organization already exists, do not bootstrap it again. If you never provisioned an organization, stop the server, configure the environment and run:
```powershell
python -m src.enterprise.bootstrap --org procurement-lab --name "Procurement Lab" --username admin
```
Choose a private password of at least 12 characters when prompted. Restart the Phase 8 API. If the model is unavailable, check the existing configured model run and data root, not a new model. If Ollama is unavailable, run scripts/phase8/run.ps1 without -EnableOllama for deterministic extraction/template reporting.

## 3. Try the interface
- Overview: no invented data, so charts are empty until saved assessments exist.
- Suppliers → Register supplier.
- Contracts: optional; register a real contract if appropriate.
- Purchase orders → Register purchase order and select supplier; decision date becomes the exact history cutoff.
- New assessment → select registered PO; use structured fields or natural-language extraction. For known values, enter verified source records only; set unknown explicitly. Apply draft, review and attest, then predict and save.
- Open the result to inspect the probability, duration, support, explanations, recommended actions and limitations. Generate an executive narrative and export the saved PDF. Try a hypothetical comparison; not causal.
- Assessment history, supplier comparison, batch preview/processing/export, user roles/audit and Model & system are available in navigation.
- Ctrl+K opens quick navigation; the moon/sun button changes theme. Mobile sidebar is available from the menu.

## 4. Optional local acceptance test (recommended before Phase 9)
This part requires Node.js (22.12+ or 24 LTS) and npm; not required to run the shipped UI. In root, stop the Phase 8 server (Ctrl+C); leave Docker running.
```powershell
node --version
npm.cmd --version
cd web
npm.cmd ci
npx.cmd playwright install chromium
cd ..
. .\scripts\phase6\configure.ps1 -StartDatabase
python -m src.procurement_ui.verify
```
This runs against a disposable generated test database, not your operational DB, using your frozen model and the deterministic language fallback (your actual Ollama was qualified in Phase 7B). Test screenshots and a PDF are private artifacts in web/test-results. Share only the generated aggregate phase8_report.json path/file. No need to manually write code or configure a browser test fixture. The verify launcher removes the disposable database when possible, even on failure. If a cleanup warning occurs, do not delete your operational DB.

## Notes and limitations
- This is an enterprise-style **research pilot** interface, not a certified production product or a validated overall procurement-risk model. Conditional results are limited to first recorded ERP goods receipt among qualifying receipts within 90 days. The model cannot establish contract breach, physical delivery, quality, cost overrun, financial loss or overall supplier reliability.
- No monetary fields or loss calculation were added. Charts display actual saved assessments, not live historical ERP records or external scores. Date filters are UTC; supplier registry counts are all time.
- Browser memory-only authentication: a refresh requires a new login; no bearer token in browser storage. PDF typography is qualified for English/Latin text only, not full RTL or CJK support. The exact installed llama3.2:3b is optional language assistance; no score passes through it.
- The design uses original implementation informed by publicly available UI/UX Pro Max and Taste Skill guidance. No unknown external skill installation scripts, online fonts or external animation services are used.
- Phase 9 still requires formal dependency/security, load, deployment, recovery and acceptance gates.

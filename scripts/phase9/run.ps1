param([switch]$EnableOllama,[string]$Model="llama3.2:3b")
if (-not $env:PRP_DATABASE_URL) { throw "Dot-source scripts/phase6/configure.ps1 first." }
if ($Model -notin @("llama3.2:1b","llama3.2:3b","qwen2.5:1.5b","qwen2.5:3b","mistral:7b")) { throw "Unsupported local model tag." }
$owner = $env:PRP_MIGRATION_DATABASE_URL
Remove-Item Env:PRP_MIGRATION_DATABASE_URL -ErrorAction SilentlyContinue
Remove-Item Env:PRP_OLLAMA_CONTAINER -ErrorAction SilentlyContinue
$env:PRP_OLLAMA_MODEL = $Model
$env:PRP_LANGUAGE_ENABLED = if ($EnableOllama) { "1" } else { "0" }
try {
    python -m uvicorn src.procurement_release.app:create_app --factory --host 127.0.0.1 --port 8080 --workers 1 --no-proxy-headers --no-access-log --timeout-keep-alive 5
} finally {
    if ($owner) { $env:PRP_MIGRATION_DATABASE_URL = $owner }
    Remove-Variable owner -ErrorAction SilentlyContinue
}

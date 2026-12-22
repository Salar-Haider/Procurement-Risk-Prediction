# The API subprocess receives only the limited runtime database credential.
if (-not $env:PRP_DATABASE_URL) { throw "Dot-source configure.ps1 before starting the API." }
$owner = $env:PRP_MIGRATION_DATABASE_URL
Remove-Item Env:PRP_MIGRATION_DATABASE_URL -ErrorAction SilentlyContinue
try {
    python -m uvicorn src.enterprise.app:create_app --factory --host 127.0.0.1 --port 8080 --workers 1 --no-proxy-headers
} finally {
    if ($owner) { $env:PRP_MIGRATION_DATABASE_URL = $owner }
    Remove-Variable owner -ErrorAction SilentlyContinue
}

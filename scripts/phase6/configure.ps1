# Dot-source from PowerShell after activating your procurement-risk-training environment.
# Development only. Creates random local secrets outside the OneDrive project.
param(
    [switch]$StartDatabase,
    [string]$DataRoot = (Join-Path $env:LOCALAPPDATA "PRP-data"),
    [string]$ModelRun = "e96d74cc822f"
)
if ($ModelRun -notmatch '^[0-9a-f]{12}$') { throw "Invalid model run ID" }
$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$SecretDirectory = Join-Path $DataRoot "enterprise"
$SecretPath = Join-Path $SecretDirectory "phase6.env"
if (-not (Test-Path -LiteralPath $SecretPath)) {
    if (-not $StartDatabase) { throw "Run configure.ps1 -StartDatabase first to generate local credentials." }
    New-Item -ItemType Directory -Path $SecretDirectory -Force | Out-Null
    function New-PrpSecret {
        $bytes = New-Object byte[] 32
        $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
        try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
        return ([BitConverter]::ToString($bytes)).Replace("-", "").ToLowerInvariant()
    }
    $ownerSecret = New-PrpSecret
    $runtimeSecret = New-PrpSecret
    # CreateNew prevents clobbering a previously generated credential file.
    $stream = [System.IO.File]::Open($SecretPath, [System.IO.FileMode]::CreateNew)
    try {
        $writer = [System.IO.StreamWriter]::new($stream, [System.Text.UTF8Encoding]::new($false))
        try {
            $writer.WriteLine("PRP_DB_OWNER_PASSWORD=$ownerSecret")
            $writer.WriteLine("PRP_DB_RUNTIME_PASSWORD=$runtimeSecret")
        } finally { $writer.Dispose() }
    } finally { $stream.Dispose() }
}
$secrets = @{}
foreach ($line in (Get-Content -LiteralPath $SecretPath)) {
    if ($line -notmatch '^(PRP_DB_OWNER_PASSWORD|PRP_DB_RUNTIME_PASSWORD)=([0-9a-f]{64})$') {
        throw "Credential file has invalid content. Do not share or overwrite it."
    }
    $secrets[$Matches[1]] = $Matches[2]
}
if ($secrets.Count -ne 2) { throw "Credential file incomplete. Do not delete database volume." }
$env:PRP_MIGRATION_DATABASE_URL = "postgresql+psycopg://prp_owner:$($secrets['PRP_DB_OWNER_PASSWORD'])@127.0.0.1:55432/prp_enterprise"
$env:PRP_DATABASE_URL = "postgresql+psycopg://prp_runtime:$($secrets['PRP_DB_RUNTIME_PASSWORD'])@127.0.0.1:55432/prp_enterprise"
$env:PRP_DATA_ROOT = $DataRoot
$env:PRP_MODEL_RUN = $ModelRun
# This project uses your own locally trained Phase 4D artifact only.
$env:PRP_TRUST_LOCAL_MODEL = "1"
$env:PRP_THREADS = "2"
if ($StartDatabase) {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        throw "Docker Desktop is not installed. Install/start Docker Desktop or configure a dedicated native PostgreSQL server. See the guide."
    }
    docker compose --project-name prp_phase6 --env-file "$SecretPath" -f "$ProjectRoot\compose.enterprise.yml" up -d --wait --wait-timeout 120
    if ($LASTEXITCODE -ne 0) { throw "PostgreSQL startup failed. Do not remove your volume or change its generated passwords." }
}
Write-Host "Phase 6 environment configured. Credentials remain local. Model run: $ModelRun"
# Remove transient secret variables from the interactive shell (environment still holds the URLs).
Remove-Variable secrets,ownerSecret,runtimeSecret -ErrorAction SilentlyContinue

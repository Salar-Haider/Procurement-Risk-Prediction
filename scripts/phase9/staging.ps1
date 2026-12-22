# Optional isolated container staging; does not touch Phase 6 volume or port.
param([switch]$Start,[switch]$Provision,[switch]$Stop,[switch]$EnableOllama)
$ErrorActionPreference = "Stop"
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$DataRoot = Join-Path $env:LOCALAPPDATA "PRP-data"
$secretDir = Join-Path $DataRoot "enterprise"
$secret = Join-Path $secretDir "phase9-staging.env"
if (-not (Test-Path -LiteralPath $secret)) {
  if (-not $Start) { throw "Use -Start first to generate separate staging credentials." }
  New-Item -ItemType Directory -Path $secretDir -Force | Out-Null
  function New-Secret {
    $bytes = New-Object byte[] 32
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
    return ([BitConverter]::ToString($bytes)).Replace("-","").ToLowerInvariant()
  }
  $stream = [System.IO.File]::Open($secret,[System.IO.FileMode]::CreateNew)
  try {
    $writer = [System.IO.StreamWriter]::new($stream,[System.Text.UTF8Encoding]::new($false))
    try {
      $writer.WriteLine("PRP_STAGING_OWNER_PASSWORD=$(New-Secret)")
      $writer.WriteLine("PRP_STAGING_RUNTIME_PASSWORD=$(New-Secret)")
    } finally { $writer.Dispose() }
  } finally { $stream.Dispose() }
}
$env:PRP_DATA_ROOT = $DataRoot
$env:PRP_MODEL_RUN = "e96d74cc822f"
$compose = @("compose","--project-name","prp_phase9_staging","--env-file",$secret,"-f",(Join-Path $projectRoot "compose.release.yml"))
if ($EnableOllama) { $compose += @("-f",(Join-Path $projectRoot "compose.release-ollama.yml")) }
if ($Start) {
  & docker @compose up -d --build --wait --wait-timeout 600
  if ($LASTEXITCODE -ne 0) { throw "Staging failed. Existing Phase 6 database is untouched." }
  Write-Host "Staging: http://127.0.0.1:8081/ui/"
}
if ($Provision) {
  & docker @compose run --rm --no-deps migrate python -m src.enterprise.bootstrap --org staging --name "Staging organization" --username admin
  if ($LASTEXITCODE -ne 0) { throw "Staging administrator provisioning failed." }
}
if ($Stop) {
  & docker @compose down
  if ($LASTEXITCODE -ne 0) { throw "Staging stop failed." }
}

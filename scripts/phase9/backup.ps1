# Backup to local profile, never OneDrive. Existing Phase 6 configuration required.
param([switch]$Rehearse)
$ErrorActionPreference = "Stop"
if (-not $env:PRP_MIGRATION_DATABASE_URL) { throw "Dot-source scripts/phase6/configure.ps1 first." }
$folder = Join-Path $env:PRP_DATA_ROOT "enterprise\backups"
New-Item -ItemType Directory -Path $folder -Force | Out-Null
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$file = Join-Path $folder "prp-$stamp.dump"
python -m src.procurement_release.backup backup "$file" --docker
if ($LASTEXITCODE -ne 0) { throw "Backup failed. Do not alter your database volume." }
if ($Rehearse) {
    python -m src.procurement_release.backup restore-rehearsal "$file" --docker
    if ($LASTEXITCODE -ne 0) { throw "Restore rehearsal failed. Original database is untouched." }
}
Write-Host "Private backup stored in local AppData. Protect it, never share or sync it."

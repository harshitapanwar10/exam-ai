# Windows PowerShell. Usage:  $env:DATABASE_URL="postgresql://..."; .\scripts\restore_db.ps1 backups\examai-YYYYMMDD-HHMMSS.dump
param([Parameter(Mandatory=$true)][string]$File)
if (-not $env:DATABASE_URL) { throw "Set DATABASE_URL first." }
if (Test-Path "$File.sha256") {
  if ((Get-FileHash $File -Algorithm SHA256).Hash -ne (Get-Content "$File.sha256").Trim()) { throw "Checksum mismatch - file is corrupt." }
}
if ((Read-Host "This overwrites data in the target database. Type RESTORE to continue") -ne "RESTORE") { "Cancelled."; exit 1 }
pg_restore --dbname="$env:DATABASE_URL" --clean --if-exists --no-owner --no-privileges --single-transaction "$File"
if ($LASTEXITCODE -ne 0) { throw "pg_restore failed" }
"Restore finished. Now run: python manage.py migrate; python manage.py enable_rls"

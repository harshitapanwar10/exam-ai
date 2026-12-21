# Windows PowerShell. Usage:  $env:DATABASE_URL="postgresql://user:pass@host:5432/db"; .\scripts\backup_db.ps1 [-OutDir backups]
# Needs PostgreSQL client tools (pg_dump) on PATH: https://www.postgresql.org/download/windows/
param([string]$OutDir = "backups")
if (-not $env:DATABASE_URL) { throw "Set DATABASE_URL first (Supabase direct connection string, port 5432)." }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$file = Join-Path $OutDir ("examai-{0}.dump" -f (Get-Date -Format "yyyyMMdd-HHmmss"))
pg_dump --dbname="$env:DATABASE_URL" --format=custom --no-owner --no-privileges --file="$file"
if ($LASTEXITCODE -ne 0) { throw "pg_dump failed" }
(Get-FileHash $file -Algorithm SHA256).Hash | Out-File "$file.sha256"
"Backup written: $file"

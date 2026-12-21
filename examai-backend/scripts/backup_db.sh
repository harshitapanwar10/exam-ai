#!/usr/bin/env bash
# Usage: DATABASE_URL=postgresql://user:pass@host:5432/db ./scripts/backup_db.sh [output_dir]
# Writes a compressed, restorable pg_dump (custom format) plus a SHA-256 checksum. Never prints the password.
set -euo pipefail
: "${DATABASE_URL:?Set DATABASE_URL (use the Supabase *direct* connection string, port 5432)}"
dir="${1:-backups}"; mkdir -p "$dir"
file="$dir/examai-$(date +%Y%m%d-%H%M%S).dump"
pg_dump --dbname="$DATABASE_URL" --format=custom --no-owner --no-privileges --file="$file"
( cd "$dir" && sha256sum "$(basename "$file")" > "$(basename "$file").sha256" )
echo "Backup written: $file ($(du -h "$file" | cut -f1))"

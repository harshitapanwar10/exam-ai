#!/usr/bin/env bash
# Usage: DATABASE_URL=postgresql://... ./scripts/restore_db.sh backups/examai-YYYYMMDD-HHMMSS.dump
# Restores into the database named by DATABASE_URL. It REPLACES existing objects, so it asks first.
set -euo pipefail
: "${DATABASE_URL:?Set DATABASE_URL}"
file="${1:?Give the .dump file to restore}"
[ -f "$file.sha256" ] && ( cd "$(dirname "$file")" && sha256sum -c "$(basename "$file").sha256" )
read -r -p "This will overwrite data in the target database. Type RESTORE to continue: " ok
[ "$ok" = "RESTORE" ] || { echo "Cancelled."; exit 1; }
pg_restore --dbname="$DATABASE_URL" --clean --if-exists --no-owner --no-privileges --single-transaction "$file"
echo "Restore finished. Now run: python manage.py migrate && python manage.py enable_rls"

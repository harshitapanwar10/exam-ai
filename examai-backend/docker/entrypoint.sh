#!/bin/sh
# web    : apply migrations, lock tables away from Supabase's public API, seed exam list, create first admin (if configured), start gunicorn
# worker : Celery worker with the beat scheduler embedded (one instance only) - OCR/AI jobs and auto-submit of expired tests
set -e
export DJANGO_SETTINGS_MODULE="${DJANGO_SETTINGS_MODULE:-config.settings.prod}"   # manage.py defaults to dev; this service is always production

# Preflight: if required settings are missing, print ONE plain list (no long error trace) and stop.
case "$1" in
  web|worker)
    python - <<'PYEOF' || exit 1
import sys
try:
    import django
    django.setup()
except Exception as exc:
    from django.core.exceptions import ImproperlyConfigured
    if isinstance(exc, ImproperlyConfigured):
        print("=" * 70, file=sys.stderr)
        print(str(exc), file=sys.stderr)
        print("Add the missing values in Render > this service > Environment, Save, then redeploy.", file=sys.stderr)
        print("(Values are never printed here. Copy them from your old working service.)", file=sys.stderr)
        print("=" * 70, file=sys.stderr)
        sys.exit(1)
    raise
PYEOF
    ;;
esac

case "$1" in
  web)
    python manage.py migrate --noinput
    python manage.py enable_rls
    python manage.py seed_reference_data
    python manage.py seed_reference_books || echo "seed_reference_books skipped"
    python manage.py bootstrap_admin
    exec gunicorn config.wsgi:application --workers "${WEB_CONCURRENCY:-2}" --timeout 90 --bind "0.0.0.0:${PORT:-8000}" --forwarded-allow-ips="*" --access-logfile -
    ;;
  worker)
    exec celery -A config worker -B -s /tmp/celerybeat-schedule -l info --concurrency "${CELERY_CONCURRENCY:-2}"
    ;;
  *)
    exec "$@"
    ;;
esac

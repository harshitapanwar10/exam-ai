from functools import lru_cache
import logging

from django.conf import settings
from django.core.cache import cache
from django.db import connection
from drf_spectacular.utils import OpenApiTypes, extend_schema

from .dbdiag import HINTS, classify_db_error
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _ocr_status():
    """Is Tesseract present, with the languages EXAMAI needs? (cached: asked once per server start)"""
    import shutil
    if not shutil.which("tesseract"):
        return "not_installed"
    try:
        import pytesseract
        have = set(pytesseract.get_languages(config=""))
    except Exception:
        return "error"
    missing = [l for l in settings.OCR_LANGUAGES.split("+") if l not in have]
    return "ready" if not missing else "missing_language_" + "_".join(missing)


class HealthView(APIView):
    """Liveness/readiness probe for monitors and load balancers (no auth, no secrets)."""
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = []

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request):
        checks, extra = {}, {}
        try:
            with connection.cursor() as c:
                c.execute("SELECT 1")
            checks["database"] = "ok"
            try:                                      # tables exist? (a connected but never-migrated database cannot serve the app)
                from django.db.migrations.executor import MigrationExecutor
                ex = MigrationExecutor(connection)
                checks["migrations"] = "ok" if not ex.migration_plan(ex.loader.graph.leaf_nodes()) else "pending"
                if checks["migrations"] == "pending":
                    extra["hint"] = "Database is connected but migrations are not applied. Run: python manage.py migrate (the Docker start script does this automatically)."
            except Exception:
                log.exception("health: migration check failed")
                checks["migrations"] = "error"
        except Exception as e:
            code = classify_db_error(e)
            log.exception("health: database check failed (%s)", code)
            checks["database"] = "error"
            extra.update(database_problem=code, hint=HINTS[code])
        try:
            cache.set("health", "1", 5)
            checks["cache"] = "ok" if cache.get("health") == "1" else "error"
        except Exception:
            checks["cache"] = "error"
        ok = all(v == "ok" for v in checks.values())
        services = {
            "ocr": _ocr_status(),   # optional features: shown for the site owner, never makes the site "degraded"; no secrets
            "sms_otp": "demo_mode_no_sms" if settings.OTP_PROVIDER == "demo" else "configured" if (settings.OTP_PROVIDER == "msg91" and settings.MSG91_AUTH_KEY and settings.MSG91_TEMPLATE_ID) else "not_configured",
            "ai_answers": "configured" if settings.AI_API_KEY else "not_configured_add_AI_API_KEY",
            "file_storage": "configured" if (settings.STORAGE_BACKEND != "supabase" or (settings.SUPABASE_URL and settings.SUPABASE_SERVICE_ROLE_KEY)) else "not_configured",
        }
        return Response({"status": "ok" if ok else "degraded", "checks": checks, "optional_services": services, **extra, "debug": settings.DEBUG and False},
                        status=200 if ok else 503)


class RootView(APIView):
    """Friendly answer for GET / (browsers, uptime monitors) instead of a 404."""
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = []

    @extend_schema(exclude=True)
    def get(self, request):
        return Response({"service": "EXAMAI API", "status": "running", "health": "/api/v1/health/", "docs": "/api/docs/"})

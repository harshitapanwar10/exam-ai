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


# ---------------------------------------------------------------- website settings + system health (admin panel)
from rest_framework import serializers as _s  # noqa: E402

from .models import SiteSettings  # noqa: E402
from .permissions import IsFullAdmin  # noqa: E402


class SiteInfoView(APIView):
    """Public, non-secret facts the website needs before login (banner text, whether sign-up is open)."""
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = []

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request):
        s = SiteSettings.get()
        return Response({"registration_open": s.registration_open, "announcement": s.announcement, "free_for_students": True})


class SiteSettingsSerializer(_s.Serializer):
    registration_open = _s.BooleanField(required=False)
    announcement = _s.CharField(required=False, allow_blank=True, max_length=300)


class AdminSiteSettingsView(APIView):
    permission_classes = [IsFullAdmin]
    throttle_classes = []

    @extend_schema(responses=OpenApiTypes.OBJECT, tags=["admin"])
    def get(self, request):
        s = SiteSettings.get()
        return Response({"registration_open": s.registration_open, "announcement": s.announcement, "updated_at": s.updated_at})

    @extend_schema(request=SiteSettingsSerializer, responses=OpenApiTypes.OBJECT, tags=["admin"])
    def patch(self, request):
        from .services import log_admin_action
        ser = SiteSettingsSerializer(data=request.data, partial=True)
        ser.is_valid(raise_exception=True)
        s = SiteSettings.get()
        for k, v in ser.validated_data.items():
            setattr(s, k, v.strip() if isinstance(v, str) else v)
        s.updated_by = request.user
        s.save()
        log_admin_action(request.user, "site_settings_changed", "site_settings", "1", dict(ser.validated_data), request)
        return Response({"registration_open": s.registration_open, "announcement": s.announcement, "updated_at": s.updated_at})


class AdminSystemView(APIView):
    """One screen for 'is the site healthy?': database, migrations, storage, cache, versions, free-only mode, user counts. No secrets."""
    permission_classes = [IsFullAdmin]
    throttle_classes = []

    @extend_schema(responses=OpenApiTypes.OBJECT, tags=["admin"])
    def get(self, request):
        import os
        import sys
        import time

        import django
        from django.contrib.auth import get_user_model
        from django.db.migrations.executor import MigrationExecutor

        from apps.ai_services import providers
        from apps.question_papers.models import UploadedPaper
        from apps.test_attempts.models import TestAttempt
        from apps.test_series.models import TestSeries
        t0 = time.monotonic()
        db = {"ok": True, "error": ""}
        try:
            with connection.cursor() as c:
                c.execute("SELECT 1")
        except Exception as e:                       # the point of this page is to explain, not to crash
            db = {"ok": False, "error": classify_db_error(e)}
        db["latency_ms"] = int((time.monotonic() - t0) * 1000)
        pending = None
        try:
            ex = MigrationExecutor(connection)
            pending = len(ex.migration_plan(ex.loader.graph.leaf_nodes()))
        except Exception:
            pass
        U = get_user_model()
        from django.db.models import Count
        roles = {r["role"]: r["n"] for r in U.objects.values("role").annotate(n=Count("id"))}
        return Response({
            "database": db, "pending_migrations": pending,
            "version": {"commit": os.environ.get("RENDER_GIT_COMMIT", "")[:7],
                        "python": sys.version.split()[0], "django": django.get_version()},
            "debug": bool(settings.DEBUG), "free_only_mode": providers.free_only(), "free_only_locked_by_server": bool(settings.FREE_ONLY_MODE),
            "otp_provider": settings.OTP_PROVIDER, "storage_backend": settings.STORAGE_BACKEND,
            "background_jobs": "separate worker" if getattr(settings, "CELERY_TASK_ALWAYS_EAGER", True) is False else "inside the web service",
            "frontend_url": settings.FRONTEND_URL, "cors_origins": list(getattr(settings, "CORS_ALLOWED_ORIGINS", [])),
            "optional_services": {"ocr": _ocr_status(), "ai_key": bool(settings.AI_API_KEY or settings.GEMINI_API_KEY),
                                  "tavily": bool(settings.TAVILY_API_KEY)},
            "counts": {"users_by_role": roles, "papers": UploadedPaper.objects.count(), "tests": TestSeries.objects.count(), "attempts": TestAttempt.objects.count()},
        })

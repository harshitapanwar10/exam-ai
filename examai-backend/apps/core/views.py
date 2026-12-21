import logging

from django.conf import settings
from django.core.cache import cache
from django.db import connection
from drf_spectacular.utils import OpenApiTypes, extend_schema
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

log = logging.getLogger(__name__)


class HealthView(APIView):
    """Liveness/readiness probe for monitors and load balancers (no auth, no secrets)."""
    permission_classes = [AllowAny]
    authentication_classes = []
    throttle_classes = []

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request):
        checks = {}
        try:
            with connection.cursor() as c:
                c.execute("SELECT 1")
            checks["database"] = "ok"
        except Exception:
            log.exception("health: database check failed")
            checks["database"] = "error"
        try:
            cache.set("health", "1", 5)
            checks["cache"] = "ok" if cache.get("health") == "1" else "error"
        except Exception:
            checks["cache"] = "error"
        ok = all(v == "ok" for v in checks.values())
        return Response({"status": "ok" if ok else "degraded", "checks": checks, "debug": settings.DEBUG and False},
                        status=200 if ok else 503)

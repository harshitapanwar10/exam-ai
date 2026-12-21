"""Consistent API error format:  {"error": {"code": "...", "message": "...", "details": {...}}}"""
from django.core.exceptions import PermissionDenied
from django.http import Http404
from rest_framework import status
from rest_framework.exceptions import APIException, ValidationError
from rest_framework.views import exception_handler


class DomainError(APIException):
    """Base class for business-rule violations raised from services."""
    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = "Request could not be processed."
    default_code = "domain_error"

    def __init__(self, detail=None, code=None, extra=None):
        super().__init__(detail, code)
        self.extra = extra


class Conflict(DomainError):
    status_code = status.HTTP_409_CONFLICT
    default_code = "conflict"


class Forbidden(DomainError):
    status_code = status.HTTP_403_FORBIDDEN
    default_code = "forbidden"


class QuotaExceeded(DomainError):
    status_code = status.HTTP_429_TOO_MANY_REQUESTS
    default_code = "quota_exceeded"


class ServiceUnavailable(DomainError):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_code = "service_unavailable"


def api_exception_handler(exc, context):
    if isinstance(exc, Http404):
        from rest_framework.exceptions import NotFound
        exc = NotFound()
    elif isinstance(exc, PermissionDenied):
        from rest_framework.exceptions import PermissionDenied as DRFDenied
        exc = DRFDenied()
    response = exception_handler(exc, context)
    if response is None:
        return None  # real server errors -> Django's 500 handling + logging
    from rest_framework.exceptions import AuthenticationFailed, NotAuthenticated
    if isinstance(exc, (AuthenticationFailed, NotAuthenticated)):
        response.status_code = status.HTTP_401_UNAUTHORIZED   # DRF downgrades to 403 when no WWW-Authenticate header
    code = getattr(exc, "default_code", "error")
    if hasattr(exc, "get_codes") and isinstance(exc.get_codes(), str):
        code = exc.get_codes()
    details = None
    if isinstance(exc, ValidationError):
        code, message, details = "validation_error", "Invalid input.", response.data
    else:
        data = response.data
        message = data.get("detail") if isinstance(data, dict) else data
        message = str(message) if message is not None else "Error"
    if getattr(exc, "extra", None):
        details = exc.extra
    response.data = {"error": {"code": str(code), "message": message, "details": details}}
    return response

from rest_framework.throttling import SimpleRateThrottle


class _ScopedThrottle(SimpleRateThrottle):
    """Throttle keyed by user id (or IP for anonymous callers)."""

    def get_cache_key(self, request, view):
        ident = request.user.pk if request.user and request.user.is_authenticated else self.get_ident(request)
        return self.cache_format % {"scope": self.scope, "ident": ident}


class AuthRateThrottle(_ScopedThrottle):
    scope = "auth"


class PasswordResetThrottle(_ScopedThrottle):
    scope = "password_reset"


class UploadRateThrottle(_ScopedThrottle):
    scope = "upload"


class AIRateThrottle(_ScopedThrottle):
    scope = "ai"

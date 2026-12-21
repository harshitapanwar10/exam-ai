from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.serializers import TokenRefreshSerializer
from rest_framework_simplejwt.tokens import RefreshToken


def ensure_login_allowed(user):
    """Raise unless the account may use the API (suspended/deactivated accounts are cut off immediately)."""
    if not user.is_active or user.status != "active":
        raise AuthenticationFailed(f"This account is {user.status}.", code=f"account_{user.status}")


class ActiveUserJWTAuthentication(JWTAuthentication):
    """Re-checks account status on EVERY request, so suspending a user revokes live access tokens."""

    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        ensure_login_allowed(user)
        sid = validated_token.get("sid")
        if sid:
            from .models import UserSession
            if not UserSession.objects.filter(pk=sid, user=user, revoked_at__isnull=True).exists():
                raise AuthenticationFailed("This session has ended. Please sign in again.", code="session_revoked")
        return user


class ActiveTokenRefreshSerializer(TokenRefreshSerializer):
    def validate(self, attrs):
        refresh = RefreshToken(attrs["refresh"])
        from django.contrib.auth import get_user_model
        user = get_user_model().objects.filter(pk=refresh["user_id"]).first()
        if user is None:
            raise AuthenticationFailed("User not found.")
        ensure_login_allowed(user)
        sid = refresh.get("sid")
        if sid:
            from .models import UserSession
            if not UserSession.objects.filter(pk=sid, user=user, revoked_at__isnull=True).exists():
                raise AuthenticationFailed("This session has ended. Please sign in again.", code="session_revoked")
        data = super().validate(attrs)
        if sid and data.get("refresh"):          # rotation issued a new token: keep the session pointing at it
            from django.utils import timezone

            from .models import UserSession
            UserSession.objects.filter(pk=sid).update(current_jti=RefreshToken(data["refresh"])["jti"],
                                                      last_used_at=timezone.now())
        return data


try:  # documents the Bearer scheme in Swagger/OpenAPI
    from drf_spectacular.extensions import OpenApiAuthenticationExtension

    class ActiveUserJWTScheme(OpenApiAuthenticationExtension):
        target_class = "apps.accounts.authentication.ActiveUserJWTAuthentication"
        name = "jwtAuth"

        def get_security_definition(self, auto_schema):
            return {"type": "http", "scheme": "bearer", "bearerFormat": "JWT"}
except ImportError:  # pragma: no cover
    pass

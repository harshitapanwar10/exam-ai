from rest_framework.permissions import BasePermission


class IsVerifiedEmail(BasePermission):
    """Use on endpoints that should require a verified email address."""
    message = "Please verify your email address first."

    def has_permission(self, request, view):
        return bool(request.user.is_authenticated and request.user.email_verified)

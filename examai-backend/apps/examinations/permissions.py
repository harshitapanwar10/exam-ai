from rest_framework.permissions import SAFE_METHODS, BasePermission

from apps.core.permissions import MANAGE_TAXONOMY, has_perm


class ReadAuthenticatedWriteTaxonomyManager(BasePermission):
    """Any signed-in user may read; only staff with 'manage_taxonomy' may change."""
    message = "Only staff with taxonomy permission can modify this."

    def has_permission(self, request, view):
        if not request.user.is_authenticated:
            return False
        return request.method in SAFE_METHODS or has_perm(request.user, MANAGE_TAXONOMY)

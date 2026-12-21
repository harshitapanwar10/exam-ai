from rest_framework.permissions import BasePermission

from . import services


class IsPaperOwnerOrReviewer(BasePermission):
    """Owner of the paper, or staff holding the 'review_papers' permission."""

    def has_permission(self, request, view):
        return request.user.is_authenticated

    def has_object_permission(self, request, view, obj):
        return services.can_access_paper(request.user, obj)

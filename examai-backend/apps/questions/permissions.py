from rest_framework.permissions import BasePermission

from .services import can_edit_question


class CanManageQuestion(BasePermission):
    def has_permission(self, request, view):
        return request.user.is_authenticated

    def has_object_permission(self, request, view, obj):
        return can_edit_question(request.user, obj)

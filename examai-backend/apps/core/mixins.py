from django.db.models import ProtectedError

from .exceptions import Conflict
from .permissions import is_staff_role
from .services import log_admin_action


class AuditedModelViewSetMixin:
    """Logs staff create/update/delete to the admin activity log and turns FK-protection
    errors into a clean 409 instead of a 500."""
    audit_target_type = None

    def _target_type(self):
        return self.audit_target_type or self.queryset.model.__name__.lower()

    def perform_create(self, serializer):
        obj = serializer.save()
        if is_staff_role(self.request.user):
            log_admin_action(self.request.user, f"create_{self._target_type()}", self._target_type(), obj.pk,
                             request=self.request)

    def perform_update(self, serializer):
        obj = serializer.save()
        if is_staff_role(self.request.user):
            log_admin_action(self.request.user, f"update_{self._target_type()}", self._target_type(), obj.pk,
                             {"fields": sorted(serializer.validated_data.keys())}, request=self.request)

    def perform_destroy(self, instance):
        pk = instance.pk
        try:
            instance.delete()
        except ProtectedError:
            raise Conflict("This item is still referenced by other records and cannot be deleted.", "protected")
        if is_staff_role(self.request.user):
            log_admin_action(self.request.user, f"delete_{self._target_type()}", self._target_type(), pk,
                             request=self.request)

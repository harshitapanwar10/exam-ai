from rest_framework import viewsets

from apps.core.mixins import AuditedModelViewSetMixin

from .models import Examination
from .permissions import ReadAuthenticatedWriteTaxonomyManager
from .serializers import ExaminationSerializer


class ExaminationViewSet(AuditedModelViewSetMixin, viewsets.ModelViewSet):
    queryset = Examination.objects.all()
    serializer_class = ExaminationSerializer
    permission_classes = [ReadAuthenticatedWriteTaxonomyManager]
    filterset_fields = ["status"]
    search_fields = ["name", "authority", "description"]
    ordering_fields = ["name", "created_at"]
    lookup_field = "pk"

    def get_queryset(self):
        qs = super().get_queryset()
        # students only see active examinations; staff see everything
        from apps.core.permissions import is_staff_role
        return qs if is_staff_role(self.request.user) else qs.filter(status=Examination.Status.ACTIVE)

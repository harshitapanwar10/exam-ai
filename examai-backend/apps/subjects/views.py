from rest_framework import viewsets

from apps.core.mixins import AuditedModelViewSetMixin
from apps.examinations.permissions import ReadAuthenticatedWriteTaxonomyManager

from .models import Subject, Topic
from .serializers import SubjectSerializer, TopicSerializer


class SubjectViewSet(AuditedModelViewSetMixin, viewsets.ModelViewSet):
    queryset = Subject.objects.select_related("examination")
    serializer_class = SubjectSerializer
    permission_classes = [ReadAuthenticatedWriteTaxonomyManager]
    filterset_fields = ["examination"]
    search_fields = ["name", "name_hi"]
    ordering_fields = ["name", "created_at"]


class TopicViewSet(AuditedModelViewSetMixin, viewsets.ModelViewSet):
    queryset = Topic.objects.select_related("subject")
    serializer_class = TopicSerializer
    permission_classes = [ReadAuthenticatedWriteTaxonomyManager]
    filterset_fields = ["subject", "subject__examination"]
    search_fields = ["name", "name_hi"]
    ordering_fields = ["name", "created_at"]

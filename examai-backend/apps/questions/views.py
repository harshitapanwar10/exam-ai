from django.db import transaction
from django_filters import rest_framework as filters
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.filters import OrderingFilter, SearchFilter
from rest_framework.response import Response

from apps.core.exceptions import DomainError
from apps.core.services import log_admin_action

from . import services
from .models import AnswerHistory, Question, SavedQuestion, WrongAnswerEntry
from .permissions import CanManageQuestion
from .serializers import (AnswerHistorySerializer, CorrectAnswerInputSerializer, DisputeInputSerializer,
                          OptionsReplaceSerializer, QuestionSerializer, SavedQuestionSerializer, VerifyInputSerializer,
                          WrongAnswerSerializer)


class QuestionFilter(filters.FilterSet):
    verification = filters.CharFilter(field_name="answer__verification_status")

    class Meta:
        model = Question
        fields = ["paper", "subject", "topic", "examination", "difficulty", "question_type", "is_duplicate",
                  "is_incomplete", "verification_status", "origin"]


class QuestionViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.UpdateModelMixin,
                      mixins.DestroyModelMixin, viewsets.GenericViewSet):
    """Questions the caller manages (own uploads, or all for authorised staff)."""
    serializer_class = QuestionSerializer
    permission_classes = [CanManageQuestion]
    filterset_class = QuestionFilter
    filter_backends = [filters.DjangoFilterBackend, SearchFilter, OrderingFilter]
    search_fields = ["text_en", "text_hi"]
    ordering_fields = ["created_at", "question_number"]
    http_method_names = ["get", "patch", "put", "post", "delete", "head", "options"]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):          # schema generation has no real user
            return Question.objects.none()
        return services.questions_visible_to(self.request.user)

    def perform_update(self, serializer):
        with transaction.atomic():
            q = serializer.save()
            services.refresh_completeness(q)

    def perform_destroy(self, instance):
        log_admin_action(self.request.user, "delete_question", "question", instance.pk, request=self.request)
        instance.delete()

    @extend_schema(request=OptionsReplaceSerializer, responses=QuestionSerializer)
    @action(detail=True, methods=["put"])
    def options(self, request, pk=None):
        q = self.get_object()
        s = OptionsReplaceSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        services.replace_options(q, s.validated_data["options"], request.user)
        q = self.get_queryset().get(pk=q.pk)
        return Response(QuestionSerializer(q, context={"request": request}).data)

    @extend_schema(request=CorrectAnswerInputSerializer, responses=QuestionSerializer)
    @action(detail=True, methods=["put"], url_path="answer")
    def set_answer(self, request, pk=None):
        q = self.get_object()
        s = CorrectAnswerInputSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        if not q.options.filter(label=d["correct_option"]).exists():
            raise DomainError("That option does not exist on this question.", "invalid_option")
        services.correct_answer(q, user=request.user, option=d["correct_option"], reason=d["reason"],
                                explanation=d.get("explanation"))
        q = self.get_queryset().get(pk=q.pk)
        return Response(QuestionSerializer(q, context={"request": request}).data)

    @extend_schema(request=VerifyInputSerializer, responses=QuestionSerializer)
    @action(detail=True, methods=["post"])
    def verify(self, request, pk=None):
        q = self.get_object()
        s = VerifyInputSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        d = s.validated_data
        services.verify_answer(q, user=request.user, status=d["status"], references=d["references"],
                               reason=d["reason"])
        log_admin_action(request.user, "verify_answer", "question", q.pk, {"status": d["status"]}, request=request)
        q = self.get_queryset().get(pk=q.pk)
        return Response(QuestionSerializer(q, context={"request": request}).data)

    @extend_schema(request=DisputeInputSerializer, responses=QuestionSerializer)
    @action(detail=True, methods=["post"])
    def dispute(self, request, pk=None):
        q = self.get_object()
        s = DisputeInputSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        services.dispute_answer(q, user=request.user, reason=s.validated_data["reason"])
        log_admin_action(request.user, "dispute_answer", "question", q.pk, request=request)
        q = self.get_queryset().get(pk=q.pk)
        return Response(QuestionSerializer(q, context={"request": request}).data)

    @extend_schema(responses=AnswerHistorySerializer(many=True))
    @action(detail=True, methods=["get"])
    def history(self, request, pk=None):
        q = self.get_object()
        return Response(AnswerHistorySerializer(q.answer_history.select_related("changed_by"), many=True).data)

    @extend_schema(request=None, responses=QuestionSerializer)
    @action(detail=True, methods=["post"], url_path="mark-duplicate")
    def mark_duplicate(self, request, pk=None):
        q = self.get_object()
        q.is_duplicate = not q.is_duplicate
        q.save(update_fields=["is_duplicate", "updated_at"])
        return Response(QuestionSerializer(q, context={"request": request}).data)


class SavedQuestionViewSet(mixins.ListModelMixin, mixins.CreateModelMixin, mixins.DestroyModelMixin,
                           viewsets.GenericViewSet):
    serializer_class = SavedQuestionSerializer

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):          # schema generation has no real user
            return SavedQuestion.objects.none()
        return (SavedQuestion.objects.filter(user=self.request.user).select_related("question__subject", "question__topic")
                .prefetch_related("question__options"))

    def create(self, request, *args, **kwargs):
        s = self.get_serializer(data=request.data)
        s.is_valid(raise_exception=True)
        obj, created = SavedQuestion.objects.get_or_create(
            user=request.user, question=s.validated_data["question"],
            defaults={"note": s.validated_data.get("note", "")})
        return Response(self.get_serializer(obj).data, status=status.HTTP_201_CREATED if created else 200)


class WrongAnswerViewSet(mixins.ListModelMixin, mixins.UpdateModelMixin, viewsets.GenericViewSet):
    serializer_class = WrongAnswerSerializer
    http_method_names = ["get", "patch", "head", "options"]
    filterset_fields = ["resolved"]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):          # schema generation has no real user
            return WrongAnswerEntry.objects.none()
        return (WrongAnswerEntry.objects.filter(user=self.request.user).select_related("question__subject", "question__topic")
                .prefetch_related("question__options"))

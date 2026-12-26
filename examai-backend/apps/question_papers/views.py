from drf_spectacular.utils import OpenApiTypes, extend_schema
from rest_framework import mixins, parsers, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.exceptions import DomainError
from apps.core.services import log_admin_action
from apps.core.throttles import UploadRateThrottle
from apps.questions.serializers import QuestionSerializer
from apps.questions.services import import_answer_key, parse_answer_key_text, save_manual_answers

from . import services
from .models import UploadedPaper
from .permissions import IsPaperOwnerOrReviewer
from .serializers import (AnswerKeySerializer, ConfirmSerializer, ManualAnswersSerializer, PaperSerializer, PaperStatusSerializer,
                          PaperUpdateSerializer, PaperUploadSerializer, ReprocessSerializer)


class PaperViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.UpdateModelMixin, mixins.DestroyModelMixin,
                   viewsets.GenericViewSet):
    serializer_class = PaperSerializer
    permission_classes = [IsPaperOwnerOrReviewer]
    parser_classes = [parsers.MultiPartParser, parsers.FormParser, parsers.JSONParser]
    filterset_fields = ["status", "publication_status", "examination", "subject", "exam_year", "is_previous_year"]
    search_fields = ["title", "original_filename"]
    ordering_fields = ["created_at", "title", "exam_year"]
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def permission_denied(self, request, message=None, code=None):
        if not request.user.is_authenticated:
            from rest_framework.exceptions import NotAuthenticated
            raise NotAuthenticated("Please register or log in to upload your question paper and start your test.")
        super().permission_denied(request, message=message, code=code)

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):          # schema generation has no real user
            return UploadedPaper.objects.none()
        return services.papers_visible_to(self.request.user)

    def get_throttles(self):
        return [UploadRateThrottle()] if self.action == "create" else super().get_throttles()

    @extend_schema(request={"multipart/form-data": PaperUploadSerializer}, responses={201: PaperSerializer})
    def create(self, request):
        s = PaperUploadSerializer(data={**request.data.dict(), "files": request.FILES.getlist("files")}
                                  if hasattr(request.data, "dict") else request.data)
        s.is_valid(raise_exception=True)
        paper = services.create_paper(user=request.user, **s.validated_data)
        paper.refresh_from_db()
        return Response(PaperSerializer(paper).data, status=status.HTTP_201_CREATED)

    @extend_schema(request=PaperUpdateSerializer, responses=PaperSerializer)
    def partial_update(self, request, *a, **kw):
        paper = self.get_object()
        s = PaperUpdateSerializer(paper, data=request.data, partial=True)
        s.is_valid(raise_exception=True)
        s.save()
        return Response(PaperSerializer(paper).data)

    def perform_destroy(self, instance):
        services.delete_paper(instance, self.request.user)

    @extend_schema(responses=PaperStatusSerializer)
    @action(detail=True, methods=["get"])
    def status(self, request, pk=None):
        return Response(PaperStatusSerializer(self.get_object()).data)

    @action(detail=True, methods=["get"], url_path="download-url")
    def download_url(self, request, pk=None):
        return Response({"files": services.download_urls(self.get_object(), request.user)})

    @extend_schema(request=ReprocessSerializer, responses={202: PaperStatusSerializer})
    @action(detail=True, methods=["post"])
    def reprocess(self, request, pk=None):
        s = ReprocessSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        paper = self.get_object()
        services.reprocess(paper, request.user, force=s.validated_data["force"])
        paper.refresh_from_db()
        return Response(PaperStatusSerializer(paper).data, status=status.HTTP_202_ACCEPTED)

    @extend_schema(request=ConfirmSerializer, responses=PaperSerializer)
    @action(detail=True, methods=["post"])
    def confirm(self, request, pk=None):
        s = ConfirmSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        paper = services.confirm_review(self.get_object(), request.user, **s.validated_data)
        return Response(PaperSerializer(paper).data)

    @extend_schema(responses=QuestionSerializer(many=True))
    @action(detail=True, methods=["get"])
    def questions(self, request, pk=None):
        paper = self.get_object()
        qs = paper.questions.select_related("answer").prefetch_related("options", "references").order_by("question_number")
        page = self.paginate_queryset(qs)
        return self.get_paginated_response(QuestionSerializer(page, many=True, context={"request": request}).data)

    @extend_schema(request=ManualAnswersSerializer, responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"], url_path="manual-answers")
    def manual_answers(self, request, pk=None):
        """Save the OMR answer sheet (only the bubbles that changed are sent)."""
        s = ManualAnswersSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        return Response(save_manual_answers(self.get_object(), s.validated_data["answers"], user=request.user))

    @extend_schema(request=AnswerKeySerializer)
    @action(detail=True, methods=["post"], url_path="answer-key")
    def answer_key(self, request, pk=None):
        """Apply an answer key. Only authorised staff + an official source URL yield 'Officially Verified'."""
        s = AnswerKeySerializer(data=request.data)
        s.is_valid(raise_exception=True)
        mapping = {int(k): v.upper() for k, v in (s.validated_data.get("answers") or {}).items()} \
            or parse_answer_key_text(s.validated_data.get("text", ""))
        if not mapping:
            raise DomainError("No answers could be read from the key.", "empty_key")
        result = import_answer_key(self.get_object(), mapping, user=request.user, reference=s.validated_data.get("reference"))
        if result["official"]:
            log_admin_action(request.user, "import_answer_key", "paper", self.kwargs["pk"],
                             {"applied": len(result["applied"])}, request=request)
        return Response(result)

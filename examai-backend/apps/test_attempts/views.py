from drf_spectacular.utils import OpenApiTypes, extend_schema
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from . import services
from .models import TestAttempt
from .serializers import AttemptSerializer, SaveSerializer, StartSerializer, SubmitSerializer


def question_payload(tq, response):
    """What the student may see during the test: text, options, marks. NEVER the answer, explanation or references."""
    q = tq.question
    return {
        "test_question": tq.pk, "position": tq.position, "marks": tq.marks, "negative_marks": tq.negative_marks,
        "question_type": q.question_type, "text_en": q.text_en, "text_hi": q.text_hi, "has_figure": q.has_figure,
        "options": [{"label": o.label, "text_en": o.text_en, "text_hi": o.text_hi} for o in q.options.all()],
        "response": {"selected_option": response.selected_option or None, "marked_for_review": response.marked_for_review,
                     "time_spent_seconds": response.time_spent_seconds} if response else
                    {"selected_option": None, "marked_for_review": False, "time_spent_seconds": 0},
    }


class AttemptViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = AttemptSerializer
    filterset_fields = ["test", "status"]
    ordering = ["-started_at"]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):          # schema generation has no real user
            return TestAttempt.objects.none()
        return TestAttempt.objects.filter(user=self.request.user).select_related("test", "result")

    def retrieve_attempt(self, request, pk):
        return services.live_attempt(request.user, pk)

    @extend_schema(request=StartSerializer, responses=AttemptSerializer)
    @action(detail=False, methods=["post"])
    def start(self, request):
        s = StartSerializer(data=request.data); s.is_valid(raise_exception=True)
        attempt, resumed = services.start_attempt(request.user, s.validated_data["test"])
        data = AttemptSerializer(attempt).data
        return Response({**data, "resumed": resumed, "palette": services.palette(attempt)}, status=200 if resumed else 201)

    @extend_schema(responses=AttemptSerializer)
    def retrieve(self, request, pk=None):
        attempt = self.retrieve_attempt(request, pk)
        return Response({**AttemptSerializer(attempt).data, "palette": services.palette(attempt)})

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["get"])
    def questions(self, request, pk=None):
        attempt = self.retrieve_attempt(request, pk)
        if attempt.is_finished:
            from apps.core.exceptions import Conflict
            raise Conflict("This attempt is finished; see the results/solutions endpoints.", "already_submitted")
        resp = {r.test_question_id: r for r in attempt.responses.all()}
        tqs = attempt.test.test_questions.select_related("question").prefetch_related("question__options").order_by("position")
        return Response({"attempt": AttemptSerializer(attempt).data,
                         "questions": [question_payload(tq, resp.get(tq.pk)) for tq in tqs],
                         "palette": services.palette(attempt)})

    @extend_schema(request=SaveSerializer, responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"])
    def save(self, request, pk=None):
        s = SaveSerializer(data=request.data); s.is_valid(raise_exception=True)
        attempt = services.save_responses(pk, request.user, [dict(i) for i in s.validated_data["responses"]])
        return Response({"saved": len(s.validated_data["responses"]), "remaining_seconds": services.remaining_seconds(attempt),
                         "palette": services.palette(attempt)})

    @extend_schema(request=SubmitSerializer, responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"])
    def submit(self, request, pk=None):
        s = SubmitSerializer(data=request.data); s.is_valid(raise_exception=True)
        items = [dict(i) for i in s.validated_data.get("responses", [])]
        attempt = services.submit(pk, request.user, items=items)
        from apps.results.serializers import ResultSerializer
        attempt.refresh_from_db()
        return Response({"attempt": AttemptSerializer(attempt).data, "result": ResultSerializer(attempt.result).data})

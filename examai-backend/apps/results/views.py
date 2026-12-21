from collections import defaultdict

from drf_spectacular.utils import OpenApiTypes, extend_schema
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.core.exceptions import Conflict, DomainError
from apps.questions.serializers import ReferenceSerializer
from apps.test_series.services import answers_released

from . import services
from .models import TestResult
from .serializers import QuestionBreakdownSerializer, ResultSerializer


class ResultViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    """Results are addressed by ATTEMPT id: /results/{attempt_id}/"""
    serializer_class = ResultSerializer
    lookup_field = "attempt_id"
    filterset_fields = ["test"]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):          # schema generation has no real user
            return TestResult.objects.none()
        return TestResult.objects.filter(user=self.request.user).select_related("test", "attempt")

    def _released(self, result):
        return answers_released(result.test, self.request.user)

    @extend_schema(responses=OpenApiTypes.OBJECT)
    def retrieve(self, request, attempt_id=None):
        result = self.get_object()
        released = self._released(result)
        data = dict(ResultSerializer(result).data)
        data["standing"] = services.standing(result)
        data["answers_released"] = released
        sections = defaultdict(lambda: {"correct": 0, "incorrect": 0, "unanswered": 0, "void": 0, "score": 0})
        qrs = list(result.question_results.select_related("subject"))
        for q in qrs:
            s = sections[q.subject.name if q.subject else "Unclassified"]
            s[q.outcome] += 1
            s["score"] += float(q.marks_awarded)
        data["subject_breakdown"] = [{"subject": k, **v} for k, v in sections.items()]
        data["questions"] = QuestionBreakdownSerializer(qrs, many=True).data if released else None
        return Response(data)

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["get"])
    def solutions(self, request, attempt_id=None):
        result = self.get_object()
        if not self._released(result):
            raise Conflict("Answers for this test have not been released yet.", "answers_not_released",
                           extra={"policy": result.test.answer_release_policy, "available_until": result.test.available_until})
        qrs = result.question_results.select_related("question__answer").prefetch_related("question__options", "question__references")
        out = []
        for qr in qrs:
            q, a = qr.question, getattr(qr.question, "answer", None)
            out.append({
                **QuestionBreakdownSerializer(qr).data, "question": str(q.pk),
                "text_en": q.text_en, "text_hi": q.text_hi,
                "options": [{"label": o.label, "text_en": o.text_en, "hi": o.text_hi, "text_hi": o.text_hi} for o in q.options.all()],
                "explanation": a.explanation if a else "", "short_explanation": a.short_explanation if a else "",
                "answer_status": a.verification_status if a else None,
                "references": ReferenceSerializer(q.references.all(), many=True).data,
            })
        return Response({"result": ResultSerializer(result).data, "solutions": out})

    @extend_schema(request=None, responses=ResultSerializer)
    @action(detail=True, methods=["post"])
    def rescore(self, request, attempt_id=None):
        # rescoring is allowed for the test creator or moderators, who may not own this result: look it up unscoped
        result = TestResult.objects.select_related("test", "attempt").filter(attempt_id=attempt_id).first()
        if result is None:
            from rest_framework.exceptions import NotFound
            raise NotFound()
        from apps.core.permissions import MODERATE_TESTS, has_perm
        if not (result.user_id == request.user.pk or result.test.created_by_id == request.user.pk or has_perm(request.user, MODERATE_TESTS)):
            from rest_framework.exceptions import NotFound
            raise NotFound()
        return Response(ResultSerializer(services.rescore(result, request.user)).data)

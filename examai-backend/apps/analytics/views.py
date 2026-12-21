from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiParameter, OpenApiTypes, extend_schema
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.examinations.models import Examination
from apps.subjects.models import Subject
from apps.test_series.models import TestSeries
from apps.test_series.services import tests_visible_to

from . import services

EXAM = OpenApiParameter("examination", OpenApiTypes.UUID, required=False)


def _get(qs, pk):
    """get_object_or_404 that treats a malformed UUID as 'not found' instead of crashing."""
    import uuid
    from django.http import Http404
    try:
        uuid.UUID(str(pk))
    except ValueError:
        raise Http404
    return get_object_or_404(qs, pk=pk)


def _exam(request):
    eid = request.query_params.get("examination")
    return _get(Examination.objects.all(), eid) if eid else None


class _A(APIView):
    @extend_schema(parameters=[EXAM], responses=OpenApiTypes.OBJECT, tags=["analytics"])
    def get(self, request):
        return Response(self.compute(request))


class OverviewView(_A):
    def compute(self, r): return services.overview(r.user, _exam(r))


class SubjectsView(_A):
    def compute(self, r): return {"results": services.by_subject(r.user, _exam(r))}


class TopicsView(_A):
    def compute(self, r):
        sid = r.query_params.get("subject")
        subject = _get(Subject.objects.all(), sid) if sid else None
        return {"results": services.by_topic(r.user, subject, _exam(r))}


class WeakTopicsView(_A):
    def compute(self, r): return {"minimum_questions_per_topic": services.MIN_QUESTIONS_FOR_WEAK_TOPIC,
                                  "results": services.weak_topics(r.user, exam=_exam(r))}


class HistoryView(_A):
    def compute(self, r):
        try:
            limit = max(1, min(100, int(r.query_params.get("limit", 30))))
        except ValueError:
            limit = 30
        return {"results": services.history(r.user, limit, _exam(r))}


class ImprovementView(_A):
    def compute(self, r): return services.improvement(r.user, _exam(r))


class CompareView(APIView):
    @extend_schema(parameters=[OpenApiParameter("test", OpenApiTypes.UUID, required=True)], responses=OpenApiTypes.OBJECT, tags=["analytics"])
    def get(self, request):
        from rest_framework.exceptions import ValidationError
        tid = request.query_params.get("test")
        if not tid:
            raise ValidationError({"test": "This query parameter is required."})
        test = _get(tests_visible_to(request.user), tid)
        data = services.compare(request.user, test)
        if data is None:
            from apps.core.exceptions import DomainError
            raise DomainError("You have not attempted this test.", "not_attempted")
        return Response(data)


class ReadinessView(APIView):
    @extend_schema(parameters=[OpenApiParameter("examination", OpenApiTypes.UUID, required=True)], responses=OpenApiTypes.OBJECT, tags=["analytics"])
    def get(self, request):
        exam = _exam(request)
        if exam is None:
            from rest_framework.exceptions import ValidationError
            raise ValidationError({"examination": "This query parameter is required."})
        return Response(services.readiness(request.user, exam))

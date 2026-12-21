from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiTypes, extend_schema
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.examinations.models import Examination
from apps.test_series.models import TestSeries
from apps.test_series.services import tests_visible_to

from . import services


class _Base(APIView):
    @extend_schema(responses=OpenApiTypes.OBJECT, tags=["leaderboards"])
    def get(self, request, **kw):
        return Response(self.build(request, **kw))


class OverallView(_Base):
    def build(self, request): return services.board(request.user, scope="overall")


class WeeklyView(_Base):
    def build(self, request): return services.board(request.user, scope="weekly")


class MonthlyView(_Base):
    def build(self, request): return services.board(request.user, scope="monthly")


class ExamView(_Base):
    def build(self, request, exam_id):
        return services.board(request.user, scope="exam", exam=get_object_or_404(Examination, pk=exam_id))


class TestView(_Base):
    def build(self, request, test_id):
        test = get_object_or_404(tests_visible_to(request.user), pk=test_id)
        return services.board(request.user, scope="test", test=test)

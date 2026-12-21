from django_filters import rest_framework as filters
from drf_spectacular.utils import OpenApiTypes, extend_schema
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.filters import OrderingFilter, SearchFilter
from rest_framework.response import Response

from apps.question_papers.services import papers_visible_to
from rest_framework.generics import get_object_or_404

from . import services
from .models import TestBookmark, TestSeries
from .serializers import (EDITABLE, FromPaperSerializer, GenerateSerializer, SetQuestionsSerializer, TestDetailSerializer,
                          TestSeriesSerializer)


class TestFilter(filters.FilterSet):
    mine = filters.BooleanFilter(method="f_mine")
    bookmarked = filters.BooleanFilter(method="f_bookmarked")

    class Meta:
        model = TestSeries
        fields = ["examination", "subject", "topic", "kind", "language", "visibility", "publication_status"]

    def f_mine(self, qs, name, value):
        u = self.request.user
        return qs.filter(created_by=u) if value else qs.exclude(created_by=u)

    def f_bookmarked(self, qs, name, value):
        ids = TestBookmark.objects.filter(user=self.request.user).values("test_id")
        return qs.filter(pk__in=ids) if value else qs.exclude(pk__in=ids)


class TestSeriesViewSet(viewsets.ModelViewSet):
    filterset_class = TestFilter
    filter_backends = [filters.DjangoFilterBackend, SearchFilter, OrderingFilter]
    search_fields = ["title", "description"]
    ordering_fields = ["created_at", "published_at", "question_count", "attempt_count"]
    http_method_names = ["get", "post", "patch", "put", "delete", "head", "options"]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):          # schema generation has no real user
            return TestSeries.objects.none()
        return services.tests_visible_to(self.request.user)

    def get_serializer_class(self):
        return TestDetailSerializer if self.action == "retrieve" else TestSeriesSerializer

    def list(self, request, *a, **kw):
        page = self.paginate_queryset(self.filter_queryset(self.get_queryset()))
        marked = set(TestBookmark.objects.filter(user=request.user, test__in=[t.pk for t in page]).values_list("test_id", flat=True))
        ctx = {**self.get_serializer_context(), "bookmarked_ids": marked}
        return self.get_paginated_response(TestSeriesSerializer(page, many=True, context=ctx).data)

    def perform_create(self, serializer):
        serializer.save(created_by=self.request.user)

    def update(self, request, *args, **kwargs):
        test = self.get_object()
        services.require_manage(request.user, test)
        locked_fields = {"duration_minutes", "marks_per_question", "negative_marks_per_question", "allow_unverified_answers",
                         "retake_policy", "max_attempts", "answer_release_policy"}
        if test.is_locked and locked_fields & set(request.data.keys()):
            services.require_unlocked(test)
        if test.publication_status in ("published", "pending_approval") and "visibility" in request.data \
                and request.data["visibility"] != test.visibility:
            from apps.core.exceptions import Conflict
            raise Conflict("Unpublish the test before changing its visibility.", "unpublish_first")
        kwargs["partial"] = True
        resp = super().update(request, *args, **kwargs)
        test.refresh_from_db()
        if {"marks_per_question", "negative_marks_per_question"} & set(request.data.keys()):
            services.apply_marking(test)
            resp.data = TestSeriesSerializer(test, context=self.get_serializer_context()).data
        return resp

    def destroy(self, request, *a, **kw):
        services.delete_test(self.get_object(), request.user)
        return Response(status=204)

    @extend_schema(request=FromPaperSerializer, responses={201: TestSeriesSerializer})
    @action(detail=False, methods=["post"], url_path="from-paper")
    def from_paper(self, request):
        s = FromPaperSerializer(data=request.data); s.is_valid(raise_exception=True)
        d = dict(s.validated_data)
        paper = get_object_or_404(papers_visible_to(request.user), pk=d.pop("paper").pk)
        d.setdefault("title", paper.title)
        test = services.create_from_paper(request.user, paper, d)
        return Response(TestSeriesSerializer(test, context=self.get_serializer_context()).data, status=201)

    @extend_schema(request=GenerateSerializer, responses={201: TestSeriesSerializer})
    @action(detail=False, methods=["post"])
    def generate(self, request):
        s = GenerateSerializer(data=request.data); s.is_valid(raise_exception=True)
        d = dict(s.validated_data)
        count, difficulty = d.pop("count"), d.pop("difficulty")
        d.setdefault("title", "Practice test")
        sub = d.get("topic") or d.get("subject")
        if sub and not d.get("examination"):
            d["examination"] = (d["topic"].subject if d.get("topic") else d["subject"]).examination
        test, pool = services.create_from_bank(request.user, d, count=count, difficulty=difficulty)
        data = TestSeriesSerializer(test, context=self.get_serializer_context()).data
        return Response({**data, "available_questions": pool}, status=201)

    @extend_schema(request=SetQuestionsSerializer, responses=TestDetailSerializer)
    @action(detail=True, methods=["put"])
    def questions(self, request, pk=None):
        test = self.get_object()
        s = SetQuestionsSerializer(data=request.data); s.is_valid(raise_exception=True)
        services.set_questions(test, request.user, [dict(i) for i in s.validated_data["questions"]])
        test.refresh_from_db()
        return Response(TestDetailSerializer(test, context=self.get_serializer_context()).data)

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["get"])
    def validate(self, request, pk=None):
        test = self.get_object()
        services.require_manage(request.user, test)
        return Response(services.validate_for_publication(test))

    @extend_schema(request=None, responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post"])
    def publish(self, request, pk=None):
        test, report = services.publish(self.get_object(), request.user)
        return Response({"test": TestSeriesSerializer(test, context=self.get_serializer_context()).data, "report": report})

    @extend_schema(request=None, responses=TestSeriesSerializer)
    @action(detail=True, methods=["post"])
    def unpublish(self, request, pk=None):
        return Response(TestSeriesSerializer(services.unpublish(self.get_object(), request.user), context=self.get_serializer_context()).data)

    @extend_schema(request=None, responses=TestSeriesSerializer)
    @action(detail=True, methods=["post"], url_path="release-answers")
    def release_answers(self, request, pk=None):
        return Response(TestSeriesSerializer(services.release_answers(self.get_object(), request.user), context=self.get_serializer_context()).data)

    @extend_schema(request=None, responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["post", "delete"])
    def bookmark(self, request, pk=None):
        test = self.get_object()
        if request.method == "POST":
            TestBookmark.objects.get_or_create(user=request.user, test=test)
            return Response({"is_bookmarked": True}, status=status.HTTP_200_OK)
        TestBookmark.objects.filter(user=request.user, test=test).delete()
        return Response({"is_bookmarked": False})

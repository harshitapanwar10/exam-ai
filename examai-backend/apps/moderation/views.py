from django.db.models import Count, Q
from django_filters.rest_framework import DjangoFilterBackend
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.utils import OpenApiTypes, extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.filters import SearchFilter
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.models import LoginEvent, User
from apps.ai_services.models import AIProcessingLog
from apps.ai_services.serializers import AILogSerializer
from apps.core.exceptions import Conflict, DomainError
from apps.core.models import AdminActivityLog
from apps.core.permissions import (MANAGE_LEADERBOARD, MANAGE_USERS, MODERATE_TESTS, REVIEW_PAPERS, REVIEW_REPORTS, VIEW_AI_LOGS,
                                   VIEW_STATS, IsFullAdmin, require_perm)
from apps.core.services import log_admin_action
from apps.leaderboards.models import LeaderboardExclusion
from apps.question_papers.models import UploadedPaper
from apps.results.models import TestResult
from apps.test_attempts.models import TestAttempt
from apps.test_series import services as test_services
from apps.test_series.models import TestSeries

from . import services
from .models import TestFeedback, UserReport
from .serializers import (ActivityLogSerializer, AdminPaperSerializer, AdminReportSerializer, AdminTestSerializer, AdminUserSerializer,
                          DecisionSerializer, ExclusionSerializer, FeedbackSerializer, ReportCreateSerializer,
                          ReportUpdateSerializer, AdminUserUpdateSerializer, DeleteUserSerializer, LoginEventSerializer,
                          AdminResultSerializer)


# ------------------------------------------------------------------ student side
class MyReportViewSet(mixins.CreateModelMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    serializer_class = ReportCreateSerializer
    filterset_fields = ["status", "target_type"]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):          # schema generation has no real user
            return UserReport.objects.none()
        return UserReport.objects.filter(reporter=self.request.user)

    def create(self, request, *a, **kw):
        s = self.get_serializer(data=request.data); s.is_valid(raise_exception=True)
        report = services.create_report(request.user, **s.validated_data)
        return Response(self.get_serializer(report).data, status=201)


class FeedbackViewSet(mixins.CreateModelMixin, mixins.ListModelMixin, viewsets.GenericViewSet):
    serializer_class = FeedbackSerializer
    filterset_fields = ["test"]

    def get_queryset(self):
        if getattr(self, "swagger_fake_view", False):          # schema generation has no real user
            return TestFeedback.objects.none()
        return TestFeedback.objects.filter(test__in=test_services.tests_visible_to(self.request.user)).select_related("user__profile")

    def create(self, request, *a, **kw):
        s = self.get_serializer(data=request.data); s.is_valid(raise_exception=True)
        test = s.validated_data["test"]
        if not test_services.tests_visible_to(request.user).filter(pk=test.pk).exists():
            from rest_framework.exceptions import NotFound
            raise NotFound()
        if not TestResult.objects.filter(user=request.user, test=test).exists():
            raise Conflict("You can review a test after you have finished it.", "attempt_required")
        obj, created = TestFeedback.objects.update_or_create(user=request.user, test=test, defaults={
            "rating": s.validated_data["rating"], "comment": s.validated_data.get("comment", "")})
        return Response(self.get_serializer(obj).data, status=201 if created else 200)


# ------------------------------------------------------------------ admin side (/api/v1/admin/)
class AdminUserViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet):
    queryset = User.objects.all()
    serializer_class = AdminUserSerializer
    permission_classes = [require_perm(MANAGE_USERS)]
    filter_backends = [DjangoFilterBackend, SearchFilter]
    search_fields = ["email", "username", "full_name", "phone"]
    filterset_fields = ["role", "status"]

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["get"])
    def overview(self, request, pk=None):
        """Profile-level review: uploads, results, recent logins and counts."""
        user = self.get_object()
        return Response({"user": AdminUserSerializer(user).data, **services.user_overview(user)})

    def get_permissions(self):
        return [IsFullAdmin()] if self.action == "destroy" else super().get_permissions()

    @extend_schema(request=DeleteUserSerializer, responses={204: None})
    def destroy(self, request, pk=None):
        s = DeleteUserSerializer(data=request.data); s.is_valid(raise_exception=True)
        services.delete_user(request.user, self.get_object(), s.validated_data["confirm_username"])
        return Response(status=204)

    @extend_schema(responses={(200, "text/csv"): OpenApiTypes.BINARY})
    @action(detail=False, methods=["get"])
    def export(self, request):
        """CSV of the (optionally filtered / searched) user list. Cells starting with = + - @ are neutralised."""
        import csv

        from django.http import HttpResponse
        rows = self.filter_queryset(self.get_queryset())
        resp = HttpResponse(content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = 'attachment; filename="examai-users.csv"'
        resp.write("\ufeff")        # BOM so Excel reads Hindi names correctly
        w = csv.writer(resp)
        w.writerow(["id", "username", "full_name", "phone", "email", "role", "status", "registered_at", "last_login"])

        def safe(v):
            v = "" if v is None else str(v)
            return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v
        for u in rows.iterator():
            w.writerow([u.pk, safe(u.username), safe(u.full_name), safe(u.phone), safe(u.email), u.role, u.status,
                        u.date_joined.isoformat(), u.last_login.isoformat() if u.last_login else ""])
        log_admin_action(request.user, "export_users", "user", "", {"rows": rows.count()}, request=request)
        return resp

    @extend_schema(request=AdminUserUpdateSerializer, responses=AdminUserSerializer)
    @action(detail=True, methods=["patch"], url_path="state")
    def update_state(self, request, pk=None):
        s = AdminUserUpdateSerializer(data=request.data); s.is_valid(raise_exception=True)
        if not s.validated_data:
            raise DomainError("Nothing to update.", "empty_update")
        user = services.set_user_state(request.user, self.get_object(), **s.validated_data)
        return Response(AdminUserSerializer(user).data)


class AdminPaperViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, mixins.DestroyModelMixin, viewsets.GenericViewSet):
    queryset = UploadedPaper.objects.select_related("uploaded_by")
    serializer_class = AdminPaperSerializer
    permission_classes = [require_perm(REVIEW_PAPERS)]
    filterset_fields = ["status", "publication_status", "examination", "uploaded_by"]
    filter_backends = [DjangoFilterBackend, SearchFilter]
    search_fields = ["title", "uploaded_by__username", "uploaded_by__phone"]

    def perform_destroy(self, instance):
        from apps.question_papers.services import delete_paper
        delete_paper(instance, self.request.user)
        log_admin_action(self.request.user, "delete_paper", "paper", instance.pk, {"title": instance.title}, request=self.request)

    @extend_schema(responses=OpenApiTypes.OBJECT)
    @action(detail=True, methods=["get"])
    def questions(self, request, pk=None):
        """The questions extracted from this paper (with options)."""
        paper = self.get_object()
        qs = paper.questions.order_by("question_number").prefetch_related("options")
        return Response([{"id": str(q.pk), "number": q.question_number, "text_en": q.text_en, "text_hi": q.text_hi,
                          "verification_status": q.verification_status, "flags": q.flags,
                          "options": [{"label": o.label, "text_en": o.text_en, "text_hi": o.text_hi} for o in q.options.all()]} for q in qs[:500]])

    @extend_schema(request=DecisionSerializer, responses=AdminPaperSerializer)
    @action(detail=True, methods=["post"])
    def review(self, request, pk=None):
        s = DecisionSerializer(data=request.data); s.is_valid(raise_exception=True)
        return Response(AdminPaperSerializer(services.review_paper(self.get_object(), request.user, **s.validated_data)).data)


class AdminTestViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    queryset = TestSeries.objects.select_related("created_by")
    serializer_class = AdminTestSerializer
    permission_classes = [require_perm(MODERATE_TESTS)]
    filterset_fields = ["publication_status", "visibility"]

    @extend_schema(request=DecisionSerializer, responses=AdminTestSerializer)
    @action(detail=True, methods=["post"])
    def review(self, request, pk=None):
        s = DecisionSerializer(data=request.data); s.is_valid(raise_exception=True)
        t = test_services.moderate(self.get_object(), request.user, approve=s.validated_data["approve"], note=s.validated_data["note"])
        log_admin_action(request.user, "approve_test" if t.publication_status == "published" else "reject_test", "test", t.pk,
                         {"note": s.validated_data["note"]}, request=request)
        return Response(AdminTestSerializer(t).data)


class AdminReportViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    queryset = UserReport.objects.select_related("reporter").prefetch_related("history")
    serializer_class = AdminReportSerializer
    permission_classes = [require_perm(REVIEW_REPORTS)]
    filterset_fields = ["status", "target_type", "reason"]

    @extend_schema(request=ReportUpdateSerializer, responses=AdminReportSerializer)
    @action(detail=True, methods=["post"])
    def handle(self, request, pk=None):
        s = ReportUpdateSerializer(data=request.data); s.is_valid(raise_exception=True)
        return Response(AdminReportSerializer(services.update_report(self.get_object(), request.user, **s.validated_data)).data)


class AdminAILogViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    queryset = AIProcessingLog.objects.select_related("user")
    serializer_class = AILogSerializer
    permission_classes = [require_perm(VIEW_AI_LOGS)]
    filterset_fields = ["feature", "status", "provider"]


class AdminLoginHistoryViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    queryset = LoginEvent.objects.select_related("user")
    serializer_class = LoginEventSerializer
    permission_classes = [require_perm(MANAGE_USERS)]
    filter_backends = [DjangoFilterBackend, SearchFilter]
    filterset_fields = ["success", "user"]
    search_fields = ["identifier", "ip_address"]


class AdminResultViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    """Monitor completed attempts: filter by ?user= or ?test=."""
    queryset = TestResult.objects.select_related("user", "test")
    serializer_class = AdminResultSerializer
    permission_classes = [require_perm(VIEW_STATS)]
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ["user", "test"]


class AdminActivityLogViewSet(mixins.ListModelMixin, viewsets.GenericViewSet):
    queryset = AdminActivityLog.objects.select_related("actor")
    serializer_class = ActivityLogSerializer
    permission_classes = [IsFullAdmin]
    filterset_fields = ["action", "target_type"]


class AdminStatsView(APIView):
    permission_classes = [require_perm(VIEW_STATS)]

    @extend_schema(responses=OpenApiTypes.OBJECT, tags=["admin"])
    def get(self, request):
        day = timezone.now() - timezone.timedelta(days=1) if hasattr(timezone, "timedelta") else None
        from datetime import timedelta
        day = timezone.now() - timedelta(days=1)
        from django.db.models.functions import TruncDate, TruncMonth

        from apps.questions.models import Question
        now = timezone.now()
        users = User.objects.aggregate(
            total=Count("id"), students=Count("id", filter=Q(role="student")),
            suspended=Count("id", filter=Q(status="suspended")),
            active=Count("id", filter=Q(status="active", last_login__gte=now - timedelta(days=30))))
        daily = (User.objects.filter(date_joined__gte=now - timedelta(days=30)).annotate(d=TruncDate("date_joined"))
                 .values("d").annotate(n=Count("id")).order_by("d"))
        monthly = (User.objects.filter(date_joined__gte=now - timedelta(days=365)).annotate(m=TruncMonth("date_joined"))
                   .values("m").annotate(n=Count("id")).order_by("m"))
        return Response({
            "users": users,
            "registrations": {"daily_last_30_days": [{"date": r["d"], "count": r["n"]} for r in daily],
                              "monthly_last_12_months": [{"month": r["m"].date(), "count": r["n"]} for r in monthly]},
            "totals": {"uploaded_papers": UploadedPaper.objects.count(), "extracted_questions": Question.objects.filter(origin="paper").count(),
                       "test_series": TestSeries.objects.count(), "attempts": TestAttempt.objects.count()},
            "failed_logins_last_24h": LoginEvent.objects.filter(success=False, created_at__gte=day).count(),
            "papers": {s: UploadedPaper.objects.filter(status=s).count() for s in UploadedPaper.Status.values},
            "tests": {s: TestSeries.objects.filter(publication_status=s).count() for s in TestSeries.Publication.values},
            "attempts": {"total": TestAttempt.objects.count(), "last_24h": TestAttempt.objects.filter(started_at__gte=day).count(),
                         "in_progress": TestAttempt.objects.filter(status="in_progress").count()},
            "reports_open": UserReport.objects.filter(status__in=["open", "reviewing"]).count(),
            "ai_calls_last_24h": AIProcessingLog.objects.filter(created_at__gte=day).count(),
            "ai_failures_last_24h": AIProcessingLog.objects.filter(created_at__gte=day).exclude(status="success").count(),
        })


class AdminExclusionView(APIView):
    permission_classes = [require_perm(MANAGE_LEADERBOARD)]

    @extend_schema(responses=OpenApiTypes.OBJECT, tags=["admin"])
    def get(self, request):
        return Response([{"user": str(e.user_id), "reason": e.reason, "created_at": e.created_at}
                         for e in LeaderboardExclusion.objects.all()])

    @extend_schema(request=ExclusionSerializer, responses=OpenApiTypes.OBJECT, tags=["admin"])
    def post(self, request):
        s = ExclusionSerializer(data=request.data); s.is_valid(raise_exception=True)
        user = get_object_or_404(User, pk=s.validated_data["user"])
        LeaderboardExclusion.objects.update_or_create(user=user, defaults={"reason": s.validated_data["reason"], "excluded_by": request.user})
        log_admin_action(request.user, "leaderboard_exclude", "user", user.pk, {"reason": s.validated_data["reason"]}, request=request)
        return Response({"user": str(user.pk), "excluded": True}, status=201)

    @extend_schema(responses=OpenApiTypes.OBJECT, tags=["admin"])
    def delete(self, request):
        uid = request.query_params.get("user")
        n, _ = LeaderboardExclusion.objects.filter(user_id=uid).delete() if uid else (0, None)
        if not n:
            from rest_framework.exceptions import NotFound
            raise NotFound()
        log_admin_action(request.user, "leaderboard_include", "user", uid, request=request)
        return Response(status=204)

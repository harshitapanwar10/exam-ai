from django.urls import path
from rest_framework.routers import DefaultRouter

from apps.core.views import AdminSiteSettingsView, AdminSystemView

from . import views

public = DefaultRouter()
public.register("reports", views.MyReportViewSet, basename="report")
public.register("feedback", views.FeedbackViewSet, basename="feedback")

admin = DefaultRouter()
admin.include_root_view = False        # the browsable API index would list every admin endpoint to any signed-in user
admin.register("users", views.AdminUserViewSet, basename="admin-user")
admin.register("papers", views.AdminPaperViewSet, basename="admin-paper")
admin.register("tests", views.AdminTestViewSet, basename="admin-test")
admin.register("reports", views.AdminReportViewSet, basename="admin-report")
admin.register("ai-logs", views.AdminAILogViewSet, basename="admin-ai-log")
admin.register("login-history", views.AdminLoginHistoryViewSet, basename="admin-login-history")
admin.register("results", views.AdminResultViewSet, basename="admin-result")
admin.register("activity-logs", views.AdminActivityLogViewSet, basename="admin-activity-log")

urlpatterns = public.urls
admin_urlpatterns = admin.urls + [
    path("stats/", views.AdminStatsView.as_view()),
    path("site-settings/", AdminSiteSettingsView.as_view()),
    path("system/", AdminSystemView.as_view()),
    path("leaderboard-exclusions/", views.AdminExclusionView.as_view()),
]

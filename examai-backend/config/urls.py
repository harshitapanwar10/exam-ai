from django.contrib import admin
from apps.core.views import RootView
from apps.moderation import urls as moderation_urls
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

import apps.accounts.urls as account_urls
import apps.subjects.urls as subject_urls

api = [
    path("", include("apps.core.urls")),
    path("auth/", include(account_urls.urlpatterns)),
    path("users/", include(account_urls.user_urlpatterns)),
    path("examinations/", include("apps.examinations.urls")),
    path("subjects/", include(subject_urls.urlpatterns)),
    path("topics/", include(subject_urls.topic_urlpatterns)),
    path("papers/", include("apps.question_papers.urls")),
    path("questions/", include("apps.questions.urls")),
    path("tests/", include("apps.test_series.urls")),
    path("attempts/", include("apps.test_attempts.urls")),
    path("results/", include("apps.results.urls")),
    path("analytics/", include("apps.analytics.urls")),
    path("leaderboards/", include("apps.leaderboards.urls")),
    path("", include("apps.moderation.urls")),
    path("admin/references/", include("apps.references.urls")),
    path("admin/", include((moderation_urls.admin_urlpatterns, "admin-api"))),
    path("ai/", include("apps.ai_services.urls")),
    path("notifications/", include("apps.notifications.urls")),
]

urlpatterns = [
    path("", RootView.as_view(), name="root"),                         # friendly answer for GET / (no more 404)
    path("admin/", admin.site.urls),                                  # Django Admin (initial management UI)
    path("api/v1/", include(api)),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="swagger-ui"),
]

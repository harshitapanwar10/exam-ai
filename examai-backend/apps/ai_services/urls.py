from django.urls import path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("jobs", views.JobViewSet, basename="ai-job")

urlpatterns = [
    path("papers/<uuid:paper_id>/generate-answers/", views.GenerateAnswersView.as_view()),
    path("papers/<uuid:paper_id>/answer-status/", views.PaperAnswerStatusView.as_view()),
    path("jobs/<uuid:job_id>/cancel/", views.CancelJobView.as_view()),
    path("engine/", views.EngineView.as_view()),
    path("engine/test/<str:name>/", views.EngineTestProviderView.as_view()),
    path("engine/resume/<str:name>/", views.EngineResumeView.as_view()),
    path("status/", views.AIStatusView.as_view()),
    path("test-connection/", views.TestConnectionView.as_view()),
    path("usage/", views.UsageView.as_view()),
    path("ask/", views.AskView.as_view()),
    path("explain-concept/", views.ExplainConceptView.as_view()),
    path("revision-notes/", views.RevisionNotesView.as_view()),
    path("explain-mcq/", views.ExplainMCQView.as_view()),
    path("similar-mcqs/", views.SimilarMCQsView.as_view()),
    path("recommend-topics/", views.RecommendTopicsView.as_view()),
    path("analyze-mistakes/", views.AnalyzeMistakesView.as_view()),
    path("topic-questions/", views.TopicQuestionsView.as_view()),
] + router.urls

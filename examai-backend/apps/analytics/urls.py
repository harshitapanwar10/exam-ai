from django.urls import path

from . import views

urlpatterns = [
    path("overview/", views.OverviewView.as_view()),
    path("subjects/", views.SubjectsView.as_view()),
    path("topics/", views.TopicsView.as_view()),
    path("weak-topics/", views.WeakTopicsView.as_view()),
    path("history/", views.HistoryView.as_view()),
    path("improvement/", views.ImprovementView.as_view()),
    path("compare/", views.CompareView.as_view()),
    path("readiness/", views.ReadinessView.as_view()),
]

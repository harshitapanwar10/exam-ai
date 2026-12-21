from django.urls import path

from . import views

urlpatterns = [
    path("overall/", views.OverallView.as_view()),
    path("weekly/", views.WeeklyView.as_view()),
    path("monthly/", views.MonthlyView.as_view()),
    path("exam/<uuid:exam_id>/", views.ExamView.as_view()),
    path("test/<uuid:test_id>/", views.TestView.as_view()),
]

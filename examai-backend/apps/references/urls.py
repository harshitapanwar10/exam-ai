from django.urls import path

from . import views

urlpatterns = [
    path("", views.ReferenceListCreateView.as_view()),
    path("search/", views.ReferenceSearchView.as_view()),
    path("<uuid:pk>/", views.ReferenceDetailView.as_view()),
    path("<uuid:pk>/file/", views.ReferenceFileView.as_view()),
    path("<uuid:pk>/reindex/", views.ReferenceReindexView.as_view()),
]

from rest_framework.routers import DefaultRouter

from .views import SubjectViewSet, TopicViewSet

subject_router = DefaultRouter()
subject_router.register("", SubjectViewSet, basename="subject")
topic_router = DefaultRouter()
topic_router.register("", TopicViewSet, basename="topic")

urlpatterns = subject_router.urls
topic_urlpatterns = topic_router.urls

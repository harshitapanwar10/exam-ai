from rest_framework.routers import DefaultRouter

from .views import TestSeriesViewSet

router = DefaultRouter()
router.register("", TestSeriesViewSet, basename="test")
urlpatterns = router.urls

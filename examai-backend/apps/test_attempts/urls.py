from rest_framework.routers import DefaultRouter

from .views import AttemptViewSet

router = DefaultRouter()
router.register("", AttemptViewSet, basename="attempt")
urlpatterns = router.urls

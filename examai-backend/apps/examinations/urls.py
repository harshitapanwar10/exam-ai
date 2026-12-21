from rest_framework.routers import DefaultRouter

from .views import ExaminationViewSet

router = DefaultRouter()
router.register("", ExaminationViewSet, basename="examination")
urlpatterns = router.urls

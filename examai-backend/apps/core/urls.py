from django.urls import path

from .views import HealthView, SiteInfoView

urlpatterns = [path("health/", HealthView.as_view(), name="health"), path("site/", SiteInfoView.as_view(), name="site-info")]

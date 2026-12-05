from django.urls import include, path

urlpatterns = [path("api/", include("timing_api.urls"))]

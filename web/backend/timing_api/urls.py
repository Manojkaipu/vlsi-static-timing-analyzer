from django.urls import path

from . import views

urlpatterns = [
    path("examples/", views.ExamplesView.as_view()),
    path("analyses/", views.AnalysisListView.as_view()),
    path("analyses/<uuid:pk>/", views.AnalysisDetailView.as_view()),
    path("analyses/<uuid:pk>/report.txt", views.AnalysisReportView.as_view()),
    path("analyses/<uuid:pk>/explain/", views.ExplainView.as_view()),
]

from django.urls import path

from . import views

app_name = "reports"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("reports/", views.index, name="index"),
    path("reports/<str:section>/", views.report, name="section"),
]

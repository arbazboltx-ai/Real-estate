from django.urls import path

from . import views

app_name = "maintenance"

urlpatterns = [
    path("tradesmen/", views.TradesmanList.as_view(), name="tradesman_list"),
    path("tradesmen/new/", views.TradesmanCreate.as_view(), name="tradesman_create"),
    path("tradesmen/<int:pk>/", views.TradesmanDetail.as_view(), name="tradesman_detail"),
    path("tradesmen/<int:pk>/edit/", views.TradesmanUpdate.as_view(), name="tradesman_update"),
    path("jobs/", views.JobList.as_view(), name="job_list"),
    path("jobs/new/", views.JobCreate.as_view(), name="job_create"),
    path("jobs/<int:pk>/", views.JobDetail.as_view(), name="job_detail"),
    path("jobs/<int:pk>/edit/", views.JobUpdate.as_view(), name="job_update"),
    path("jobs/<int:pk>/status/", views.set_job_status, name="job_status"),
]

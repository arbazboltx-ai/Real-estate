from django.urls import path

from . import views

app_name = "activity"

urlpatterns = [
    path("<str:kind>/<int:pk>/<str:record>/add/", views.add, name="add"),
    path("documents/<int:pk>/download/", views.download, name="download"),
]

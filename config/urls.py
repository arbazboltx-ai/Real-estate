from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("account/", include("accounts.urls")),
    path("activity/", include("activity.urls")),
    path("maintenance/", include("maintenance.urls")),
    path("inbox/", include("inbox.urls")),
    path("", include("portfolio.urls")),
    path("", include("reports.urls")),
]

from django.urls import path

from . import views

app_name = "inbox"

urlpatterns = [
    path("", views.InboxList.as_view(), name="list"),
    path("settings/", views.mailbox_settings, name="settings"),
    path("test-connection/", views.test_connection, name="test_connection"),
    path("poll/", views.poll_now, name="poll"),
    path("teach/", views.teach, name="teach"),
    path("teach/upload/", views.upload_doc, name="upload_doc"),
    path("teach/<int:pk>/delete/", views.delete_doc, name="delete_doc"),
    path("<int:pk>/", views.EmailDetail.as_view(), name="detail"),
    path("<int:pk>/approve/", views.approve_and_send, name="approve"),
    path("<int:pk>/ignore/", views.ignore_email, name="ignore"),
]

from django.urls import path

from . import views

app_name = "portfolio"

urlpatterns = [
    path("tenants/", views.TenantList.as_view(), name="tenant_list"),
    path("tenants/new/", views.TenantCreate.as_view(), name="tenant_create"),
    path("tenants/<int:pk>/", views.TenantDetail.as_view(), name="tenant_detail"),
    path("tenants/<int:pk>/edit/", views.TenantUpdate.as_view(), name="tenant_update"),
    path("tenants/<int:pk>/rent-paid/", views.record_rent, name="record_rent"),
    path("properties/", views.PropertyList.as_view(), name="property_list"),
    path("properties/new/", views.PropertyCreate.as_view(), name="property_create"),
    path("properties/<int:pk>/", views.PropertyDetail.as_view(), name="property_detail"),
    path("properties/<int:pk>/edit/", views.PropertyUpdate.as_view(), name="property_update"),
    path("landlords/", views.LandlordList.as_view(), name="landlord_list"),
    path("landlords/new/", views.LandlordCreate.as_view(), name="landlord_create"),
    path("landlords/<int:pk>/", views.LandlordDetail.as_view(), name="landlord_detail"),
    path("landlords/<int:pk>/edit/", views.LandlordUpdate.as_view(), name="landlord_update"),
]

from django.contrib import admin

from .models import Landlord, Property, RentPayment, Tenant


@admin.register(Landlord)
class LandlordAdmin(admin.ModelAdmin):
    list_display = ("full_name", "company", "email", "phone")
    list_filter = ("company",)
    search_fields = ("first_name", "last_name", "business_name", "email")


@admin.register(Property)
class PropertyAdmin(admin.ModelAdmin):
    list_display = ("address_line1", "postcode", "landlord", "company")
    list_filter = ("company", "property_type")
    search_fields = ("address_line1", "postcode", "town")


@admin.register(Tenant)
class TenantAdmin(admin.ModelAdmin):
    list_display = ("full_name", "property", "status", "next_rent_due_date", "company")
    list_filter = ("company", "status")
    search_fields = ("first_name", "last_name", "email", "phone")


@admin.register(RentPayment)
class RentPaymentAdmin(admin.ModelAdmin):
    list_display = ("tenant", "due_date", "paid_on", "amount", "company")
    list_filter = ("company",)

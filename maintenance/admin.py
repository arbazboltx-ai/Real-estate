from django.contrib import admin

from .models import Job, Tradesman


@admin.register(Tradesman)
class TradesmanAdmin(admin.ModelAdmin):
    list_display = ("name", "trade", "is_available", "company")
    list_filter = ("company", "trade", "is_available")


@admin.register(Job)
class JobAdmin(admin.ModelAdmin):
    list_display = ("title", "property", "status", "priority", "tradesman", "company")
    list_filter = ("company", "status", "priority")

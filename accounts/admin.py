from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import Account, Company, Membership, User

admin.site.register(User, UserAdmin)


class CompanyInline(admin.TabularInline):
    model = Company
    extra = 0


@admin.register(Account)
class AccountAdmin(admin.ModelAdmin):
    list_display = ("name", "owner", "created_at")
    inlines = [CompanyInline]


class MembershipInline(admin.TabularInline):
    model = Membership
    extra = 0


@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    list_display = ("name", "account", "created_at")
    inlines = [MembershipInline]

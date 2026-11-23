from django import forms
from django.utils import timezone

from accounts.mixins import CompanyScopedForm

from .models import Landlord, Property, RentPayment, Tenant

DATE = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


class LandlordForm(CompanyScopedForm, forms.ModelForm):
    class Meta:
        model = Landlord
        fields = ("first_name", "last_name", "business_name", "email", "phone", "address", "other_details")
        widgets = {"address": forms.Textarea(attrs={"rows": 3}), "other_details": forms.Textarea(attrs={"rows": 3})}


class PropertyForm(CompanyScopedForm, forms.ModelForm):
    class Meta:
        model = Property
        fields = ("landlord", "address_line1", "address_line2", "town", "postcode",
                  "property_type", "bedrooms", "rent_price", "details")
        widgets = {"details": forms.Textarea(attrs={"rows": 4})}

    def clean_postcode(self):
        return self.cleaned_data["postcode"].upper().strip()


class TenantForm(CompanyScopedForm, forms.ModelForm):
    class Meta:
        model = Tenant
        fields = ("first_name", "last_name", "email", "phone", "property", "status",
                  "check_in_date", "check_out_date", "rent_amount", "rent_frequency",
                  "next_rent_due_date", "next_inspection_date", "emergency_contact", "other_details")
        widgets = {
            "check_in_date": DATE, "check_out_date": DATE,
            "next_rent_due_date": DATE, "next_inspection_date": DATE,
            "other_details": forms.Textarea(attrs={"rows": 3}),
        }
        labels = {"property": "Property they are renting"}

    def clean(self):
        data = super().clean()
        check_in, check_out = data.get("check_in_date"), data.get("check_out_date")
        if check_in and check_out and check_out < check_in:
            self.add_error("check_out_date", "Check-out can't be before check-in.")
        return data

    def save(self, commit=True):
        tenant = super().save(commit=False)
        # The due date entered here sets the rent day used for future months.
        if "next_rent_due_date" in self.changed_data and tenant.next_rent_due_date:
            tenant.rent_day = tenant.next_rent_due_date.day
        if commit:
            tenant.save()
        return tenant


class RentPaidForm(forms.ModelForm):
    class Meta:
        model = RentPayment
        fields = ("paid_on", "amount", "method", "reference")
        widgets = {"paid_on": DATE}

    def __init__(self, *args, tenant=None, **kwargs):
        super().__init__(*args, **kwargs)
        if tenant is not None and not self.is_bound:
            self.initial.setdefault("paid_on", timezone.localdate())
            self.initial.setdefault("amount", tenant.rent_amount)

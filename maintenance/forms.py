from django import forms

from accounts.mixins import CompanyScopedForm

from .models import Job, Tradesman

DATE = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


class TradesmanForm(CompanyScopedForm, forms.ModelForm):
    class Meta:
        model = Tradesman
        fields = ("name", "business_name", "trade", "phone", "email", "areas_covered", "is_available", "other_details")
        widgets = {"other_details": forms.Textarea(attrs={"rows": 3})}


class JobForm(CompanyScopedForm, forms.ModelForm):
    class Meta:
        model = Job
        fields = ("property", "tenant", "title", "description", "priority", "status",
                  "tradesman", "reported_on", "target_date", "resolution")
        widgets = {"reported_on": DATE, "target_date": DATE,
                   "description": forms.Textarea(attrs={"rows": 4}),
                   "resolution": forms.Textarea(attrs={"rows": 3})}

    def clean(self):
        data = super().clean()
        prop, tenant = data.get("property"), data.get("tenant")
        if prop and tenant and tenant.property_id != prop.pk:
            self.add_error("tenant", "This tenant isn't linked to the selected property.")
        return data

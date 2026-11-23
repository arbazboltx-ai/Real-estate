from django import forms
from django.contrib.auth.forms import UserCreationForm

from .models import Company, User


class SignupForm(UserCreationForm):
    email = forms.EmailField()
    account_name = forms.CharField(label="Business name", max_length=200)
    company_name = forms.CharField(label="First company name", max_length=200)

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "email")


class CompanyForm(forms.ModelForm):
    class Meta:
        model = Company
        fields = ("name", "phone", "email", "address")
        widgets = {"address": forms.Textarea(attrs={"rows": 3})}

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .forms import CompanyForm, SignupForm
from .middleware import SESSION_KEY
from .models import Account, Company, Membership


def signup(request):
    if request.user.is_authenticated:
        return redirect("accounts:choose_company")
    form = SignupForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            user = form.save()
            account = Account.objects.create(name=form.cleaned_data["account_name"], owner=user)
            company = Company.objects.create(account=account, name=form.cleaned_data["company_name"])
            Membership.objects.create(user=user, company=company, role=Membership.Role.ADMIN)
        login(request, user)
        request.session[SESSION_KEY] = company.pk
        return redirect("reports:dashboard")
    return render(request, "accounts/signup.html", {"form": form})


@login_required
def choose_company(request):
    memberships = request.user.memberships.select_related("company", "company__account")
    if request.method == "POST":
        company = get_object_or_404(Company, pk=request.POST.get("company"), memberships__user=request.user)
        request.session[SESSION_KEY] = company.pk
        return redirect("reports:dashboard")
    if memberships.count() == 1:
        request.session[SESSION_KEY] = memberships[0].company_id
        return redirect("reports:dashboard")
    can_add = request.user.owned_accounts.exists()
    return render(request, "accounts/choose_company.html", {"memberships": memberships, "can_add": can_add})


@login_required
def add_company(request):
    """Account owners can add more companies to their account."""
    account = request.user.owned_accounts.first()
    if account is None:
        raise Http404("Only the account owner can add companies.")
    form = CompanyForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        company = form.save(commit=False)
        company.account = account
        company.save()
        Membership.objects.create(user=request.user, company=company, role=Membership.Role.ADMIN)
        request.session[SESSION_KEY] = company.pk
        messages.success(request, f"Added {company.name}.")
        return redirect("reports:dashboard")
    return render(request, "accounts/company_form.html", {"form": form})


@login_required
@require_POST
def switch_company(request):
    company = get_object_or_404(Company, pk=request.POST.get("company"), memberships__user=request.user)
    request.session[SESSION_KEY] = company.pk
    return redirect("reports:dashboard")

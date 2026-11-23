from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.views.generic import CreateView, DetailView, ListView, UpdateView

from accounts.mixins import CompanyFormMixin, CompanyRequiredMixin
from activity.timeline import activity_context

from .forms import LandlordForm, PropertyForm, RentPaidForm, TenantForm
from .models import DueStatus, Landlord, Property, Tenant


class SearchListMixin:
    """List view with a ?q= search. HTMX requests get only the results table."""

    search_fields = ()
    paginate_by = 25
    filter_keys = ()

    def get_queryset(self):
        qs = super().get_queryset()
        q = self.request.GET.get("q", "").strip()
        if q:
            cond = Q()
            for term in q.split():
                term_cond = Q()
                for f in self.search_fields:
                    term_cond |= Q(**{f"{f}__icontains": term})
                cond &= term_cond
            qs = qs.filter(cond)
        return qs

    def get_filter_count(self):
        """How many non-default filters are active, for the Filters button badge."""
        return sum(1 for k in self.filter_keys if self.request.GET.get(k))

    def due_filter(self, qs, param, field, soon_days):
        """Apply a due-status filter (overdue/due_soon/ok/unset) on a date field."""
        today = timezone.localdate()
        soon = today + timedelta(days=soon_days)
        value = self.request.GET.get(param)
        if value == DueStatus.OVERDUE:
            return qs.filter(**{f"{field}__lt": today})
        if value == DueStatus.DUE_SOON:
            return qs.filter(**{f"{field}__gte": today, f"{field}__lte": soon})
        if value == DueStatus.OK:
            return qs.filter(**{f"{field}__gt": soon})
        if value == DueStatus.NONE:
            return qs.filter(**{f"{field}__isnull": True})
        return qs

    def get_template_names(self):
        # Only the search/filter/pagination requests (which target #results)
        # get the bare rows partial. Boosted navigation also sends HX-Request
        # but must receive the full page, so key on HX-Target instead.
        if self.request.headers.get("HX-Target") == "results":
            return [self.partial_template]
        return super().get_template_names()

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["q"] = self.request.GET.get("q", "")
        params = self.request.GET.copy()
        params.pop("page", None)
        ctx["querystring"] = params.urlencode()
        return ctx


# ---- Tenants -------------------------------------------------------------

class TenantList(CompanyRequiredMixin, SearchListMixin, ListView):
    model = Tenant
    partial_template = "portfolio/_tenant_rows.html"
    search_fields = ("first_name", "last_name", "email", "phone",
                     "property__address_line1", "property__postcode", "property__town")
    filter_keys = ("rent", "inspection", "property", "frequency")

    def get_queryset(self):
        qs = super().get_queryset().select_related("property", "property__landlord")
        status = self.request.GET.get("status", "active")
        if status in (Tenant.Status.ACTIVE, Tenant.Status.FORMER):
            qs = qs.filter(status=status)
        else:
            status = "all"
        if status != Tenant.Status.FORMER:
            qs = self.due_filter(qs, "rent", "next_rent_due_date", settings.RENT_DUE_SOON_DAYS)
        qs = self.due_filter(qs, "inspection", "next_inspection_date", settings.INSPECTION_DUE_SOON_DAYS)
        if prop := self.request.GET.get("property"):
            qs = qs.filter(property_id=prop)
        if (freq := self.request.GET.get("frequency")) in Tenant.Frequency.values:
            qs = qs.filter(rent_frequency=freq)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        get = self.request.GET.get
        ctx.update({
            "status": get("status", "active"),
            "rent": get("rent", ""),
            "inspection": get("inspection", ""),
            "property": get("property", ""),
            "frequency": get("frequency", ""),
            "frequencies": Tenant.Frequency.choices,
            "due_choices": DueStatus.choices,
            "filter_properties": Property.objects.filter(company=self.request.company).order_by("address_line1"),
            "filter_count": self.get_filter_count(),
        })
        return ctx


class TenantDetail(CompanyRequiredMixin, DetailView):
    model = Tenant

    def get_queryset(self):
        return super().get_queryset().select_related("property", "property__landlord")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        t = self.object
        ctx.update(activity_context(t, "tenant"))
        ctx["rent_form"] = RentPaidForm(tenant=t)
        ctx["payments"] = t.rent_payments.all()[:12]
        ctx["jobs"] = t.jobs.select_related("tradesman")[:10]
        return ctx


class TenantCreate(CompanyRequiredMixin, CompanyFormMixin, CreateView):
    model = Tenant
    form_class = TenantForm

    def get_initial(self):
        initial = super().get_initial()
        if prop := self.request.GET.get("property"):
            initial["property"] = prop
        return initial

    def form_valid(self, form):
        messages.success(self.request, "Tenant added.")
        return super().form_valid(form)


class TenantUpdate(CompanyRequiredMixin, CompanyFormMixin, UpdateView):
    model = Tenant
    form_class = TenantForm

    def form_valid(self, form):
        messages.success(self.request, "Tenant updated.")
        return super().form_valid(form)


@login_required
@require_POST
def record_rent(request, pk):
    if request.company is None:
        raise Http404
    tenant = get_object_or_404(Tenant, pk=pk, company=request.company)
    form = RentPaidForm(request.POST, tenant=tenant)
    if not tenant.next_rent_due_date:
        messages.error(request, "Set a next rent due date on this tenant first.")
    elif form.is_valid():
        due = tenant.next_rent_due_date
        d = form.cleaned_data
        tenant.record_rent_paid(paid_on=d["paid_on"], amount=d["amount"], method=d["method"],
                                reference=d["reference"], user=request.user)
        messages.success(request, f"Rent due {due:%d %b %Y} marked paid. Next due {tenant.next_rent_due_date:%d %b %Y}.")
    else:
        messages.error(request, "Check the payment details and try again.")
    return redirect(tenant)


# ---- Properties ----------------------------------------------------------

class PropertyList(CompanyRequiredMixin, SearchListMixin, ListView):
    model = Property
    partial_template = "portfolio/_property_rows.html"
    search_fields = ("address_line1", "address_line2", "town", "postcode",
                     "landlord__first_name", "landlord__last_name", "landlord__business_name")
    filter_keys = ("ptype", "landlord")

    def get_queryset(self):
        qs = super().get_queryset().select_related("landlord").annotate(
            active_tenants=Count("tenants", filter=Q(tenants__status=Tenant.Status.ACTIVE))).order_by("address_line1")
        occupancy = self.request.GET.get("occupancy")
        if occupancy == "vacant":
            qs = qs.filter(active_tenants=0)
        elif occupancy == "let":
            qs = qs.filter(active_tenants__gt=0)
        if (ptype := self.request.GET.get("ptype")) in Property.Type.values:
            qs = qs.filter(property_type=ptype)
        if lid := self.request.GET.get("landlord"):
            qs = qs.filter(landlord_id=lid)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx.update({
            "occupancy": self.request.GET.get("occupancy", ""),
            "ptype": self.request.GET.get("ptype", ""),
            "landlord": self.request.GET.get("landlord", ""),
            "ptypes": Property.Type.choices,
            "filter_landlords": Landlord.objects.filter(company=self.request.company).order_by("last_name", "first_name"),
            "filter_count": self.get_filter_count(),
        })
        return ctx


class PropertyDetail(CompanyRequiredMixin, DetailView):
    model = Property

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        p = self.object
        ctx.update(activity_context(p, "property"))
        ctx["current_tenants"] = p.tenants.filter(status=Tenant.Status.ACTIVE)
        ctx["former_tenants"] = p.tenants.filter(status=Tenant.Status.FORMER)
        ctx["jobs"] = p.jobs.select_related("tradesman")[:10]
        return ctx


class PropertyCreate(CompanyRequiredMixin, CompanyFormMixin, CreateView):
    model = Property
    form_class = PropertyForm

    def get_initial(self):
        initial = super().get_initial()
        if landlord := self.request.GET.get("landlord"):
            initial["landlord"] = landlord
        return initial

    def form_valid(self, form):
        messages.success(self.request, "Property added.")
        return super().form_valid(form)


class PropertyUpdate(CompanyRequiredMixin, CompanyFormMixin, UpdateView):
    model = Property
    form_class = PropertyForm

    def form_valid(self, form):
        messages.success(self.request, "Property updated.")
        return super().form_valid(form)


# ---- Landlords -----------------------------------------------------------

class LandlordList(CompanyRequiredMixin, SearchListMixin, ListView):
    model = Landlord
    partial_template = "portfolio/_landlord_rows.html"
    search_fields = ("first_name", "last_name", "business_name", "email", "phone")
    filter_keys = ("portfolio",)

    def get_queryset(self):
        qs = super().get_queryset().annotate(property_count=Count("properties")).order_by("last_name", "first_name")
        portfolio = self.request.GET.get("portfolio")
        if portfolio == "with":
            qs = qs.filter(property_count__gt=0)
        elif portfolio == "without":
            qs = qs.filter(property_count=0)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["portfolio"] = self.request.GET.get("portfolio", "")
        ctx["filter_count"] = self.get_filter_count()
        return ctx


class LandlordDetail(CompanyRequiredMixin, DetailView):
    model = Landlord

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        landlord = self.object
        ctx.update(activity_context(landlord, "landlord"))
        ctx["properties"] = landlord.properties.all()
        ctx["tenants"] = (Tenant.objects.filter(company=landlord.company, property__landlord=landlord,
                                                status=Tenant.Status.ACTIVE).select_related("property"))
        return ctx


class LandlordCreate(CompanyRequiredMixin, CompanyFormMixin, CreateView):
    model = Landlord
    form_class = LandlordForm

    def form_valid(self, form):
        messages.success(self.request, "Landlord added.")
        return super().form_valid(form)


class LandlordUpdate(CompanyRequiredMixin, CompanyFormMixin, UpdateView):
    model = Landlord
    form_class = LandlordForm

    def form_valid(self, form):
        messages.success(self.request, "Landlord updated.")
        return super().form_valid(form)

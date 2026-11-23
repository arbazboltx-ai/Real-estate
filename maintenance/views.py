from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.views.generic import CreateView, DetailView, ListView, UpdateView

from accounts.mixins import CompanyFormMixin, CompanyRequiredMixin
from portfolio.models import Property, Tenant
from portfolio.views import SearchListMixin

from .forms import JobForm, TradesmanForm
from .models import Job, Tradesman


class TradesmanList(CompanyRequiredMixin, SearchListMixin, ListView):
    model = Tradesman
    partial_template = "maintenance/_tradesman_rows.html"
    search_fields = ("name", "business_name", "phone", "email", "areas_covered")

    def get_queryset(self):
        qs = super().get_queryset()
        if trade := self.request.GET.get("trade"):
            qs = qs.filter(trade=trade)
        if self.request.GET.get("available") == "1":
            qs = qs.filter(is_available=True)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        all_trades = Tradesman.objects.filter(company=self.request.company)
        ctx["total_count"] = all_trades.count()
        ctx["available_count"] = all_trades.filter(is_available=True).count()
        ctx["trades"] = Tradesman.Trade.choices
        ctx["trade"] = self.request.GET.get("trade", "")
        ctx["available"] = self.request.GET.get("available", "")
        return ctx


class TradesmanDetail(CompanyRequiredMixin, DetailView):
    model = Tradesman

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["open_jobs"] = self.object.jobs.filter(status__in=Job.OPEN_STATUSES).select_related("property")
        ctx["done_jobs"] = self.object.jobs.filter(status=Job.Status.COMPLETED).select_related("property")[:10]
        return ctx


class TradesmanCreate(CompanyRequiredMixin, CompanyFormMixin, CreateView):
    model = Tradesman
    form_class = TradesmanForm

    def form_valid(self, form):
        messages.success(self.request, "Tradesman added.")
        return super().form_valid(form)


class TradesmanUpdate(CompanyRequiredMixin, CompanyFormMixin, UpdateView):
    model = Tradesman
    form_class = TradesmanForm

    def form_valid(self, form):
        messages.success(self.request, "Tradesman updated.")
        return super().form_valid(form)


class JobList(CompanyRequiredMixin, SearchListMixin, ListView):
    model = Job
    partial_template = "maintenance/_job_rows.html"
    search_fields = ("title", "description", "property__address_line1", "property__postcode",
                     "tradesman__name", "tenant__last_name")
    filter_keys = ("priority", "tradesman", "property", "late")

    def get_queryset(self):
        qs = super().get_queryset().select_related("property", "tradesman", "tenant")
        view = self.request.GET.get("view", "open")
        if view == "open":
            qs = qs.filter(status__in=Job.OPEN_STATUSES)
        elif view == "completed":
            qs = qs.filter(status=Job.Status.COMPLETED)
        if (priority := self.request.GET.get("priority")) in Job.Priority.values:
            qs = qs.filter(priority=priority)
        if tid := self.request.GET.get("tradesman"):
            qs = qs.filter(tradesman_id=tid)
        if pid := self.request.GET.get("property"):
            qs = qs.filter(property_id=pid)
        if self.request.GET.get("late") == "1":
            qs = qs.filter(status__in=Job.OPEN_STATUSES, target_date__lt=timezone.localdate())
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx.update({
            "view": self.request.GET.get("view", "open"),
            "priority": self.request.GET.get("priority", ""),
            "priorities": Job.Priority.choices,
            "tradesman": self.request.GET.get("tradesman", ""),
            "property": self.request.GET.get("property", ""),
            "late": self.request.GET.get("late", ""),
            "filter_tradesmen": Tradesman.objects.filter(company=self.request.company).order_by("name"),
            "filter_properties": Property.objects.filter(company=self.request.company).order_by("address_line1"),
            "filter_count": self.get_filter_count(),
        })
        return ctx


class JobDetail(CompanyRequiredMixin, DetailView):
    model = Job

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["statuses"] = Job.Status.choices
        return ctx


class JobCreate(CompanyRequiredMixin, CompanyFormMixin, CreateView):
    model = Job
    form_class = JobForm

    def get_initial(self):
        initial = super().get_initial()
        if prop := self.request.GET.get("property"):
            initial["property"] = prop
        if tenant_id := self.request.GET.get("tenant"):
            tenant = Tenant.objects.filter(pk=tenant_id, company=self.request.company).first()
            if tenant:
                initial["tenant"] = tenant.pk
                initial["property"] = tenant.property_id
        return initial

    def form_valid(self, form):
        messages.success(self.request, "Maintenance job logged.")
        return super().form_valid(form)


class JobUpdate(CompanyRequiredMixin, CompanyFormMixin, UpdateView):
    model = Job
    form_class = JobForm

    def form_valid(self, form):
        messages.success(self.request, "Job updated.")
        return super().form_valid(form)


@login_required
@require_POST
def set_job_status(request, pk):
    if request.company is None:
        raise Http404
    job = get_object_or_404(Job, pk=pk, company=request.company)
    status = request.POST.get("status")
    if status in Job.Status.values:
        job.status = status
        job.save()
        messages.success(request, f"Job marked {job.get_status_display().lower()}.")
    return redirect(job)

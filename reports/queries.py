"""Report figures for one company. Kept separate from views so they are easy to test.

Every function takes (company, params=None); params is request.GET-like,
so every report can be filtered from the URL.
"""
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db.models import Count, F, Q, Sum
from django.utils import timezone

from activity.models import Document
from maintenance.models import Job, Tradesman
from portfolio.models import Landlord, Property, RentPayment, Tenant


def _today():
    return timezone.localdate()


def _p(params):
    return params or {}


def active_tenants(company):
    return Tenant.objects.filter(company=company, status=Tenant.Status.ACTIVE).select_related(
        "property", "property__landlord")


def scope_by_property(tenants_qs, params):
    """Shared property / landlord filters used by several reports."""
    params = _p(params)
    if pid := params.get("property"):
        tenants_qs = tenants_qs.filter(property_id=pid)
    if lid := params.get("landlord"):
        tenants_qs = tenants_qs.filter(property__landlord_id=lid)
    return tenants_qs


def rent_report(company, params=None):
    today = _today()
    soon = today + timedelta(days=settings.RENT_DUE_SOON_DAYS)
    tenants = active_tenants(company)
    overdue = tenants.filter(next_rent_due_date__lt=today).order_by("next_rent_due_date")
    due_soon = tenants.filter(next_rent_due_date__gte=today, next_rent_due_date__lte=soon).order_by("next_rent_due_date")
    since = today - timedelta(days=90)
    payments = RentPayment.objects.filter(company=company, paid_on__gte=since)
    return {
        "overdue": overdue,
        "due_soon": due_soon,
        "overdue_total": sum((t.rent_amount or 0) for t in overdue),
        "no_due_date": tenants.filter(next_rent_due_date__isnull=True),
        "paid_90": payments.count(),
        "paid_late_90": payments.filter(paid_on__gt=F("due_date")).count(),
        "soon_days": settings.RENT_DUE_SOON_DAYS,
    }


def inspection_report(company, params=None):
    today = _today()
    soon = today + timedelta(days=settings.INSPECTION_DUE_SOON_DAYS)
    tenants = active_tenants(company)
    return {
        "overdue": tenants.filter(next_inspection_date__lt=today).order_by("next_inspection_date"),
        "due_soon": tenants.filter(next_inspection_date__gte=today,
                                   next_inspection_date__lte=soon).order_by("next_inspection_date"),
        "not_set": tenants.filter(next_inspection_date__isnull=True),
        "soon_days": settings.INSPECTION_DUE_SOON_DAYS,
    }


def landlord_report(company, params=None):
    today = _today()
    soon = today + timedelta(days=settings.RENT_DUE_SOON_DAYS)
    active = Q(properties__tenants__status=Tenant.Status.ACTIVE)
    landlords = Landlord.objects.filter(company=company).annotate(
        property_count=Count("properties", distinct=True),
        let_count=Count("properties", filter=active, distinct=True),
        tenant_count=Count("properties__tenants", filter=active, distinct=True),
        overdue_count=Count("properties__tenants", distinct=True,
                            filter=active & Q(properties__tenants__next_rent_due_date__lt=today)),
        due_soon_count=Count("properties__tenants", distinct=True,
                             filter=active & Q(properties__tenants__next_rent_due_date__gte=today,
                                               properties__tenants__next_rent_due_date__lte=soon)),
        open_jobs=Count("properties__jobs", distinct=True,
                        filter=Q(properties__jobs__status__in=Job.OPEN_STATUSES)),
    ).order_by("-overdue_count", "last_name")
    for landlord in landlords:
        landlord.vacant_count = landlord.property_count - landlord.let_count
    return {"landlords": landlords}


def property_report(company, params=None):
    props = Property.objects.filter(company=company).select_related("landlord").annotate(
        active_tenants=Count("tenants", filter=Q(tenants__status=Tenant.Status.ACTIVE)))
    return {"vacant": props.filter(active_tenants=0), "total": props.count(),
            "let": props.filter(active_tenants__gt=0).count()}


def maintenance_report(company, params=None):
    today = _today()
    jobs = Job.objects.filter(company=company)
    open_jobs = jobs.filter(status__in=Job.OPEN_STATUSES)
    by_status = {row["status"]: row["n"] for row in open_jobs.values("status").annotate(n=Count("id"))}
    by_priority = {row["priority"]: row["n"] for row in open_jobs.values("priority").annotate(n=Count("id"))}
    completed = jobs.filter(status=Job.Status.COMPLETED, completed_on__gte=today - timedelta(days=90))
    durations = [(j.completed_on - j.reported_on).days for j in completed.only("completed_on", "reported_on")]
    tradesmen = Tradesman.objects.filter(company=company).annotate(
        open_count=Count("jobs", filter=Q(jobs__status__in=Job.OPEN_STATUSES)),
        done_90=Count("jobs", filter=Q(jobs__status=Job.Status.COMPLETED,
                                       jobs__completed_on__gte=today - timedelta(days=90))),
    ).order_by("-open_count", "name")
    return {
        "open_count": open_jobs.count(),
        "status_rows": [(label, by_status.get(value, 0)) for value, label in Job.Status.choices
                        if value in Job.OPEN_STATUSES],
        "priority_rows": [(label, by_priority.get(value, 0)) for value, label in Job.Priority.choices],
        "late": open_jobs.filter(target_date__lt=today).select_related("property", "tradesman"),
        "unassigned": open_jobs.filter(tradesman__isnull=True).select_related("property"),
        "completed_90": len(durations),
        "avg_days": round(sum(durations) / len(durations), 1) if durations else None,
        "tradesmen": tradesmen,
    }


# ---- Rent roll ------------------------------------------------------------

MONTHLY_FACTOR = {
    Tenant.Frequency.WEEKLY: Decimal("4.333333"),      # 52 / 12
    Tenant.Frequency.FORTNIGHTLY: Decimal("2.166667"), # 26 / 12
    Tenant.Frequency.FOUR_WEEKLY: Decimal("4.333333"), # 13 * 4 / 12
    Tenant.Frequency.MONTHLY: Decimal("1"),
    Tenant.Frequency.QUARTERLY: Decimal("0.333333"),
}
PENCE = Decimal("0.01")


def rent_roll(company, params=None):
    """Every active tenancy with its rent normalised to monthly and annual figures."""
    params = _p(params)
    tenants = scope_by_property(active_tenants(company), params).order_by(
        "property__address_line1", "last_name", "first_name")
    if freq := params.get("frequency"):
        tenants = tenants.filter(rent_frequency=freq)
    rows, total_monthly = [], Decimal("0")
    for t in tenants:
        monthly = ((t.rent_amount or 0) * MONTHLY_FACTOR.get(t.rent_frequency, 1)).quantize(PENCE)
        total_monthly += monthly
        rows.append({"tenant": t, "monthly": monthly, "annual": (monthly * 12).quantize(PENCE)})
    return {
        "rows": rows,
        "total_monthly": total_monthly.quantize(PENCE),
        "total_annual": (total_monthly * 12).quantize(PENCE),
        "frequencies": Tenant.Frequency.choices,
        "frequency": params.get("frequency", ""),
    }


# ---- Arrears aging ---------------------------------------------------------

ARREARS_BUCKETS = [("1–7 days", 1, 7), ("8–30 days", 8, 30), ("31–60 days", 31, 60), ("Over 60 days", 61, None)]


def arrears_aging(company, params=None):
    """Overdue tenants bucketed by how late the rent is."""
    today = _today()
    tenants = scope_by_property(active_tenants(company), params).filter(
        next_rent_due_date__lt=today).order_by("next_rent_due_date")
    buckets = {label: {"label": label, "count": 0, "amount": Decimal("0")} for label, _, _ in ARREARS_BUCKETS}
    rows = []
    for t in tenants:
        days = (today - t.next_rent_due_date).days
        amount = t.rent_amount or Decimal("0")
        for label, lo, hi in ARREARS_BUCKETS:
            if days >= lo and (hi is None or days <= hi):
                buckets[label]["count"] += 1
                buckets[label]["amount"] += amount
                break
        rows.append({"tenant": t, "days": days, "amount": amount})
    return {
        "buckets": list(buckets.values()),
        "rows": rows,
        "total_amount": sum((r["amount"] for r in rows), Decimal("0")),
    }


# ---- Rent collection --------------------------------------------------------


def rent_collection(company, params=None):
    """Payments received in a date range: totals, lateness and breakdown by method."""
    params = _p(params)
    today = _today()
    try:
        date_from = params.get("from") or (today - timedelta(days=90)).isoformat()
        date_to = params.get("to") or today.isoformat()
        payments = RentPayment.objects.filter(company=company, paid_on__gte=date_from, paid_on__lte=date_to)
    except Exception:  # noqa: BLE001 - malformed dates fall back to the default window
        date_from, date_to = (today - timedelta(days=90)).isoformat(), today.isoformat()
        payments = RentPayment.objects.filter(company=company, paid_on__gte=date_from, paid_on__lte=date_to)
    if params.get("method") in RentPayment.Method.values:
        payments = payments.filter(method=params["method"])
    if pid := params.get("property"):
        payments = payments.filter(tenant__property_id=pid)
    payments = payments.select_related("tenant", "tenant__property")
    total = payments.aggregate(s=Sum("amount"))["s"] or Decimal("0")
    late = payments.filter(paid_on__gt=F("due_date")).count()
    by_method = list(payments.values("method").annotate(n=Count("id"), total=Sum("amount")).order_by("-total"))
    count = payments.count()
    return {
        "payments": payments.order_by("-paid_on")[:25],
        "count": count,
        "total": total,
        "late": late,
        "late_pct": round(100 * late / count) if count else 0,
        "by_method": by_method,
        "methods": RentPayment.Method.choices,
        "method": params.get("method", ""),
        "date_from": date_from,
        "date_to": date_to,
    }


# ---- Document expiry ---------------------------------------------------------


def document_expiry(company, params=None):
    """ID, right-to-rent and certificate documents expiring soon (or already expired)."""
    params = _p(params)
    today = _today()
    try:
        days = int(params.get("days", 60))
    except (TypeError, ValueError):
        days = 60
    days = days if days in (30, 60, 90, 180) else 60
    docs = Document.objects.filter(company=company, expiry_date__isnull=False,
                                   expiry_date__lte=today + timedelta(days=days))
    if cat := params.get("category"):
        docs = docs.filter(category=cat)
    docs = docs.select_related("content_type").order_by("expiry_date")
    rows = []
    for d in docs:
        subject = d.subject  # GenericForeignKey; may be None if the record was deleted
        rows.append({
            "doc": d,
            "subject": subject,
            "subject_url": subject.get_absolute_url() if subject is not None else "",
            "expired": d.expiry_date < today,
            "in_days": (d.expiry_date - today).days,
        })
    return {
        "rows": rows,
        "expired_count": sum(1 for r in rows if r["expired"]),
        "days": days,
        "categories": Document.Category.choices,
        "category": params.get("category", ""),
    }

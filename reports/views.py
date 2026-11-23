from django.shortcuts import redirect, render

from accounts.decorators import company_required
from maintenance.models import Job, Tradesman
from portfolio.models import Landlord, Property

from . import queries

SECTIONS = {
    "rent": ("Rent due", "Rent", queries.rent_report),
    "rent_roll": ("Rent roll", "Rent", queries.rent_roll),
    "arrears": ("Arrears aging", "Rent", queries.arrears_aging),
    "collection": ("Rent collection", "Rent", queries.rent_collection),
    "inspections": ("Inspections", "Compliance", queries.inspection_report),
    "documents": ("Document expiry", "Compliance", queries.document_expiry),
    "landlords": ("Landlords", "Portfolio", queries.landlord_report),
    "properties": ("Properties", "Portfolio", queries.property_report),
    "maintenance": ("Maintenance", "Maintenance", queries.maintenance_report),
}

GROUP_ORDER = ["Rent", "Compliance", "Portfolio", "Maintenance"]


@company_required
def dashboard(request):
    c = request.company
    rent = queries.rent_report(c)
    inspections = queries.inspection_report(c)
    props = queries.property_report(c)
    trades = Tradesman.objects.filter(company=c)
    return render(request, "reports/dashboard.html", {
        "rent": rent,
        "inspections": inspections,
        "props": props,
        "open_jobs": Job.objects.filter(company=c, status__in=Job.OPEN_STATUSES).count(),
        "urgent_jobs": Job.objects.filter(company=c, status__in=Job.OPEN_STATUSES,
                                          priority=Job.Priority.URGENT).select_related("property")[:5],
        "trades_available": trades.filter(is_available=True).count(),
        "trades_total": trades.count(),
    })


@company_required
def index(request):
    """Catalog of every report, grouped."""
    groups = []
    for name in GROUP_ORDER:
        entries = [(key, title) for key, (title, group, _fn) in SECTIONS.items() if group == name]
        if entries:
            groups.append((name, entries))
    return render(request, "reports/index.html", {"groups": groups})


@company_required
def report(request, section="rent"):
    if section not in SECTIONS:
        return redirect("reports:index")
    title, group, fn = SECTIONS[section]
    ctx = fn(request.company, request.GET)
    c = request.company
    ctx.update({
        "section": section,
        "title": title,
        "sections": SECTIONS,
        # Shared filter dropdowns (used by the reports that have them)
        "filter_properties": Property.objects.filter(company=c).order_by("address_line1"),
        "filter_landlords": Landlord.objects.filter(company=c).order_by("last_name", "first_name"),
        "current_property": request.GET.get("property", ""),
        "current_landlord": request.GET.get("landlord", ""),
    })
    return render(request, f"reports/{section}.html", ctx)

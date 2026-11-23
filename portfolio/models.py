import builtins  # Tenant and Job have a field named "property", which hides the builtin in the class body.
from datetime import timedelta

from django.conf import settings
from django.db import models, transaction
from django.urls import reverse
from django.utils import timezone

from accounts.models import CompanyScopedModel

from .dates import advance


class DueStatus(models.TextChoices):
    OVERDUE = "overdue", "Overdue"
    DUE_SOON = "due_soon", "Due soon"
    OK = "ok", "On track"
    NONE = "none", "Not set"


def due_status(due_date, soon_days):
    if not due_date:
        return DueStatus.NONE
    today = timezone.localdate()
    if due_date < today:
        return DueStatus.OVERDUE
    if due_date <= today + timedelta(days=soon_days):
        return DueStatus.DUE_SOON
    return DueStatus.OK


class Landlord(CompanyScopedModel):
    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100, blank=True)
    business_name = models.CharField(max_length=200, blank=True, help_text="If the landlord is a company")
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=50, blank=True)
    address = models.TextField(blank=True)
    other_details = models.TextField(blank=True)

    class Meta:
        ordering = ["last_name", "first_name"]

    def __str__(self):
        return self.full_name

    @property
    def full_name(self):
        name = f"{self.first_name} {self.last_name}".strip()
        return f"{name} ({self.business_name})" if self.business_name else name

    def get_absolute_url(self):
        return reverse("portfolio:landlord_detail", args=[self.pk])


class Property(CompanyScopedModel):
    class Type(models.TextChoices):
        HOUSE = "house", "House"
        FLAT = "flat", "Flat"
        ROOM = "room", "Room (HMO)"
        COMMERCIAL = "commercial", "Commercial"
        OTHER = "other", "Other"

    landlord = models.ForeignKey(Landlord, on_delete=models.PROTECT, related_name="properties")
    address_line1 = models.CharField("Address line 1", max_length=200)
    address_line2 = models.CharField("Address line 2", max_length=200, blank=True)
    town = models.CharField(max_length=100)
    postcode = models.CharField(max_length=12)
    property_type = models.CharField(max_length=20, choices=Type.choices, default=Type.HOUSE)
    bedrooms = models.PositiveSmallIntegerField(null=True, blank=True)
    rent_price = models.DecimalField("Monthly rent price", max_digits=10, decimal_places=2, null=True, blank=True)
    details = models.TextField(blank=True, help_text="Features, access info, appliances, keys")

    class Meta:
        ordering = ["address_line1"]
        verbose_name_plural = "properties"

    def __str__(self):
        return f"{self.address_line1}, {self.postcode}"

    @property
    def full_address(self):
        parts = [self.address_line1, self.address_line2, self.town, self.postcode]
        return ", ".join(p for p in parts if p)

    @property
    def current_tenants(self):
        return self.tenants.filter(status=Tenant.Status.ACTIVE)

    @property
    def is_occupied(self):
        return self.current_tenants.exists()

    def get_absolute_url(self):
        return reverse("portfolio:property_detail", args=[self.pk])


class Tenant(CompanyScopedModel):
    class Status(models.TextChoices):
        ACTIVE = "active", "Current"
        FORMER = "former", "Former"

    class Frequency(models.TextChoices):
        WEEKLY = "weekly", "Weekly"
        FORTNIGHTLY = "fortnightly", "Fortnightly"
        FOUR_WEEKLY = "four_weekly", "Every 4 weeks"
        MONTHLY = "monthly", "Monthly"
        QUARTERLY = "quarterly", "Quarterly"

    first_name = models.CharField(max_length=100)
    last_name = models.CharField(max_length=100)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=50, blank=True)
    property = models.ForeignKey(Property, on_delete=models.SET_NULL, null=True, blank=True, related_name="tenants")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    check_in_date = models.DateField(null=True, blank=True)
    check_out_date = models.DateField(null=True, blank=True)
    rent_amount = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    rent_frequency = models.CharField(max_length=20, choices=Frequency.choices, default=Frequency.MONTHLY)
    next_rent_due_date = models.DateField(null=True, blank=True)
    # Day of month rent falls on, so monthly dates don't drift after short months.
    rent_day = models.PositiveSmallIntegerField(null=True, blank=True, editable=False)
    next_inspection_date = models.DateField(null=True, blank=True)
    emergency_contact = models.CharField(max_length=200, blank=True)
    other_details = models.TextField(blank=True)

    class Meta:
        ordering = ["last_name", "first_name"]

    def __str__(self):
        return self.full_name

    @builtins.property
    def full_name(self):
        return f"{self.first_name} {self.last_name}"

    @builtins.property
    def landlord(self):
        return self.property.landlord if self.property else None

    @builtins.property
    def rent_status(self):
        if self.status != self.Status.ACTIVE:
            return DueStatus.NONE
        return due_status(self.next_rent_due_date, settings.RENT_DUE_SOON_DAYS)

    @builtins.property
    def inspection_status(self):
        if self.status != self.Status.ACTIVE:
            return DueStatus.NONE
        return due_status(self.next_inspection_date, settings.INSPECTION_DUE_SOON_DAYS)

    @builtins.property
    def days_overdue(self):
        if self.rent_status != DueStatus.OVERDUE:
            return 0
        return (timezone.localdate() - self.next_rent_due_date).days

    def save(self, *args, **kwargs):
        if self.next_rent_due_date and not self.rent_day:
            self.rent_day = self.next_rent_due_date.day
        super().save(*args, **kwargs)

    @transaction.atomic
    def record_rent_paid(self, *, paid_on, amount=None, method="", reference="", user=None):
        """Records rent for the current due date as paid and moves the due date on."""
        if not self.next_rent_due_date:
            raise ValueError("Set the next rent due date before recording a payment.")
        payment = RentPayment.objects.create(
            company=self.company,
            tenant=self,
            due_date=self.next_rent_due_date,
            amount=amount if amount is not None else (self.rent_amount or 0),
            paid_on=paid_on,
            method=method,
            reference=reference,
            recorded_by=user,
        )
        self.next_rent_due_date = advance(self.next_rent_due_date, self.rent_frequency, self.rent_day)
        self.save(update_fields=["next_rent_due_date", "updated_at"])
        return payment

    def get_absolute_url(self):
        return reverse("portfolio:tenant_detail", args=[self.pk])


class RentPayment(CompanyScopedModel):
    """A record that rent for one due date was received. Not an accounting ledger."""

    class Method(models.TextChoices):
        BANK = "bank", "Bank transfer"
        STANDING_ORDER = "standing_order", "Standing order"
        CARD = "card", "Card"
        CASH = "cash", "Cash"
        OTHER = "other", "Other"

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="rent_payments")
    due_date = models.DateField()
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    paid_on = models.DateField()
    method = models.CharField(max_length=20, choices=Method.choices, blank=True)
    reference = models.CharField(max_length=100, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)

    class Meta:
        ordering = ["-due_date"]

    @builtins.property
    def was_late(self):
        return self.paid_on > self.due_date

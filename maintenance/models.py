import builtins  # Tenant and Job have a field named "property", which hides the builtin in the class body.
from django.db import models
from django.urls import reverse
from django.utils import timezone

from accounts.models import CompanyScopedModel
from portfolio.models import Property, Tenant


class Tradesman(CompanyScopedModel):
    class Trade(models.TextChoices):
        PLUMBER = "plumber", "Plumber"
        ELECTRICIAN = "electrician", "Electrician"
        GAS = "gas", "Gas engineer"
        BUILDER = "builder", "Builder"
        CARPENTER = "carpenter", "Carpenter"
        DECORATOR = "decorator", "Decorator"
        ROOFER = "roofer", "Roofer"
        LOCKSMITH = "locksmith", "Locksmith"
        CLEANER = "cleaner", "Cleaner"
        HANDYMAN = "handyman", "Handyman"
        OTHER = "other", "Other"

    name = models.CharField(max_length=200)
    business_name = models.CharField(max_length=200, blank=True)
    trade = models.CharField(max_length=20, choices=Trade.choices)
    phone = models.CharField(max_length=50, blank=True)
    email = models.EmailField(blank=True)
    areas_covered = models.CharField(max_length=200, blank=True, help_text="Towns or postcodes")
    is_available = models.BooleanField("Available for new jobs", default=True)
    other_details = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "tradesmen"

    def __str__(self):
        return f"{self.name} ({self.get_trade_display()})"

    @property
    def open_jobs(self):
        return self.jobs.filter(status__in=Job.OPEN_STATUSES)

    def get_absolute_url(self):
        return reverse("maintenance:tradesman_detail", args=[self.pk])


class Job(CompanyScopedModel):
    class Status(models.TextChoices):
        REPORTED = "reported", "Reported"
        ASSIGNED = "assigned", "Assigned"
        IN_PROGRESS = "in_progress", "In progress"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    class Priority(models.TextChoices):
        URGENT = "urgent", "Urgent"
        HIGH = "high", "High"
        NORMAL = "normal", "Normal"
        LOW = "low", "Low"

    OPEN_STATUSES = [Status.REPORTED, Status.ASSIGNED, Status.IN_PROGRESS]

    property = models.ForeignKey(Property, on_delete=models.CASCADE, related_name="jobs")
    tenant = models.ForeignKey(Tenant, on_delete=models.SET_NULL, null=True, blank=True, related_name="jobs",
                               help_text="Who reported it, if a tenant")
    title = models.CharField(max_length=200)
    description = models.TextField(blank=True)
    priority = models.CharField(max_length=10, choices=Priority.choices, default=Priority.NORMAL)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.REPORTED)
    tradesman = models.ForeignKey(Tradesman, on_delete=models.SET_NULL, null=True, blank=True, related_name="jobs")
    reported_on = models.DateField(default=timezone.localdate)
    target_date = models.DateField("Fix by", null=True, blank=True)
    completed_on = models.DateField(null=True, blank=True)
    resolution = models.TextField("What was done", blank=True)

    class Meta:
        ordering = ["-reported_on", "-created_at"]

    def __str__(self):
        return self.title

    @builtins.property
    def is_open(self):
        return self.status in self.OPEN_STATUSES

    @builtins.property
    def is_late(self):
        return self.is_open and self.target_date and self.target_date < timezone.localdate()

    def save(self, *args, **kwargs):
        if self.status == self.Status.COMPLETED and not self.completed_on:
            self.completed_on = timezone.localdate()
        if self.status != self.Status.COMPLETED:
            self.completed_on = None
        if self.tradesman_id and self.status == self.Status.REPORTED:
            self.status = self.Status.ASSIGNED
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("maintenance:job_detail", args=[self.pk])

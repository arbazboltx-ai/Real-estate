"""Notes, documents and communications that can be attached to a tenant, landlord or property."""
from pathlib import Path

from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType
from django.db import models
from django.utils import timezone

from accounts.models import CompanyScopedModel


class AttachedRecord(CompanyScopedModel):
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE, related_name="+")
    object_id = models.PositiveBigIntegerField()
    subject = GenericForeignKey("content_type", "object_id")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")

    class Meta:
        abstract = True
        indexes = [models.Index(fields=["content_type", "object_id"])]

    @classmethod
    def for_object(cls, obj):
        return cls.objects.filter(
            company=obj.company,
            content_type=ContentType.objects.get_for_model(obj),
            object_id=obj.pk,
        )


class Note(AttachedRecord):
    body = models.TextField()

    class Meta(AttachedRecord.Meta):
        ordering = ["-created_at"]


class Communication(AttachedRecord):
    class Channel(models.TextChoices):
        CALL = "call", "Phone call"
        EMAIL = "email", "Email"
        SMS = "sms", "Text message"
        WHATSAPP = "whatsapp", "WhatsApp"
        LETTER = "letter", "Letter"
        IN_PERSON = "in_person", "In person"

    class Direction(models.TextChoices):
        INBOUND = "in", "Received"
        OUTBOUND = "out", "Sent"

    channel = models.CharField(max_length=20, choices=Channel.choices)
    direction = models.CharField(max_length=3, choices=Direction.choices)
    subject_line = models.CharField("Subject", max_length=200, blank=True)
    summary = models.TextField(help_text="What was said, or paste the message")
    occurred_at = models.DateTimeField(default=timezone.now)

    class Meta(AttachedRecord.Meta):
        ordering = ["-occurred_at"]


def document_path(instance, filename):
    return f"company_{instance.company_id}/{instance.content_type.model}_{instance.object_id}/{filename}"


class Document(AttachedRecord):
    class Category(models.TextChoices):
        ID = "id", "ID / passport"
        RIGHT_TO_RENT = "right_to_rent", "Right to rent"
        REFERENCE = "reference", "Reference"
        AGREEMENT = "agreement", "Tenancy agreement"
        INVENTORY = "inventory", "Inventory / check-in"
        CERTIFICATE = "certificate", "Certificate"
        OTHER = "other", "Other"

    title = models.CharField(max_length=200)
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.OTHER)
    file = models.FileField(upload_to=document_path)
    expiry_date = models.DateField(null=True, blank=True, help_text="For ID, right to rent or certificates")

    class Meta(AttachedRecord.Meta):
        ordering = ["-created_at"]

    @property
    def filename(self):
        return Path(self.file.name).name

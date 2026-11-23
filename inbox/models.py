"""Connected mailboxes and AI-processed inbound email, per company."""
import base64
import hashlib

from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone

from accounts.models import CompanyScopedModel
from portfolio.models import Tenant


def _fernet():
    from cryptography.fernet import Fernet
    key = base64.urlsafe_b64encode(hashlib.sha256(settings.SECRET_KEY.encode()).digest())
    return Fernet(key)


def encrypt_secret(value):
    return _fernet().encrypt(value.encode()).decode() if value else ""


def decrypt_secret(value):
    if not value:
        return ""
    try:
        return _fernet().decrypt(value.encode()).decode()
    except Exception:  # noqa: BLE001 - wrong key / corrupted value
        return ""


class AIProfile(CompanyScopedModel):
    """What the AI knows about one company: its prompts and standing context."""

    business_context = models.TextField(
        blank=True,
        help_text="Facts the AI should always know: who you are, office hours, how you work, tone of voice")
    classify_instructions = models.TextField(
        "Email sorting rules", blank=True,
        help_text="Extra rules for how incoming email is categorised, e.g. 'emails about keys are repairs'")
    reply_instructions = models.TextField(
        "Reply writing rules", blank=True,
        help_text="Extra rules for replies, e.g. 'never quote prices; always offer a callback'")

    class Meta:
        constraints = [models.UniqueConstraint(fields=["company"], name="uniq_ai_profile_company")]

    def __str__(self):
        return f"AI profile for {self.company}"


def knowledge_path(instance, filename):
    return f"knowledge/company_{instance.company_id}/{filename}"


class KnowledgeDoc(CompanyScopedModel):
    """A document uploaded to teach the AI (policies, FAQs, procedures)."""

    title = models.CharField(max_length=200)
    file = models.FileField(upload_to=knowledge_path)
    text = models.TextField(blank=True)
    chunk_count = models.PositiveIntegerField(default=0)
    embedded = models.BooleanField(default=False)
    error = models.TextField(blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title


class KnowledgeChunk(models.Model):
    """One slice of a knowledge document, optionally with its embedding vector."""

    doc = models.ForeignKey(KnowledgeDoc, on_delete=models.CASCADE, related_name="chunks")
    position = models.PositiveIntegerField()
    text = models.TextField()
    embedding = models.JSONField(null=True, blank=True)

    class Meta:
        ordering = ["doc", "position"]


class Mailbox(CompanyScopedModel):
    """One email account a company sends from and receives into."""

    class Mode(models.TextChoices):
        DRAFT = "draft", "AI drafts, staff approve before sending"
        AUTO = "auto", "AI replies automatically (except spam)"

    email_address = models.EmailField()
    smtp_host = models.CharField(max_length=200)
    smtp_port = models.PositiveIntegerField(default=587)
    smtp_username = models.CharField(max_length=200, blank=True)
    smtp_password_enc = models.TextField(blank=True)
    smtp_use_tls = models.BooleanField(default=True)
    imap_host = models.CharField(max_length=200)
    imap_port = models.PositiveIntegerField(default=993)
    imap_username = models.CharField(max_length=200, blank=True)
    imap_password_enc = models.TextField(blank=True)
    imap_use_ssl = models.BooleanField(default=True)
    mode = models.CharField(max_length=10, choices=Mode.choices, default=Mode.DRAFT)
    signature = models.TextField(blank=True, help_text="Sign-off added to AI replies")
    is_active = models.BooleanField(default=True)
    last_polled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name_plural = "mailboxes"

    def __str__(self):
        return self.email_address

    def set_smtp_password(self, raw):
        self.smtp_password_enc = encrypt_secret(raw)

    def get_smtp_password(self):
        return decrypt_secret(self.smtp_password_enc)

    def set_imap_password(self, raw):
        self.imap_password_enc = encrypt_secret(raw)

    def get_imap_password(self):
        return decrypt_secret(self.imap_password_enc)

    def username_or_email_smtp(self):
        return self.smtp_username or self.email_address

    def username_or_email_imap(self):
        return self.imap_username or self.email_address


class InboundEmail(CompanyScopedModel):
    """One received email and the AI's work on it."""

    class Category(models.TextChoices):
        REPAIR = "repair", "Repair / maintenance"
        RENT = "rent", "Rent / payment"
        GENERAL = "general", "General enquiry"
        SPAM = "spam", "Spam / newsletter"
        OTHER = "other", "Other"

    class Urgency(models.TextChoices):
        LOW = "low", "Low"
        NORMAL = "normal", "Normal"
        HIGH = "high", "High"

    class Status(models.TextChoices):
        NEW = "new", "New"
        AWAITING = "awaiting", "Draft ready"
        SENT = "sent", "Reply sent"
        IGNORED = "ignored", "Ignored"
        ERROR = "error", "Error"

    mailbox = models.ForeignKey(Mailbox, on_delete=models.CASCADE, related_name="emails")
    message_id = models.CharField(max_length=300)
    from_addr = models.EmailField()
    from_name = models.CharField(max_length=200, blank=True)
    subject = models.CharField(max_length=300, blank=True)
    body = models.TextField(blank=True)
    received_at = models.DateTimeField(default=timezone.now)

    category = models.CharField(max_length=20, choices=Category.choices, default=Category.GENERAL)
    urgency = models.CharField(max_length=10, choices=Urgency.choices, default=Urgency.NORMAL)
    ai_summary = models.TextField(blank=True)
    ai_used = models.BooleanField(default=False, help_text="True if an LLM produced the classification")
    tenant = models.ForeignKey(Tenant, on_delete=models.SET_NULL, null=True, blank=True, related_name="inbound_emails")
    job = models.ForeignKey("maintenance.Job", on_delete=models.SET_NULL, null=True, blank=True,
                            related_name="inbound_emails")

    draft_reply = models.TextField(blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.NEW)
    error = models.TextField(blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-received_at"]
        constraints = [models.UniqueConstraint(fields=["mailbox", "message_id"], name="uniq_inbound_message")]
        indexes = [models.Index(fields=["company", "status"])]

    def __str__(self):
        return f"{self.subject or '(no subject)'} — {self.from_addr}"

    def get_absolute_url(self):
        return reverse("inbox:detail", args=[self.pk])

    @property
    def display_from(self):
        return f"{self.from_name} <{self.from_addr}>" if self.from_name else self.from_addr

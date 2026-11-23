from django.contrib import admin

from .models import AIProfile, InboundEmail, KnowledgeDoc, Mailbox


@admin.register(Mailbox)
class MailboxAdmin(admin.ModelAdmin):
    list_display = ("email_address", "company", "mode", "is_active", "last_polled_at")
    list_filter = ("company", "is_active")
    exclude = ("smtp_password_enc", "imap_password_enc")


@admin.register(AIProfile)
class AIProfileAdmin(admin.ModelAdmin):
    list_display = ("company", "updated_at")


@admin.register(KnowledgeDoc)
class KnowledgeDocAdmin(admin.ModelAdmin):
    list_display = ("title", "company", "chunk_count", "embedded", "created_at")
    list_filter = ("company", "embedded")


@admin.register(InboundEmail)
class InboundEmailAdmin(admin.ModelAdmin):
    list_display = ("subject", "from_addr", "category", "status", "company", "received_at")
    list_filter = ("company", "status", "category")

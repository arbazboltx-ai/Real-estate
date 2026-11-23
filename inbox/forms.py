from pathlib import Path

from django import forms

from .models import AIProfile, InboundEmail, Mailbox
from .rag import ALLOWED_EXTENSIONS, MAX_UPLOAD_MB


class MailboxForm(forms.ModelForm):
    smtp_password = forms.CharField(required=False, widget=forms.PasswordInput(render_value=False),
                                    help_text="Leave blank to keep the current one")
    imap_password = forms.CharField(required=False, widget=forms.PasswordInput(render_value=False),
                                    help_text="Leave blank to keep the current one")

    class Meta:
        model = Mailbox
        fields = ("email_address", "smtp_host", "smtp_port", "smtp_username", "smtp_use_tls",
                  "imap_host", "imap_port", "imap_username", "imap_use_ssl", "mode", "signature",
                  "smtp_password", "imap_password")
        widgets = {"signature": forms.Textarea(attrs={"rows": 3})}

    def save(self, commit=True):
        instance = super().save(commit=False)
        if raw := self.cleaned_data.get("smtp_password"):
            instance.set_smtp_password(raw)
        if raw := self.cleaned_data.get("imap_password"):
            instance.set_imap_password(raw)
        if commit:
            instance.save()
        return instance


class AIProfileForm(forms.ModelForm):
    class Meta:
        model = AIProfile
        fields = ("business_context", "classify_instructions", "reply_instructions")
        widgets = {name: forms.Textarea(attrs={"rows": 5}) for name in
                   ("business_context", "classify_instructions", "reply_instructions")}


class KnowledgeUploadForm(forms.Form):
    title = forms.CharField(max_length=200, label="Document title")
    file = forms.FileField(label="File (PDF, Word or text)")

    def clean_file(self):
        f = self.cleaned_data["file"]
        if Path(f.name).suffix.lower() not in ALLOWED_EXTENSIONS:
            raise forms.ValidationError("Upload a PDF, Word (.docx) or text file.")
        if f.size > MAX_UPLOAD_MB * 1024 * 1024:
            raise forms.ValidationError(f"Files must be under {MAX_UPLOAD_MB} MB.")
        return f


class DraftReplyForm(forms.ModelForm):
    class Meta:
        model = InboundEmail
        fields = ("draft_reply",)
        widgets = {"draft_reply": forms.Textarea(attrs={"rows": 8})}
        labels = {"draft_reply": "Reply"}

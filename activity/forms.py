from django import forms

from .models import Communication, Document, Note

MAX_UPLOAD_MB = 15


class NoteForm(forms.ModelForm):
    class Meta:
        model = Note
        fields = ("body",)
        widgets = {"body": forms.Textarea(attrs={"rows": 3, "placeholder": "Add a note"})}
        labels = {"body": "Note"}


class CommunicationForm(forms.ModelForm):
    class Meta:
        model = Communication
        fields = ("channel", "direction", "occurred_at", "subject_line", "summary")
        widgets = {
            "occurred_at": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
            "summary": forms.Textarea(attrs={"rows": 4}),
        }
        labels = {"occurred_at": "When"}


class DocumentForm(forms.ModelForm):
    class Meta:
        model = Document
        fields = ("title", "category", "file", "expiry_date")
        widgets = {"expiry_date": forms.DateInput(attrs={"type": "date"})}

    def clean_file(self):
        f = self.cleaned_data["file"]
        if f and f.size > MAX_UPLOAD_MB * 1024 * 1024:
            raise forms.ValidationError(f"Files must be under {MAX_UPLOAD_MB} MB.")
        return f

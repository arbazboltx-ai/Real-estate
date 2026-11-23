from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.contenttypes.models import ContentType
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST

from portfolio.models import Landlord, Property, Tenant

from .forms import CommunicationForm, DocumentForm, NoteForm
from .models import Document

SUBJECTS = {"tenant": Tenant, "landlord": Landlord, "property": Property}
FORMS = {"note": NoteForm, "communication": CommunicationForm, "document": DocumentForm}
ADDED = {"note": "Note added.", "communication": "Communication logged.", "document": "Document uploaded."}


def _subject(request, kind, pk):
    if request.company is None or kind not in SUBJECTS:
        raise Http404
    return get_object_or_404(SUBJECTS[kind], pk=pk, company=request.company)


@login_required
@require_POST
def add(request, kind, pk, record):
    if record not in FORMS:
        raise Http404
    subject = _subject(request, kind, pk)
    form = FORMS[record](request.POST, request.FILES)
    if form.is_valid():
        item = form.save(commit=False)
        item.company = request.company
        item.content_type = ContentType.objects.get_for_model(subject)
        item.object_id = subject.pk
        item.created_by = request.user
        item.save()
        messages.success(request, ADDED[record])
    else:
        errors = "; ".join(f"{f}: {', '.join(e)}" for f, e in form.errors.items())
        messages.error(request, f"Couldn't save: {errors}")
    return redirect(f"{subject.get_absolute_url()}#activity")


@login_required
def download(request, pk):
    """Documents are only served to members of the company that owns them."""
    if request.company is None:
        raise Http404
    doc = get_object_or_404(Document, pk=pk, company=request.company)
    return FileResponse(doc.file.open("rb"), as_attachment=True, filename=doc.filename)

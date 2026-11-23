from .forms import CommunicationForm, DocumentForm, NoteForm
from .models import Communication, Document, Note


def timeline_for(obj):
    """Notes, communications and documents for one record, newest first."""
    items = []
    for n in Note.for_object(obj).select_related("created_by"):
        items.append({"kind": "note", "when": n.created_at, "obj": n})
    for c in Communication.for_object(obj).select_related("created_by"):
        items.append({"kind": "communication", "when": c.occurred_at, "obj": c})
    for d in Document.for_object(obj).select_related("created_by"):
        items.append({"kind": "document", "when": d.created_at, "obj": d})
    items.sort(key=lambda i: i["when"], reverse=True)
    return items


def activity_context(obj, kind):
    """Template context for the notes / documents / communications panel."""
    return {
        "subject_kind": kind,
        "subject_obj": obj,
        "timeline": timeline_for(obj),
        "documents": Document.for_object(obj),
        "note_form": NoteForm(),
        "communication_form": CommunicationForm(),
        "document_form": DocumentForm(),
    }

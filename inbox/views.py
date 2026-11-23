from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.views.generic import DetailView, ListView

from accounts.mixins import CompanyRequiredMixin
from accounts.decorators import company_required
from activity.models import Communication
from django.contrib.contenttypes.models import ContentType

from . import mail
from .agent import process_inbound
from .forms import AIProfileForm, DraftReplyForm, KnowledgeUploadForm, MailboxForm
from .models import AIProfile, InboundEmail, KnowledgeDoc, Mailbox


def _mailbox(request):
    return Mailbox.objects.filter(company=request.company).first()


class InboxList(CompanyRequiredMixin, ListView):
    model = InboundEmail
    paginate_by = 25
    template_name = "inbox/inbox_list.html"

    def get_queryset(self):
        qs = super().get_queryset().select_related("tenant", "job")
        if (status := self.request.GET.get("status")) in InboundEmail.Status.values:
            qs = qs.filter(status=status)
        if (category := self.request.GET.get("category")) in InboundEmail.Category.values:
            qs = qs.filter(category=category)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["mailbox"] = _mailbox(self.request)
        ctx["status"] = self.request.GET.get("status", "")
        ctx["category"] = self.request.GET.get("category", "")
        ctx["statuses"] = InboundEmail.Status.choices
        ctx["categories"] = InboundEmail.Category.choices
        base = InboundEmail.objects.filter(company=self.request.company)
        ctx["awaiting_count"] = base.filter(status=InboundEmail.Status.AWAITING).count()
        return ctx


class EmailDetail(CompanyRequiredMixin, DetailView):
    model = InboundEmail
    template_name = "inbox/email_detail.html"

    def get_queryset(self):
        return super().get_queryset().select_related("tenant", "tenant__property", "job")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["draft_form"] = DraftReplyForm(instance=self.object)
        return ctx


@company_required
def mailbox_settings(request):
    mailbox = _mailbox(request)
    form = MailboxForm(request.POST or None, instance=mailbox)
    if request.method == "POST" and form.is_valid():
        mb = form.save(commit=False)
        mb.company = request.company
        mb.save()
        messages.success(request, "Mailbox saved.")
        return redirect("inbox:settings")
    return render(request, "inbox/mailbox_form.html", {"form": form, "mailbox": mailbox})


@company_required
@require_POST
def test_connection(request):
    mailbox = _mailbox(request)
    if mailbox is None:
        raise Http404
    smtp_ok, smtp_msg = mail.test_smtp(mailbox)
    imap_ok, imap_msg = mail.test_imap(mailbox)
    (messages.success if smtp_ok and imap_ok else messages.error)(request, f"{smtp_msg} · {imap_msg}")
    return redirect("inbox:settings")


@company_required
def teach(request):
    """Edit the company's AI prompts and manage its knowledge documents."""
    profile, _created = AIProfile.objects.get_or_create(company=request.company)
    if request.method == "POST":
        form = AIProfileForm(request.POST, instance=profile)
        if form.is_valid():
            form.save()
            messages.success(request, "AI instructions saved. New emails will follow them.")
            return redirect("inbox:teach")
    else:
        form = AIProfileForm(instance=profile)
    return render(request, "inbox/teach.html", {
        "form": form,
        "docs": KnowledgeDoc.objects.filter(company=request.company),
        "upload_form": KnowledgeUploadForm(),
    })


@company_required
@require_POST
def upload_doc(request):
    form = KnowledgeUploadForm(request.POST, request.FILES)
    if form.is_valid():
        from .rag import index_document
        doc = KnowledgeDoc.objects.create(
            company=request.company, title=form.cleaned_data["title"],
            file=form.cleaned_data["file"])
        index_document(doc)
        if doc.error:
            messages.warning(request, f"Uploaded, but {doc.error}")
        else:
            how = "with AI search" if doc.embedded else "with keyword search"
            messages.success(request, f"\"{doc.title}\" taught to the AI ({doc.chunk_count} sections, {how}).")
    else:
        messages.error(request, " ".join(e for errs in form.errors.values() for e in errs))
    return redirect("inbox:teach")


@company_required
@require_POST
def delete_doc(request, pk):
    doc = get_object_or_404(KnowledgeDoc, pk=pk, company=request.company)
    doc.file.delete(save=False)
    doc.delete()
    messages.success(request, f"\"{doc.title}\" removed from the AI's knowledge.")
    return redirect("inbox:teach")


@company_required
@require_POST
def poll_now(request):
    mailbox = _mailbox(request)
    if mailbox is None:
        raise Http404
    try:
        fetched = mail.fetch_unseen(mailbox)
    except Exception as e:  # noqa: BLE001
        messages.error(request, f"Couldn't check mail: {e}")
        return redirect("inbox:list")
    created = 0
    for raw in fetched:
        _item, was_created = InboundEmail.objects.get_or_create(
            company=request.company, mailbox=mailbox, message_id=raw["message_id"],
            defaults={**raw, "received_at": raw["received_at"] or timezone.now()})
        if was_created:
            created += 1
            process_inbound(_item)
    mailbox.last_polled_at = timezone.now()
    mailbox.save(update_fields=["last_polled_at"])
    messages.success(request, f"Checked {mailbox.email_address}: {created} new email{'s' if created != 1 else ''}.")
    return redirect("inbox:list")


@company_required
@require_POST
def approve_and_send(request, pk):
    item = get_object_or_404(InboundEmail, pk=pk, company=request.company)
    mailbox = _mailbox(request)
    if mailbox is None:
        messages.error(request, "Connect a mailbox first.")
        return redirect(item)
    form = DraftReplyForm(request.POST, instance=item)
    if not form.is_valid() or not form.cleaned_data["draft_reply"].strip():
        messages.error(request, "Write a reply before sending.")
        return redirect(item)
    draft = form.cleaned_data["draft_reply"].strip()
    try:
        mail.send_reply(mailbox, item.from_addr, item.subject, draft)
    except Exception as e:  # noqa: BLE001
        item.status = InboundEmail.Status.ERROR
        item.error = str(e)[:1000]
        item.save(update_fields=["status", "error"])
        messages.error(request, f"Couldn't send: {e}")
        return redirect(item)
    item.draft_reply = draft
    item.status = InboundEmail.Status.SENT
    item.sent_at = timezone.now()
    item.save(update_fields=["draft_reply", "status", "sent_at"])
    if item.tenant_id:
        Communication.objects.create(
            company=item.company, content_type=ContentType.objects.get_for_model(item.tenant),
            object_id=item.tenant_id, channel="email", direction="out",
            subject_line=f"Re: {item.subject}", summary=draft[:2000])
    messages.success(request, f"Reply sent to {item.from_addr}.")
    return redirect("inbox:list")


@company_required
@require_POST
def ignore_email(request, pk):
    item = get_object_or_404(InboundEmail, pk=pk, company=request.company)
    item.status = InboundEmail.Status.IGNORED
    item.save(update_fields=["status"])
    messages.success(request, "Marked as ignored.")
    return redirect("inbox:list")

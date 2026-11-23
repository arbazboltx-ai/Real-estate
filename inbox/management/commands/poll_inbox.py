"""Poll every active mailbox and run the AI pipeline on new email.

Run it on a schedule (cron / Windows Task Scheduler), e.g. every 5 minutes:

    python manage.py poll_inbox
"""
from django.core.management.base import BaseCommand
from django.utils import timezone

from inbox.agent import process_inbound
from inbox.mail import fetch_unseen
from inbox.models import InboundEmail, Mailbox


class Command(BaseCommand):
    help = "Fetch new email for all active mailboxes and process it with the AI pipeline."

    def add_arguments(self, parser):
        parser.add_argument("--company", type=int, help="Only poll this company id")

    def handle(self, *args, **options):
        mailboxes = Mailbox.objects.filter(is_active=True).select_related("company")
        if cid := options.get("company"):
            mailboxes = mailboxes.filter(company_id=cid)
        total_new = 0
        for mb in mailboxes:
            try:
                fetched = fetch_unseen(mb)
            except Exception as e:  # noqa: BLE001
                self.stderr.write(f"{mb.email_address}: fetch failed: {e}")
                continue
            created = 0
            for raw in fetched:
                _item, was_created = InboundEmail.objects.get_or_create(
                    company=mb.company, mailbox=mb, message_id=raw["message_id"],
                    defaults={**raw, "received_at": raw["received_at"] or timezone.now()})
                if was_created:
                    created += 1
                    process_inbound(_item)
            mb.last_polled_at = timezone.now()
            mb.save(update_fields=["last_polled_at"])
            total_new += created
            if created:
                self.stdout.write(f"{mb.email_address}: {created} new")
        self.stdout.write(self.style.SUCCESS(f"Done. {total_new} new email(s) processed."))

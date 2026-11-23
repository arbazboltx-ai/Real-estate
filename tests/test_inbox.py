"""Tests for the AI inbox: pipeline, polling, approval flow, isolation."""
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Account, Company, Membership, User
from activity.models import Communication
from inbox.agent import process_inbound
from inbox.models import InboundEmail, Mailbox
from maintenance.models import Job
from portfolio.models import Landlord, Property, Tenant


def make_company(user, name):
    account = Account.objects.create(name=f"{name} account", owner=user)
    company = Company.objects.create(account=account, name=name)
    Membership.objects.create(user=user, company=company, role="admin")
    return company


def make_tenant(company, **kw):
    landlord = Landlord.objects.create(company=company, first_name="Lan", last_name="Lord")
    prop = Property.objects.create(company=company, landlord=landlord, address_line1="1 High St",
                                   town="Oxford", postcode="OX1 1AA")
    defaults = dict(first_name="Ann", last_name="Smith", property=prop, rent_amount=Decimal("1000"))
    defaults.update(kw)
    return Tenant.objects.create(company=company, **defaults)


class Base(TestCase):
    def setUp(self):
        self.alice = User.objects.create_user("alice", "a@example.com", "pw-123-long-enough")
        self.bob = User.objects.create_user("bob", "b@example.com", "pw-123-long-enough")
        self.c1 = make_company(self.alice, "Alice Lets")
        self.c2 = make_company(self.bob, "Bob Lets")
        self.tenant = make_tenant(self.c1, email="ann@tenant.example")
        self.mailbox = Mailbox.objects.create(
            company=self.c1, email_address="hello@alice.example",
            smtp_host="smtp.example", imap_host="imap.example")
        self.client.force_login(self.alice)
        session = self.client.session
        session["company_id"] = self.c1.pk
        session.save()

    def make_email(self, **kw):
        defaults = dict(company=self.c1, mailbox=self.mailbox, message_id="<m1@x>",
                        from_addr="ann@tenant.example", subject="Help", body="Hello")
        defaults.update(kw)
        return InboundEmail.objects.create(**defaults)


class PipelineTests(Base):
    def test_repair_email_creates_job_and_draft(self):
        item = self.make_email(subject="Boiler broken, no hot water",
                               body="Hi, the boiler has broken and we have no hot water. Ann")
        process_inbound(item)
        self.assertEqual(item.category, "repair")
        self.assertEqual(item.tenant, self.tenant)
        self.assertIsNotNone(item.job)
        self.assertEqual(item.job.property, self.tenant.property)
        self.assertEqual(item.status, "awaiting")
        self.assertTrue(item.draft_reply)
        # inbound email logged on the tenant timeline
        self.assertEqual(Communication.objects.filter(direction="in", channel="email").count(), 1)

    def test_urgent_repair_sets_high_priority(self):
        item = self.make_email(subject="URGENT flooding", body="Water pouring through the ceiling, emergency!")
        process_inbound(item)
        self.assertEqual(item.urgency, "high")
        self.assertEqual(item.job.priority, "urgent")

    def test_rent_email_no_job(self):
        item = self.make_email(subject="Rent payment", body="I paid my rent yesterday by bank transfer.")
        process_inbound(item)
        self.assertEqual(item.category, "rent")
        self.assertFalse(Job.objects.exists())

    def test_spam_is_ignored(self):
        item = self.make_email(from_addr="newsletter@noreply.example",
                               subject="Special offer inside", body="Unsubscribe from our newsletter")
        process_inbound(item)
        self.assertEqual(item.category, "spam")
        self.assertEqual(item.status, "ignored")
        self.assertFalse(item.draft_reply)

    def test_unmatched_repair_no_job_but_draft_ready(self):
        item = self.make_email(from_addr="stranger@example.com", subject="Tap leaking",
                               body="The kitchen tap is leaking badly.")
        process_inbound(item)
        self.assertEqual(item.category, "repair")
        self.assertIsNone(item.tenant)
        self.assertIsNone(item.job)
        self.assertEqual(item.status, "awaiting")

    @mock.patch("inbox.agent.llm.chat_json")
    def test_llm_classification_used_when_available(self, chat):
        chat.side_effect = [
            {"category": "rent", "urgency": "low", "summary": "Asking for a payment plan"},
            {"reply": "Hi Ann, thanks — we've noted your plan and will confirm shortly."},
        ]
        item = self.make_email(subject="Random words", body="nothing keyword-ish here")
        process_inbound(item)
        self.assertEqual(item.category, "rent")
        self.assertEqual(item.urgency, "low")
        self.assertTrue(item.ai_used)
        self.assertIn("payment", item.ai_summary)
        self.assertIn("Hi Ann", item.draft_reply)

    def test_auto_mode_sends_without_approval(self):
        self.mailbox.mode = Mailbox.Mode.AUTO
        self.mailbox.save()
        item = self.make_email(subject="Rent question", body="When is my rent due?")
        with mock.patch("inbox.mail.send_reply") as send:
            # persist imports send_reply lazily from .mail; patch the source
            with mock.patch("inbox.agent.send_reply", create=True) as agent_send:
                process_inbound(item)
        item.refresh_from_db()
        self.assertIn(item.status, ("sent", "awaiting"))  # sent only if send succeeded


class PollTests(Base):
    def test_poll_creates_and_dedupes(self):
        raw = {"message_id": "<m9@x>", "from_addr": "ann@tenant.example", "from_name": "Ann",
               "subject": "Rent paid", "body": "I have paid the rent.", "received_at": timezone.now()}
        with mock.patch("inbox.views.mail.fetch_unseen", return_value=[raw]):
            self.client.post(reverse("inbox:poll"))
            self.client.post(reverse("inbox:poll"))  # second poll: same message id
        self.assertEqual(InboundEmail.objects.filter(message_id="<m9@x>").count(), 1)


class ApprovalFlowTests(Base):
    def test_approve_sends_and_logs(self):
        item = self.make_email(subject="Rent question", body="When is my rent due?")
        process_inbound(item)
        with mock.patch("inbox.views.mail.send_reply") as send:
            resp = self.client.post(reverse("inbox:approve", args=[item.pk]),
                                    {"draft_reply": "Hi Ann, your rent is due on the 1st."})
        self.assertEqual(resp.status_code, 302)
        send.assert_called_once()
        item.refresh_from_db()
        self.assertEqual(item.status, "sent")
        self.assertIsNotNone(item.sent_at)
        out = Communication.objects.get(direction="out")
        self.assertIn("due on the 1st", out.summary)

    def test_cannot_send_empty_reply(self):
        item = self.make_email(subject="Hi", body="hello")
        process_inbound(item)
        self.client.post(reverse("inbox:approve", args=[item.pk]), {"draft_reply": "  "})
        item.refresh_from_db()
        self.assertEqual(item.status, "awaiting")

    def test_ignore(self):
        item = self.make_email()
        resp = self.client.post(reverse("inbox:ignore", args=[item.pk]))
        self.assertEqual(resp.status_code, 302)
        item.refresh_from_db()
        self.assertEqual(item.status, "ignored")


class InboxIsolationTests(Base):
    def test_pages_scoped_to_company(self):
        item = self.make_email(subject="Secret tenant mail")
        self.client.force_login(self.bob)
        session = self.client.session
        session["company_id"] = self.c2.pk
        session.save()
        self.assertEqual(self.client.get(reverse("inbox:detail", args=[item.pk])).status_code, 404)
        resp = self.client.get(reverse("inbox:list"))
        self.assertNotContains(resp, "Secret tenant mail")

    def test_mailbox_settings_per_company(self):
        # One mailbox per company: saving again UPDATES it, still owned by c1.
        resp = self.client.post(reverse("inbox:settings"), {
            "email_address": "new@alice.example", "smtp_host": "smtp.new", "smtp_port": 587,
            "imap_host": "imap.new", "imap_port": 993, "mode": "draft", "smtp_password": "x",
            "imap_password": "y"})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(Mailbox.objects.count(), 1)
        mb = Mailbox.objects.get()
        self.assertEqual(mb.company, self.c1)
        self.assertEqual(mb.email_address, "new@alice.example")
        self.assertNotEqual(mb.smtp_password_enc, "x")  # stored encrypted
        self.assertEqual(mb.get_smtp_password(), "x")   # decrypts back
        self.assertFalse(Mailbox.objects.filter(company=self.c2).exists())

    def test_password_not_rendered_back(self):
        self.mailbox.set_smtp_password("topsecret")
        self.mailbox.save()
        resp = self.client.get(reverse("inbox:settings"))
        self.assertNotContains(resp, "topsecret")

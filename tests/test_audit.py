"""Pre-production security/integrity audit proofs.

Each test proves a specific finding. Tests named test_safe_* are positive
controls: they prove a protection works, so the report can say "checked, OK".
Everything else demonstrates a weakness and FAILS against the current code
(or passes while asserting the weak behaviour, as noted per test).
"""
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.contenttypes.models import ContentType
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import connection
from django.db.models import ProtectedError
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from accounts.models import Account, Company, Membership, User
from activity.models import Communication, Document, Note
from maintenance.models import Job, Tradesman
from portfolio.models import Landlord, Property, RentPayment, Tenant


def make_company(user, name, role="admin"):
    account = Account.objects.create(name=f"{name} account", owner=user)
    company = Company.objects.create(account=account, name=name)
    Membership.objects.create(user=user, company=company, role=role)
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
        self.client.force_login(self.alice)
        self.select(self.c1)

    def select(self, company):
        session = self.client.session
        session["company_id"] = company.pk
        session.save()


class RecordRentRaceTests(Base):
    """F-1: record_rent_paid has no row lock and no uniqueness on (tenant, due_date)."""

    def test_concurrent_requests_double_pay_same_period(self):
        """Two requests that both read next_rent_due_date before either commits
        (the normal read-then-write window) each create a RentPayment for the
        SAME due date, and the due date advances only one period."""
        t = make_tenant(self.c1, next_rent_due_date=date(2026, 1, 31))
        req_a = Tenant.objects.get(pk=t.pk)   # request A reads due date
        req_b = Tenant.objects.get(pk=t.pk)   # request B reads the same due date
        req_a.record_rent_paid(paid_on=date(2026, 2, 1))
        req_b.record_rent_paid(paid_on=date(2026, 2, 1))  # stale instance, still succeeds
        payments = RentPayment.objects.filter(tenant=t, due_date=date(2026, 1, 31))
        self.assertEqual(payments.count(), 2, "same period paid twice")
        t.refresh_from_db()
        # Advanced only once (to Feb 28): period 2026-02-28 was never marked paid,
        # yet money was recorded twice for January.
        self.assertEqual(t.next_rent_due_date, date(2026, 2, 28))

    def test_sequential_double_click_skips_a_period(self):
        """A user double-clicking 'mark paid' records two payments and advances
        the due date twice - nobody ever confirmed the second period."""
        t = make_tenant(self.c1, next_rent_due_date=date(2026, 1, 31))
        url = reverse("portfolio:record_rent", args=[t.pk])
        data = {"paid_on": "2026-02-01", "amount": "1000", "method": "bank"}
        self.client.post(url, data)
        self.client.post(url, data)
        t.refresh_from_db()
        self.assertEqual(RentPayment.objects.filter(tenant=t).count(), 2)
        self.assertEqual(t.next_rent_due_date, date(2026, 3, 31))

    def test_no_unique_constraint_on_tenant_due_date(self):
        """The DB itself allows duplicate payments for one period."""
        t = make_tenant(self.c1, next_rent_due_date=date(2026, 1, 31))
        RentPayment.objects.create(company=self.c1, tenant=t, due_date=date(2026, 1, 31),
                                   amount=1000, paid_on=date(2026, 1, 31))
        dup = RentPayment.objects.create(company=self.c1, tenant=t, due_date=date(2026, 1, 31),
                                         amount=1000, paid_on=date(2026, 1, 31))
        self.assertIsNotNone(dup.pk)  # no IntegrityError -> constraint missing


class RoleEnforcementTests(Base):
    """F-2: Membership.role is never checked. A 'staff' member can do everything."""

    def setUp(self):
        super().setUp()
        self.staff = User.objects.create_user("staff", "s@example.com", "pw-123-long-enough")
        Membership.objects.create(user=self.staff, company=self.c1, role=Membership.Role.STAFF)
        self.client.force_login(self.staff)
        self.select(self.c1)

    def test_staff_can_create_tenant(self):
        prop = make_tenant(self.c1).property
        resp = self.client.post(reverse("portfolio:tenant_create"), {
            "first_name": "S", "last_name": "Made", "property": prop.pk,
            "status": "active", "rent_frequency": "monthly"})
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(Tenant.objects.filter(first_name="S", last_name="Made").exists())

    def test_staff_can_record_rent(self):
        t = make_tenant(self.c1, next_rent_due_date=date(2026, 1, 31))
        resp = self.client.post(reverse("portfolio:record_rent", args=[t.pk]),
                                {"paid_on": "2026-02-01", "amount": "1000", "method": "bank"})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(RentPayment.objects.count(), 1)

    def test_staff_can_change_job_status(self):
        job = Job.objects.create(company=self.c1, property=make_tenant(self.c1).property, title="Tap")
        resp = self.client.post(reverse("maintenance:job_status", args=[job.pk]), {"status": "cancelled"})
        self.assertEqual(resp.status_code, 302)
        job.refresh_from_db()
        self.assertEqual(job.status, "cancelled")


class CompanyDeleteTests(TestCase):
    """F-3: deleting a Company (or its Account) 500s because Property.landlord is PROTECT."""

    def test_company_delete_raises_protected_error(self):
        u = User.objects.create_user("t1", "t1@x.com", "pw-123-long-enough")
        c = make_company(u, "Doomed Lets")
        make_tenant(c)  # creates landlord + property in the company
        with self.assertRaises(ProtectedError):
            c.delete()

    def test_account_delete_raises_protected_error(self):
        u = User.objects.create_user("t2", "t2@x.com", "pw-123-long-enough")
        c = make_company(u, "Doomed Lets 2")
        make_tenant(c)
        with self.assertRaises(ProtectedError):
            c.account.delete()


class GFKOrphanTests(Base):
    """F-4: notes/communications/documents survive deletion of their subject,
    and stay downloadable - orphaned personal data with no retention path."""

    def test_activity_survives_tenant_deletion(self):
        t = make_tenant(self.c1)
        ct = ContentType.objects.get_for_model(Tenant)
        Note.objects.create(company=self.c1, content_type=ct, object_id=t.pk, body="ID checked")
        Communication.objects.create(company=self.c1, content_type=ct, object_id=t.pk,
                                     channel="call", direction="out", summary="called")
        with self.settings(MEDIA_ROOT=__import__("tempfile").mkdtemp()):
            doc = Document.objects.create(
                company=self.c1, content_type=ct, object_id=t.pk, title="Passport",
                file=SimpleUploadedFile("passport.pdf", b"%PDF-1.4", content_type="application/pdf"))
            t.delete()  # tenant gone
            self.assertEqual(Note.objects.count(), 1)
            self.assertEqual(Communication.objects.count(), 1)
            self.assertEqual(Document.objects.count(), 1)
            # ... and the orphaned document is still served to the company
            resp = self.client.get(reverse("activity:download", args=[doc.pk]))
            self.assertEqual(resp.status_code, 200)


class CaseSensitivityTests(TestCase):
    """F-5: unique email/username are case-sensitive on PostgreSQL (and SQLite
    with BINARY collation), so 'same' email can be registered twice."""

    def test_case_variant_emails_coexist(self):
        User.objects.create_user("u1", "Case@Example.com", "pw-123-long-enough")
        u2 = User.objects.create_user("u2", "case@example.com", "pw-123-long-enough")
        self.assertIsNotNone(u2.pk)  # no IntegrityError

    def test_case_variant_usernames_coexist(self):
        User.objects.create_user("Alice", "a1@x.com", "pw-123-long-enough")
        u2 = User.objects.create_user("alice", "a2@x.com", "pw-123-long-enough")
        self.assertIsNotNone(u2.pk)


class SignupEnumerationTests(TestCase):
    """F-6: signup reveals whether an email is already registered."""

    def test_signup_reveals_registered_email(self):
        User.objects.create_user("victim", "victim@example.com", "pw-123-long-enough")
        resp = self.client.post(reverse("accounts:signup"), {
            "username": "newbie", "email": "victim@example.com",
            "account_name": "X", "company_name": "Y",
            "password1": "a-Strong-pass-991", "password2": "a-Strong-pass-991"})
        self.assertEqual(resp.status_code, 200)
        self.assertIn("email", resp.context["form"].errors)  # existence disclosed


class UploadTypeTests(Base):
    """F-7: document upload has no type/content validation - any file is stored
    and offered for download to every member of the company."""

    def test_html_file_accepted(self):
        t = make_tenant(self.c1)
        with self.settings(MEDIA_ROOT=__import__("tempfile").mkdtemp()):
            f = SimpleUploadedFile("evil.html", b"<script>alert(1)</script>",
                                   content_type="text/html")
            resp = self.client.post(reverse("activity:add", args=["tenant", t.pk, "document"]),
                                    {"title": "x", "category": "other", "file": f})
            self.assertEqual(resp.status_code, 302)
            doc = Document.objects.get()
            self.assertTrue(doc.file.name.endswith("evil.html"))


class SearchAmplificationTests(Base):
    """F-8: every whitespace-separated term adds len(search_fields) OR'ed
    icontains clauses (some across joins). Term count is unlimited."""

    def test_search_sql_grows_unbounded_with_terms(self):
        make_tenant(self.c1)
        q = " ".join(f"t{i}" for i in range(60))
        with CaptureQueriesContext(connection) as ctx:
            self.client.get(reverse("portfolio:tenant_list"), {"q": q})
        search_sql = max((q_["sql"] for q_ in ctx.captured_queries), key=lambda s: s.count("LIKE"))
        like_count = search_sql.count("LIKE")
        # 60 terms x 7 search fields = 420 LIKE clauses in ONE query
        self.assertGreaterEqual(like_count, 400)


class DataLayerInvariantTests(TestCase):
    """F-9 (Low): nothing at the data layer stops a row pointing across
    companies. If one is ever created (shell, import, admin, future bug),
    it is rendered cross-company."""

    def test_cross_company_tenant_property_link_is_stored_and_displayed(self):
        ua = User.objects.create_user("ua", "ua@x.com", "pw-123-long-enough")
        ub = User.objects.create_user("ub", "ub@x.com", "pw-123-long-enough")
        ca, cb = make_company(ua, "A Lets"), make_company(ub, "B Lets")
        tenant_in_a = make_tenant(ca)
        prop_in_b = make_tenant(cb).property
        # Direct ORM write - no form involved. Stored without complaint:
        tenant_in_a.property = prop_in_b
        tenant_in_a.save()
        # Company B's property page now lists company A's tenant by name:
        self.client.force_login(ub)
        s = self.client.session
        s["company_id"] = cb.pk
        s.save()
        resp = self.client.get(reverse("portfolio:property_detail", args=[prop_in_b.pk]))
        self.assertContains(resp, "Ann Smith")


class PositiveControlTests(Base):
    """Checked and OK - protections that DO work (so regressions get caught)."""

    def test_safe_job_form_rejects_foreign_fks(self):
        foreign_tenant = make_tenant(self.c2)
        foreign_tm = Tradesman.objects.create(company=self.c2, name="X", trade="plumber")
        own_prop = make_tenant(self.c1).property
        resp = self.client.post(reverse("maintenance:job_create"), {
            "property": own_prop.pk, "tenant": foreign_tenant.pk, "tradesman": foreign_tm.pk,
            "title": "Job", "priority": "normal", "status": "reported", "reported_on": "2026-01-01"})
        form = resp.context["form"]
        self.assertIn("tenant", form.errors)
        self.assertIn("tradesman", form.errors)
        self.assertFalse(Job.objects.exists())

    def test_safe_property_form_rejects_foreign_landlord(self):
        foreign_landlord = make_tenant(self.c2).property.landlord
        resp = self.client.post(reverse("portfolio:property_create"), {
            "landlord": foreign_landlord.pk, "address_line1": "9 Nowhere", "town": "Leeds",
            "postcode": "LS1 1AA", "property_type": "flat"})
        self.assertIn("landlord", resp.context["form"].errors)

    def test_safe_membership_removal_is_immediate(self):
        make_tenant(self.c1, first_name="Mine")
        Membership.objects.filter(user=self.alice, company=self.c1).delete()
        resp = self.client.get(reverse("portfolio:tenant_list"))
        self.assertRedirects(resp, reverse("accounts:choose_company"), fetch_redirect_response=False)

    def test_safe_login_next_not_open_redirect(self):
        self.client.logout()
        resp = self.client.post(reverse("accounts:login") + "?next=https://evil.example/x",
                                {"username": "alice", "password": "pw-123-long-enough"})
        self.assertEqual(resp.status_code, 302)
        self.assertNotIn("evil.example", resp["Location"])

    def test_safe_tenant_update_rejects_foreign_property(self):
        t = make_tenant(self.c1)
        foreign_prop = make_tenant(self.c2).property
        resp = self.client.post(reverse("portfolio:tenant_update", args=[t.pk]), {
            "first_name": "Ann", "last_name": "Smith", "property": foreign_prop.pk,
            "status": "active", "rent_frequency": "monthly"})
        self.assertIn("property", resp.context["form"].errors)

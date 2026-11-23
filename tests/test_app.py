from datetime import date, timedelta
from decimal import Decimal

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import Account, Company, Membership, User
from activity.models import Communication, Document, Note
from maintenance.models import Job, Tradesman
from portfolio.dates import add_months, advance
from portfolio.models import Landlord, Property, RentPayment, Tenant
from reports import queries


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
        self.client.force_login(self.alice)
        self.select(self.c1)

    def select(self, company):
        session = self.client.session
        session["company_id"] = company.pk
        session.save()


class CompanyIsolationTests(Base):
    def test_cannot_open_other_companys_tenant(self):
        other = make_tenant(self.c2)
        self.assertEqual(self.client.get(reverse("portfolio:tenant_detail", args=[other.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse("portfolio:tenant_update", args=[other.pk])).status_code, 404)

    def test_list_and_search_only_show_own_company(self):
        make_tenant(self.c1, first_name="Mine")
        make_tenant(self.c2, first_name="Theirs")
        resp = self.client.get(reverse("portfolio:tenant_list"), {"q": "e"})
        self.assertContains(resp, "Mine")
        self.assertNotContains(resp, "Theirs")

    def test_cannot_select_company_without_membership(self):
        resp = self.client.post(reverse("accounts:switch_company"), {"company": self.c2.pk})
        self.assertEqual(resp.status_code, 404)

    def test_forged_session_company_is_ignored(self):
        self.select(self.c2)  # alice is not a member of c2
        resp = self.client.get(reverse("portfolio:tenant_list"))
        self.assertRedirects(resp, reverse("accounts:choose_company"), fetch_redirect_response=False)

    def test_form_rejects_other_companys_property(self):
        foreign = make_tenant(self.c2).property
        resp = self.client.post(reverse("portfolio:tenant_create"), {
            "first_name": "X", "last_name": "Y", "property": foreign.pk, "status": "active", "rent_frequency": "monthly"})
        self.assertEqual(resp.status_code, 200)
        self.assertIn("property", resp.context["form"].errors)
        self.assertFalse(Tenant.objects.filter(first_name="X").exists())

    def test_cannot_add_note_or_download_across_companies(self):
        other = make_tenant(self.c2)
        resp = self.client.post(reverse("activity:add", args=["tenant", other.pk, "note"]), {"body": "hi"})
        self.assertEqual(resp.status_code, 404)
        self.assertFalse(Note.objects.exists())


class TenantFlowTests(Base):
    def test_create_tenant_stamps_company(self):
        prop = make_tenant(self.c1).property
        resp = self.client.post(reverse("portfolio:tenant_create"), {
            "first_name": "New", "last_name": "Person", "phone": "0770", "property": prop.pk, "status": "active",
            "rent_frequency": "monthly", "rent_amount": "950", "check_in_date": "2026-01-31",
            "next_rent_due_date": "2026-01-31", "next_inspection_date": "2026-03-01"})
        t = Tenant.objects.get(first_name="New")
        self.assertRedirects(resp, t.get_absolute_url())
        self.assertEqual(t.company, self.c1)
        self.assertEqual(t.rent_day, 31)

    def test_record_rent_moves_due_date_and_keeps_rent_day(self):
        t = make_tenant(self.c1, next_rent_due_date=date(2026, 1, 31))
        self.client.post(reverse("portfolio:record_rent", args=[t.pk]),
                         {"paid_on": "2026-02-02", "amount": "1000", "method": "bank"})
        t.refresh_from_db()
        self.assertEqual(t.next_rent_due_date, date(2026, 2, 28))
        p = RentPayment.objects.get()
        self.assertEqual(p.due_date, date(2026, 1, 31))
        self.assertTrue(p.was_late)
        t.record_rent_paid(paid_on=date(2026, 2, 28))
        t.refresh_from_db()
        self.assertEqual(t.next_rent_due_date, date(2026, 3, 31))

    def test_activity_note_communication_document(self):
        t = make_tenant(self.c1)
        base = ("tenant", t.pk)
        self.client.post(reverse("activity:add", args=[*base, "note"]), {"body": "Spoke to tenant"})
        self.client.post(reverse("activity:add", args=[*base, "communication"]), {
            "channel": "email", "direction": "in", "occurred_at": "2026-05-01T10:00", "summary": "Boiler broken"})
        with self.settings(MEDIA_ROOT=self._tmp()):
            f = SimpleUploadedFile("passport.pdf", b"%PDF-1.4 test", content_type="application/pdf")
            self.client.post(reverse("activity:add", args=[*base, "document"]),
                             {"title": "Passport", "category": "id", "file": f})
            doc = Document.objects.get()
            resp = self.client.get(reverse("activity:download", args=[doc.pk]))
            self.assertEqual(resp.status_code, 200)
            # Bob can't download Alice's document
            self.client.force_login(self.bob)
            self.select(self.c2)
            self.assertEqual(self.client.get(reverse("activity:download", args=[doc.pk])).status_code, 404)
        self.assertEqual(Note.objects.count(), 1)
        self.assertEqual(Communication.objects.count(), 1)

    def _tmp(self):
        import tempfile
        return tempfile.mkdtemp()


class DateTests(TestCase):
    def test_month_end_anchor(self):
        self.assertEqual(add_months(date(2026, 1, 31), 1), date(2026, 2, 28))
        self.assertEqual(add_months(date(2026, 2, 28), 1, anchor_day=31), date(2026, 3, 31))
        self.assertEqual(add_months(date(2026, 12, 15), 1), date(2027, 1, 15))

    def test_frequencies(self):
        d = date(2026, 1, 1)
        self.assertEqual(advance(d, "weekly"), date(2026, 1, 8))
        self.assertEqual(advance(d, "four_weekly"), date(2026, 1, 29))
        self.assertEqual(advance(d, "quarterly"), date(2026, 4, 1))


class ReportTests(Base):
    def test_rent_and_landlord_reports(self):
        today = timezone.localdate()
        overdue = make_tenant(self.c1, next_rent_due_date=today - timedelta(days=3))
        make_tenant(self.c1, next_rent_due_date=today + timedelta(days=2))
        make_tenant(self.c1, next_rent_due_date=today + timedelta(days=30))
        make_tenant(self.c1, next_rent_due_date=today - timedelta(days=10), status="former")
        make_tenant(self.c2, next_rent_due_date=today - timedelta(days=3))
        r = queries.rent_report(self.c1)
        self.assertEqual(list(r["overdue"]), [overdue])
        self.assertEqual(r["due_soon"].count(), 1)
        landlords = queries.landlord_report(self.c1)["landlords"]
        self.assertEqual(sum(l.overdue_count for l in landlords), 1)

    def test_maintenance_report(self):
        today = timezone.localdate()
        prop = make_tenant(self.c1).property
        tm = Tradesman.objects.create(company=self.c1, name="Steve", trade="plumber")
        Job.objects.create(company=self.c1, property=prop, title="Late", target_date=today - timedelta(days=1))
        Job.objects.create(company=self.c1, property=prop, title="Done", status="completed",
                           reported_on=today - timedelta(days=4), completed_on=today, tradesman=tm)
        r = queries.maintenance_report(self.c1)
        self.assertEqual(r["open_count"], 1)
        self.assertEqual(len(r["late"]), 1)
        self.assertEqual(r["avg_days"], 4.0)

    def test_job_status_rules(self):
        prop = make_tenant(self.c1).property
        tm = Tradesman.objects.create(company=self.c1, name="Steve", trade="plumber")
        job = Job.objects.create(company=self.c1, property=prop, title="Tap", tradesman=tm)
        self.assertEqual(job.status, "assigned")
        job.status = "completed"; job.save()
        self.assertEqual(job.completed_on, timezone.localdate())


class PageSmokeTests(Base):
    """Every page renders for a company with data and for an empty company."""

    def test_all_pages_render(self):
        t = make_tenant(self.c1, next_rent_due_date=timezone.localdate())
        tm = Tradesman.objects.create(company=self.c1, name="Steve", trade="plumber")
        job = Job.objects.create(company=self.c1, property=t.property, title="Tap", tradesman=tm)
        urls = [
            reverse("reports:dashboard"), reverse("reports:index"),
            *[reverse("reports:section", args=[s]) for s in ["rent", "inspections", "landlords", "properties", "maintenance"]],
            reverse("portfolio:tenant_list"), reverse("portfolio:tenant_create"),
            reverse("portfolio:tenant_detail", args=[t.pk]), reverse("portfolio:tenant_update", args=[t.pk]),
            reverse("portfolio:property_list"), reverse("portfolio:property_create"),
            reverse("portfolio:property_detail", args=[t.property.pk]),
            reverse("portfolio:landlord_list"), reverse("portfolio:landlord_create"),
            reverse("portfolio:landlord_detail", args=[t.property.landlord.pk]),
            reverse("maintenance:tradesman_list"), reverse("maintenance:tradesman_create"),
            reverse("maintenance:tradesman_detail", args=[tm.pk]),
            reverse("maintenance:job_list"), reverse("maintenance:job_create"),
            reverse("maintenance:job_detail", args=[job.pk]), reverse("maintenance:job_update", args=[job.pk]),
            reverse("accounts:add_company"),
        ]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)
        # HTMX search targeting #results returns the partial only;
        # boosted navigation (HX-Request but no HX-Target) gets the full page
        resp = self.client.get(reverse("portfolio:tenant_list"), {"q": "Ann"},
                               HTTP_HX_REQUEST="true", HTTP_HX_TARGET="results")
        self.assertNotContains(resp, "<html")
        self.assertContains(resp, "Ann Smith")
        resp = self.client.get(reverse("portfolio:tenant_list"), HTTP_HX_REQUEST="true")
        self.assertContains(resp, "<html")
        # A company with no data shows empty states, not errors
        self.client.force_login(self.bob)
        self.select(self.c2)
        empty_urls = [reverse(n) for n in ["reports:dashboard", "reports:index", "portfolio:tenant_list",
                      "portfolio:property_list", "portfolio:landlord_list", "maintenance:tradesman_list",
                      "maintenance:job_list"]]
        empty_urls += [reverse("reports:section", args=[s]) for s in ["inspections", "landlords", "properties", "maintenance"]]
        for url in empty_urls:
            with self.subTest(empty=url):
                self.assertEqual(self.client.get(url).status_code, 200)


class SignupTests(TestCase):
    def test_signup_creates_account_company_and_membership(self):
        resp = self.client.post(reverse("accounts:signup"), {
            "username": "carol", "email": "c@example.com", "account_name": "Carol Group",
            "company_name": "Carol Lets", "password1": "a-Strong-pass-991", "password2": "a-Strong-pass-991"})
        self.assertRedirects(resp, reverse("reports:dashboard"))
        user = User.objects.get(username="carol")
        self.assertEqual(user.memberships.get().company.name, "Carol Lets")

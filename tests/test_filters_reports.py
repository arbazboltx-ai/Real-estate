"""Tests for list-page filters and the expanded reports catalog."""
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.contenttypes.models import ContentType
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from accounts.models import Account, Company, Membership, User
from activity.models import Document
from maintenance.models import Job, Tradesman
from portfolio.models import Landlord, Property, RentPayment, Tenant
from reports import queries


def make_company(user, name):
    account = Account.objects.create(name=f"{name} account", owner=user)
    company = Company.objects.create(account=account, name=name)
    Membership.objects.create(user=user, company=company, role="admin")
    return company


def make_tenant(company, **kw):
    landlord = kw.pop("landlord", None) or Landlord.objects.create(
        company=company, first_name="Lan", last_name="Lord")
    prop = kw.pop("property", None) or Property.objects.create(
        company=company, landlord=landlord, address_line1="1 High St", town="Oxford", postcode="OX1 1AA")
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
        session = self.client.session
        session["company_id"] = self.c1.pk
        session.save()


class TenantFilterTests(Base):
    def test_rent_and_inspection_filters(self):
        today = timezone.localdate()
        overdue = make_tenant(self.c1, first_name="O", next_rent_due_date=today - timedelta(days=2))
        soon = make_tenant(self.c1, first_name="S", next_rent_due_date=today + timedelta(days=3))
        unset = make_tenant(self.c1, first_name="U", next_rent_due_date=None)

        resp = self.client.get(reverse("portfolio:tenant_list"), {"rent": "overdue"})
        self.assertContains(resp, "O Smith")
        self.assertNotContains(resp, "S Smith")

        resp = self.client.get(reverse("portfolio:tenant_list"), {"rent": "due_soon"})
        self.assertContains(resp, "S Smith")
        self.assertNotContains(resp, "O Smith")

        resp = self.client.get(reverse("portfolio:tenant_list"), {"rent": "none"})
        self.assertContains(resp, "U Smith")
        self.assertNotContains(resp, "O Smith")

        soon.next_inspection_date = today - timedelta(days=1)
        soon.save()
        resp = self.client.get(reverse("portfolio:tenant_list"), {"inspection": "overdue"})
        self.assertContains(resp, "S Smith")
        self.assertNotContains(resp, "O Smith")

    def test_property_and_frequency_filters(self):
        t1 = make_tenant(self.c1, first_name="W", rent_frequency="weekly")
        other_prop = Property.objects.create(company=self.c1, landlord=t1.property.landlord,
                                             address_line1="99 Other Rd", town="Oxford", postcode="OX9 9ZZ")
        t2 = make_tenant(self.c1, first_name="Q", property=other_prop, rent_frequency="quarterly")

        resp = self.client.get(reverse("portfolio:tenant_list"), {"property": other_prop.pk})
        self.assertContains(resp, "Q Smith")
        self.assertNotContains(resp, "W Smith")

        resp = self.client.get(reverse("portfolio:tenant_list"), {"frequency": "weekly"})
        self.assertContains(resp, "W Smith")
        self.assertNotContains(resp, "Q Smith")

    def test_filter_count_badge(self):
        resp = self.client.get(reverse("portfolio:tenant_list"), {"rent": "overdue", "frequency": "weekly"})
        self.assertEqual(resp.context["filter_count"], 2)


class PropertyAndLandlordFilterTests(Base):
    def test_type_and_landlord_filters(self):
        t = make_tenant(self.c1)
        other_landlord = Landlord.objects.create(company=self.c1, first_name="X", last_name="Y")
        flat = Property.objects.create(company=self.c1, landlord=other_landlord, address_line1="5 Flat St",
                                       town="Oxford", postcode="OX2 2BB", property_type="flat")
        resp = self.client.get(reverse("portfolio:property_list"), {"ptype": "flat"})
        self.assertContains(resp, "5 Flat St")
        self.assertNotContains(resp, "1 High St")
        resp = self.client.get(reverse("portfolio:property_list"), {"landlord": other_landlord.pk})
        self.assertContains(resp, "5 Flat St")
        self.assertNotContains(resp, "1 High St")

    def test_landlord_portfolio_filter(self):
        make_tenant(self.c1, last_name="WithProps")
        Landlord.objects.create(company=self.c1, first_name="No", last_name="Empty")
        resp = self.client.get(reverse("portfolio:landlord_list"), {"portfolio": "without"})
        self.assertContains(resp, "No Empty")
        self.assertNotContains(resp, "Lan Lord")


class JobFilterTests(Base):
    def test_tradesman_property_late_filters(self):
        t = make_tenant(self.c1)
        tm = Tradesman.objects.create(company=self.c1, name="Steve", trade="plumber")
        j1 = Job.objects.create(company=self.c1, property=t.property, title="WithTm", tradesman=tm)
        j2 = Job.objects.create(company=self.c1, property=t.property, title="NoTm",
                                target_date=timezone.localdate() - timedelta(days=1))
        resp = self.client.get(reverse("maintenance:job_list"), {"tradesman": tm.pk})
        self.assertContains(resp, "WithTm")
        self.assertNotContains(resp, "NoTm")
        resp = self.client.get(reverse("maintenance:job_list"), {"late": "1"})
        self.assertContains(resp, "NoTm")
        self.assertNotContains(resp, "WithTm")


class ReportQueryTests(Base):
    def test_rent_roll_totals_and_isolation(self):
        make_tenant(self.c1, rent_amount=Decimal("1200"), rent_frequency="monthly")
        make_tenant(self.c1, rent_amount=Decimal("300"), rent_frequency="weekly")
        make_tenant(self.c2, rent_amount=Decimal("9999"), rent_frequency="monthly")
        r = queries.rent_roll(self.c1)
        self.assertEqual(len(r["rows"]), 2)
        # 1200*1 + 300*4.333333 = 2500.00
        self.assertEqual(r["total_monthly"], Decimal("2500.00"))
        self.assertEqual(r["total_annual"], Decimal("30000.00"))
        # frequency filter
        r = queries.rent_roll(self.c1, {"frequency": "monthly"})
        self.assertEqual(len(r["rows"]), 1)

    def test_arrears_buckets(self):
        today = timezone.localdate()
        for days, name in [(3, "A"), (20, "B"), (45, "C"), (90, "D")]:
            make_tenant(self.c1, last_name=name, next_rent_due_date=today - timedelta(days=days))
        make_tenant(self.c2, next_rent_due_date=today - timedelta(days=90))  # other company
        r = queries.arrears_aging(self.c1)
        self.assertEqual([b["count"] for b in r["buckets"]], [1, 1, 1, 1])
        self.assertEqual(len(r["rows"]), 4)
        self.assertEqual(r["total_amount"], Decimal("4000"))

    def test_collection_filters(self):
        today = timezone.localdate()
        t = make_tenant(self.c1, next_rent_due_date=today - timedelta(days=10))
        RentPayment.objects.create(company=self.c1, tenant=t, due_date=today - timedelta(days=10),
                                   paid_on=today - timedelta(days=11), amount=1000, method="bank")  # on time
        RentPayment.objects.create(company=self.c1, tenant=t, due_date=today - timedelta(days=3),
                                   paid_on=today, amount=500, method="cash")  # late
        RentPayment.objects.create(company=self.c1, tenant=t, due_date=today - timedelta(days=200),
                                   paid_on=today - timedelta(days=199), amount=700, method="bank")  # old
        make_tenant(self.c2)
        r = queries.rent_collection(self.c1, {"from": (today - timedelta(days=90)).isoformat(),
                                              "to": today.isoformat()})
        self.assertEqual(r["count"], 2)
        self.assertEqual(r["total"], Decimal("1500"))
        self.assertEqual(r["late"], 1)
        r = queries.rent_collection(self.c1, {"method": "cash"})
        self.assertEqual(r["count"], 1)

    def test_document_expiry(self):
        today = timezone.localdate()
        t = make_tenant(self.c1)
        ct = ContentType.objects.get_for_model(Tenant)
        with self.settings(MEDIA_ROOT=__import__("tempfile").mkdtemp()):
            Document.objects.create(company=self.c1, content_type=ct, object_id=t.pk, title="RTR",
                                    category="right_to_rent", expiry_date=today + timedelta(days=20),
                                    file=SimpleUploadedFile("a.pdf", b"x"))
            Document.objects.create(company=self.c1, content_type=ct, object_id=t.pk, title="Old ID",
                                    category="id", expiry_date=today - timedelta(days=5),
                                    file=SimpleUploadedFile("b.pdf", b"x"))
            Document.objects.create(company=self.c2, content_type=ct, object_id=t.pk, title="Foreign",
                                    category="id", expiry_date=today + timedelta(days=10),
                                    file=SimpleUploadedFile("c.pdf", b"x"))
            r = queries.document_expiry(self.c1, {"days": "60"})
            self.assertEqual(len(r["rows"]), 2)
            self.assertEqual(r["expired_count"], 1)
            r = queries.document_expiry(self.c1, {"days": "60", "category": "id"})
            self.assertEqual(len(r["rows"]), 1)
            self.assertEqual(r["rows"][0]["doc"].title, "Old ID")


class ReportPageTests(Base):
    def test_index_lists_all_reports(self):
        resp = self.client.get(reverse("reports:index"))
        self.assertEqual(resp.status_code, 200)
        for key in ["rent", "rent_roll", "arrears", "collection", "inspections",
                    "documents", "landlords", "properties", "maintenance"]:
            self.assertContains(resp, reverse("reports:section", args=[key]))

    def test_new_report_pages_render(self):
        make_tenant(self.c1, next_rent_due_date=timezone.localdate() - timedelta(days=5))
        for key in ["rent_roll", "arrears", "collection", "documents"]:
            with self.subTest(section=key):
                self.assertEqual(self.client.get(reverse("reports:section", args=[key])).status_code, 200)

    def test_unknown_section_redirects_to_index(self):
        resp = self.client.get(reverse("reports:section", args=["nonsense"]))
        self.assertRedirects(resp, reverse("reports:index"), fetch_redirect_response=False)

    def test_report_filters_do_not_leak_other_company(self):
        make_tenant(self.c2, first_name="Foreign", next_rent_due_date=timezone.localdate() - timedelta(days=5))
        make_tenant(self.c1, first_name="Mine", next_rent_due_date=timezone.localdate() - timedelta(days=5))
        resp = self.client.get(reverse("reports:section", args=["arrears"]))
        self.assertContains(resp, "Mine")
        self.assertNotContains(resp, "Foreign")

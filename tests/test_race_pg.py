"""True-concurrency proof for the record_rent race (PostgreSQL only).

Two threads act as two simultaneous web requests: both fetch the tenant
(read the same next_rent_due_date), then both call record_rent_paid.
With no row lock, BOTH payments for the SAME due date commit, and the
due date advances only one period.
"""
import threading
from datetime import date
from decimal import Decimal

from django.db import connection
from django.test import TransactionTestCase, skipUnlessDBFeature

from accounts.models import Account, Company, Membership, User
from portfolio.models import Landlord, Property, RentPayment, Tenant


def _barrier():
    return threading.Barrier(2, timeout=30)


class ConcurrentRentTests(TransactionTestCase):
    def setUp(self):
        u = User.objects.create_user("racer", "r@x.com", "pw-123-long-enough")
        account = Account.objects.create(name="A", owner=u)
        self.company = Company.objects.create(account=account, name="C")
        Membership.objects.create(user=u, company=self.company)
        landlord = Landlord.objects.create(company=self.company, first_name="L")
        prop = Property.objects.create(company=self.company, landlord=landlord,
                                       address_line1="1 St", town="T", postcode="PC1")
        self.tenant = Tenant.objects.create(company=self.company, first_name="Ann",
                                            last_name="Smith", property=prop,
                                            rent_amount=Decimal("1000"),
                                            next_rent_due_date=date(2026, 1, 31))

    def test_concurrent_record_rent_both_commit(self):
        if connection.vendor != "postgresql":
            self.skipTest("needs a backend with real row concurrency")
        gate = _barrier()
        errors = []

        def request():
            try:
                t = Tenant.objects.get(pk=self.tenant.pk)  # both read same due date
                gate.wait()                                 # line up the writes
                t.record_rent_paid(paid_on=date(2026, 2, 1))
            except Exception as e:                          # noqa: BLE001
                errors.append(repr(e))
            finally:
                connection.close()

        threads = [threading.Thread(target=request) for _ in range(2)]
        for th in threads:
            th.start()
        for th in threads:
            th.join(60)

        self.assertFalse(errors, f"unexpected errors: {errors}")
        jan = RentPayment.objects.filter(tenant=self.tenant, due_date=date(2026, 1, 31))
        self.tenant.refresh_from_db()
        # BUG: two payments for January committed, due date advanced only once.
        self.assertEqual(jan.count(), 2)
        self.assertEqual(self.tenant.next_rent_due_date, date(2026, 2, 28))

"""Creates a demo login with two companies and sample data, so you can click around.

    python manage.py seed_demo
    Then sign in as demo / demo-pass-123
"""
from datetime import timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import Account, Company, Membership, User
from activity.models import Communication, Note
from django.contrib.contenttypes.models import ContentType
from maintenance.models import Job, Tradesman
from portfolio.models import Landlord, Property, Tenant


class Command(BaseCommand):
    help = "Create demo user, companies and sample lettings data."

    @transaction.atomic
    def handle(self, *args, **options):
        if User.objects.filter(username="demo").exists():
            self.stdout.write("Demo data already exists. Sign in as demo / demo-pass-123")
            return
        today = timezone.localdate()
        user = User.objects.create_user("demo", "demo@example.com", "demo-pass-123")
        account = Account.objects.create(name="Demo Lettings Group", owner=user)
        for idx, name in enumerate(["Oxford Lets", "Cotswold Homes", "Thames Valley Rentals"], start=1):
            company = Company.objects.create(account=account, name=name)
            Membership.objects.create(user=user, company=company, role=Membership.Role.ADMIN)
            if idx == 3:
                continue  # leave one company empty to show empty states
            self._fill(company, user, today, idx)
        self.stdout.write(self.style.SUCCESS("Created demo data. Sign in as demo / demo-pass-123"))

    def _fill(self, c, user, today, n):
        l1 = Landlord.objects.create(company=c, first_name="Margaret", last_name=f"Hale{n}", phone="07700 900111",
                                     email=f"margaret{n}@example.com")
        l2 = Landlord.objects.create(company=c, first_name="Raj", last_name=f"Patel{n}", business_name="Patel Estates Ltd",
                                     phone="07700 900222", email=f"raj{n}@example.com")
        props = [
            Property.objects.create(company=c, landlord=l1, address_line1="12 Walton Street", town="Oxford",
                                    postcode="OX1 2HD", property_type="house", bedrooms=3, rent_price=Decimal("1650")),
            Property.objects.create(company=c, landlord=l1, address_line1="Flat 4, 88 Iffley Road", town="Oxford",
                                    postcode="OX4 1EG", property_type="flat", bedrooms=2, rent_price=Decimal("1250")),
            Property.objects.create(company=c, landlord=l2, address_line1="3 Mill Lane", town="Witney",
                                    postcode="OX28 4AA", property_type="house", bedrooms=4, rent_price=Decimal("1900")),
            Property.objects.create(company=c, landlord=l2, address_line1="Room 2, 41 Cowley Road", town="Oxford",
                                    postcode="OX4 1HP", property_type="room", bedrooms=1, rent_price=Decimal("650")),
        ]
        people = [("Sophie", "Turner", -9, 20), ("Daniel", "Okafor", 3, -5), ("Amira", "Hussain", 18, 40)]
        tenants = []
        for (first, last, rent_offset, insp_offset), prop in zip(people, props):
            tenants.append(Tenant.objects.create(
                company=c, first_name=first, last_name=last, phone="07700 900" + str(300 + len(tenants)),
                email=f"{first.lower()}{n}@example.com", property=prop, check_in_date=today - timedelta(days=200),
                rent_amount=prop.rent_price, next_rent_due_date=today + timedelta(days=rent_offset),
                next_inspection_date=today + timedelta(days=insp_offset)))
        ct = ContentType.objects.get_for_model(Tenant)
        Note.objects.create(company=c, content_type=ct, object_id=tenants[0].pk, created_by=user,
                            body="Asked for a payment plan. Waiting on bank statement.")
        Communication.objects.create(company=c, content_type=ct, object_id=tenants[0].pk, created_by=user,
                                     channel="call", direction="out", subject_line="Rent reminder",
                                     summary="Called about late rent. Said payment will be made Friday.")
        t1 = Tradesman.objects.create(company=c, name="Steve Clarke", trade="plumber", phone="07700 900500",
                                      areas_covered="Oxford")
        Tradesman.objects.create(company=c, name="Priya Shah", trade="electrician", phone="07700 900501",
                                 areas_covered="Oxford, Witney")
        Tradesman.objects.create(company=c, name="Tom Reid", trade="gas", phone="07700 900502", is_available=False)
        Job.objects.create(company=c, property=props[0], tenant=tenants[0], title="Leaking kitchen tap",
                           priority="normal", tradesman=t1, target_date=today - timedelta(days=2))
        Job.objects.create(company=c, property=props[1], tenant=tenants[1], title="No hot water",
                           priority="urgent", target_date=today + timedelta(days=1))
        Job.objects.create(company=c, property=props[2], title="Gutter clearance", priority="low",
                           status="completed", reported_on=today - timedelta(days=20), completed_on=today - timedelta(days=12))

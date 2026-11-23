# LettingDesk

A multi-company lettings management app in Django: tenants, properties, landlords,
tradesmen, maintenance and reports. No accounting.

## Run it

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_demo        # optional sample data
python manage.py runserver
```

Open http://127.0.0.1:8000 and sign in as `demo` / `demo-pass-123`, or create an account at
`/account/signup/`. Run the tests with `python manage.py test tests`.

## How it is organised

| App | What it holds |
|---|---|
| `accounts` | Login users, customer accounts, companies, memberships, the company switcher |
| `portfolio` | Landlords, properties, tenants, rent payments |
| `activity` | Notes, logged communications and documents for any tenant, landlord or property |
| `maintenance` | Tradesmen and repair jobs |
| `reports` | Dashboard and the rent, inspection, landlord, property and maintenance reports |

### Multi-company data

One database is shared by every customer. Every record has a `company` field, and:

- `CurrentCompanyMiddleware` sets `request.company` from the session, and re-checks
  membership on every request.
- `CompanyRequiredMixin` / `company_required` filter every query by `request.company`.
- `CompanyScopedForm` limits every dropdown to the current company's records, so a form
  can't link to another company's property or tenant.
- Documents are served through a view that checks the company, never as public files.

Any new view must use these, or it can leak data between companies. `tests/test_app.py`
has isolation tests; add one for each new view.

### Rent tracking

Rent is tracked, not accounted for. Each tenant has a next rent due date. "Mark rent paid"
stores a `RentPayment` for that date and moves the due date on by the rent frequency.
"Overdue" means the next due date has passed. Monthly rent keeps its day of the month
(31 Jan, 28 Feb, 31 Mar).

## Before going live

- Set `DJANGO_SECRET_KEY`, `DJANGO_DEBUG=0` and `DJANGO_ALLOWED_HOSTS`.
- Use Postgres (`DATABASE_ENGINE=django.db.backends.postgresql`, plus name, user,
  password, host).
- Store uploads in private storage (for example S3 with django-storages), not the web root.
- Run `python manage.py collectstatic` and serve static files (for example with WhiteNoise).
- Add password reset, staff invitations and an audit log; none are built yet.

# NURA CRM · Product and repository contract

NURA is a multi-tenant CRM for managing contacts, appointments and follow-ups, with optional workflows for direct credit, brokerage, sales and private real estate inventory. FastAPI serves a Tailwind CSS and vanilla JavaScript SPA. SQLAlchemy and Alembic manage the PostgreSQL data model.

**Application baseline** [ebd1d58](https://github.com/joseluisespinosa111095-droid/bank-assistant-api/commit/ebd1d58b28d9ae7bd24b810dc50a8560250aeb0a) · Alembic **026** · 2026-12-17

- [Six-step user journeys and mobile pilot acceptance (ES)](docs/HAPPY_PATHS.md)
- [Private real estate operating rules (ES)](docs/REAL_ESTATE_PILOT.md)
- [Release, backup and recovery](docs/OPERATIONS.md)

## What is available

“Established” describes existing operating workflows. It makes no claim about adoption, uptime or suitability for a particular business. A deployed pilot still requires acceptance with representative users.

| Area | Access and maturity | User outcome |
|---|---|---|
| CORE | Required for commercial organizations · established | Manage prospects, customers, documents, team roles and branding. Schedule calls and meetings, then work the daily queue and record outcomes. |
| LENDING | Optional with CORE · established | Originate direct loans, calculate schedules, record and reverse payments, manage collections and print contracts using the configured lender identity. |
| BROKER | Optional with CORE · established | Track a case across partner lenders, compare offers, select one and record funding and commission. |
| COMMERCE | Optional with CORE · operational, undergoing pilot validation | Reuse catalog items, quote a lead or customer, prepare a PDF or WhatsApp message, confirm sending manually and book a linked appointment. Register a won quote as a sale for an active customer, record payment in full or interest-free installments and issue payment receipts. |
| REAL_ESTATE | Optional with CORE alone · **private pilot RE-01 through RE-04.1**, disabled by default | Manage developments, individual units, private photos, interested contacts, visits, assigned follow-ups and closings. Track a referral and its externally received payment. |
| PLATFORM | Dedicated platform tenant and superadmin · established administration | Provision organizations and owners, manage status and entitlements, review platform audit events and aggregate adoption. |

PLATFORM is an administrative context outside the assignable module catalog. FINANCING remains unassignable. COMMERCE installments belong to sales and work independently of LENDING. Enabling REAL_ESTATE is a per-organization decision. Server-side tenant, module and role checks determine access, even when an action is hidden in the UI.

### Activation and results

- **Owner** — after provisioning, `/api/onboarding` derives progress from business details, applicable module records and review of the daily queue. A mixed organization gets both sets of steps. Completing the guide alone does not prove a sale or a successful pilot.
- **Commercial team** — `/api/commerce/results` reports quotes, manually confirmed sends, queue outcomes, appointments and registered sales. Conversion uses distinct quotes created in the selected period. Only explicitly linked bookings count toward booking conversion. Installment visits count as appointments. Real estate visits are excluded from this count. A won quote still needs a sale record.
- **Real estate owner** — `/api/real-estate/results` reports opportunity, visit, follow-up and closing activity. See the [pilot guide](docs/REAL_ESTATE_PILOT.md) for observation windows.
- **Superadmin** — `/api/platform/adoption` summarizes progress, last activity and seven-day usage by organization. Commercial counts depend on COMMERCE. Use the real estate report for property closings.

## Repository map

| Location | Responsibility |
|---|---|
| [main.py](main.py), [index.html](index.html) | Application assembly and router registration, SPA markup and authoritative script loading order |
| [core](core), [dependencies](dependencies), [schemas](schemas) | Configuration, security, schema checks, session, permissions and request contracts |
| [db_config.py](db_config.py), [models.py](models.py), [alembic/versions](alembic/versions) | Connection settings, ORM and migrations 001–029 |
| [routers](routers) | HTTP endpoints. Calendar lives in leads, sales under /api/commerce |
| [services](services), [services/external](services/external) | Domain rules, serializers, audit and provider adapters |
| [static/css](static/css), [static/js](static/js) | app.css and real-estate.css, scripts 00–17 including 09b |
| [tests](tests), [scripts](scripts), [.github/workflows](.github/workflows) | Regression tests, health and recovery checks, CI |

### Code index

Names below are file stems. A row groups related code for navigation. It does not define module dependencies.

| Area | Routers (.py) | Services (.py) | Browser scripts (.js) |
|---|---|---|---|
| Shell and administration | health, auth, admin, platform, assistant | modules, audit, external/email, external/gemini | 00-ui-kit, 02-http-i18n, 03-core-auth, 04-platform, 08-team-assistant, 09-extensions |
| Contacts and daily work | dashboard, customers, leads, daily_queue | customer_detail, serializers_core, daily_queue | 05-dashboard-customers, 06-leads, 11-calendar, 12-daily-queue, 15-home |
| Direct credit | loans | financial_engine, serializers_lending | 01-financial-engine, 07-loans-payments, 09b-lending-extensions |
| Brokerage | broker | broker | 10-broker |
| Quotations and sales | commerce, sales | commerce, whatsapp_helper, sales, sales_pdf | 13-commerce, 14-sales |
| Setup and reporting | activation | activation | 16-activation |
| Private property pilot | real_estate | real_estate, estate_media, estate_opportunities, estate_referrals, estate_followups | 17-real-estate |

### Schema and documentation precedence

The single expected head is **029**. Revision 029 adds direct sales and sale-time line snapshots. Existing sales copy their linked quote lines. Direct sales use POST /api/commerce/sales with integer cents, quantities in hundredths, a per-line discount in cents and a retry key. Anonymous purchases require full payment. Repeat creates an editable draft with historical prices and no discounts. Revision 028 preserves resolved appointment times separately from pending reminders. Revision 027 tracks waived interest separately from cash and the original loan terms. Check [core/config.py](core/config.py), [core/schema_guard.py](core/schema_guard.py) and the migration chain together. Revision 019 added branding, 020 separated customer terms, 021 added commercial sales, 022 inventory, 023 media, 024 opportunities, 025 referrals and 026 follow-ups.

The [December 10 evidence](docs/EV_A2_2026-12-10.md) and [architecture proposal](docs/AI_AGENT_BLUEPRINT.md) describe an earlier baseline. Keep their historical values intact. For current behavior check the registered routes, module guards, migrations and tests. Update this index and the relevant acceptance guide when these contracts change.

## Key Environment Variables

| Variable | Required | Description |
|---|---|---|
| `DATABASE_URL` | Yes (prod) | Runtime SQLAlchemy connection string (PostgreSQL in production; SQLite in local dev). |
| `MIGRATION_DATABASE_URL` | For Alembic | Direct PostgreSQL connection string used by `alembic` (falls back to `DATABASE_URL`). |
| `ENVIRONMENT` | Recommended | `production` or `development`. Production enforces HTTPS cookies, strict `schema_guard`, and no dev email logs. |
| `RENDER` | Set by Render | `true` on Render deployments; enables production safety checks. |
| `RATE_LIMIT_HMAC_SECRET` | Yes (prod) | High-entropy secret (≥ 32 chars) for HMAC-hashed login rate-limit keys. |
| `GEMINI_API_KEY` | Optional | Google AI API key used by `services/external/gemini.py` (`google-genai`). |
| `GEMINI_MODEL` | Optional | Gemini model identifier (default: `gemini-2.5-flash`). |
| `CRM_TIMEZONE` | Optional | Local business timezone for call buckets, calendar dates, and collections (default: `America/Los_Angeles`). |
| `EMAIL_PROVIDER` | Optional | Transactional email provider for password reset (`NONE` fails closed in production). |
| `PASSWORD_RESET_BASE_URL` | Optional | Public base URL used to build password reset links. |

---

## Local Development

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-test.txt
$env:ENVIRONMENT = "development"
$env:RENDER = "false"
$env:DATABASE_URL = "sqlite:///./nura-local.sqlite3"
$env:MIGRATION_DATABASE_URL = $env:DATABASE_URL
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn main:app --reload
```

## Deployment and schema checks

Render builds with `pip install -r requirements.txt` and starts with
`alembic upgrade head && uvicorn main:app --host 0.0.0.0 --port 10000`.
The Render start command applies pending migrations before FastAPI runs the read-only
schema guard. The expected Alembic revision is `029`. Merging into `main` triggers a deployment.
Review the [operations guide](docs/OPERATIONS.md) before changing a schema, region or access rule.

## Tests

Use Python 3.12 with `requirements-test.txt` and a local Chrome or Chromium installation.
Run `python -m pytest -q` in a development shell with production variables removed.
Tests use ephemeral SQLite databases. Leave `NURA_TEST_POSTGRES_URL` unset except for
the isolated PostgreSQL test described in the operations guide. Use a fresh database per run.

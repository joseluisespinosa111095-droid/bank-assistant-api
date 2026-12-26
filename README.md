# NURA CRM · Product and repository contract

NURA is a multi-tenant CRM for managing contacts, appointments and follow-ups, with optional workflows for direct credit, brokerage, sales and private real estate inventory. FastAPI serves a Tailwind CSS and vanilla JavaScript SPA. SQLAlchemy and Alembic manage the PostgreSQL data model.

**Repository baseline** · 2026-12-26 · Alembic **034** · Customer 360 and visual catalog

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

### Daily workflows

- **Inicio** shows appointments, tasks and commercial totals. Sales use the sale date. Receipts use each payment date in the CRM time zone, including payments on older sales. Recent CRM activity is under Resultados for commercial teams.
- **Tu Día** groups follow-ups, upcoming collections and contacts inactive for 72 hours. Commercial installments and loan installments keep separate permissions and payment flows. WhatsApp opens an editable draft. Confirmation records a staff action and does not establish delivery.
- **Clientes** provides global search and a unified directory. Profiles retain past appointments, team activity and, when enabled, quotes, purchases, receipts and balances. Recording attendance never posts a payment.
- **Ventas** supports accepted quotes, direct purchases, repeat sales and partial payments. A walk-in purchase without a customer must be paid in full. Commercial payment plans require a customer.
- **NURA IA** provides a conversational assistant. The task queue uses business rules. Automatic WhatsApp dispatch and provider synchronization are outside this release.

### Inbox · INBOX-01, INBOX-02 and INT-04

- CORE teams can log customer messages manually in Inbox or open the channel history from a profile. Search by name, filter by state or channel and use the existing profile, booking, quote and sale flows subject to their usual permissions. Converted leads retain their original threads, accessible from the customer. Never join contacts by phone.
- An incoming entry requires a reply, a confirmed external send reopens the conversation, and an internal note preserves its state. Resolve and reopen explicitly. Notes are visible to the organization team. No polling, webhooks, delivery receipts, automatic import or scheduled sends. WhatsApp and email open external drafts only. Instagram and Messenger support manual records only.
- Owners manage WhatsApp and email templates with `{{cliente}}`, `{{negocio}}`, `{{servicio}}`, `{{fecha}}` and `{{hora}}`. The first two use contact and organization data. Review the other fields manually. Drafts remain in memory during the session. Authentication emails are separate.
- API under `/api/inbox`. Run `python -m pytest tests/test_inbox.py -q` and the regular PostgreSQL migration checks.

### INBOX-03 · WhatsApp test-number pilot

Off by default. An owner can open Integrations from Settings or Inbox. The pilot uses an isolated transcript, never a production phone, patient history or customer record. It does not onboard clients, import conversations, synchronize the commercial inbox or send scheduled messages. The server operator must verify the sender is a Meta test number and the recipient is a consenting tester before activation.

1. In a test environment upgrade to head. Create a Meta test sender and add one approved test recipient. Use a dedicated commercial test organization with CORE enabled. Verify the tenant ID, WABA ID, phone number ID and approved recipient digits independently.
2. Store WA_APP_SECRET and a distinct random WA_VERIFY_TOKEN (at least 24 characters each) in the secret manager. Restrict logs and suppress webhook query strings upstream. Never commit tokens, add them to the browser or paste them in support tickets.
3. Set WA_PILOT_BINDINGS as a secret JSON array. Each object requires tenant_id (positive integer), waba_id and phone_id (numeric strings), peer (international digits without plus). One binding per business, one business per test sender. Invalid configuration disables the pilot. Set WA_PILOT_ENABLED=true. Leave WA_PILOT_SEND unset for receive-only testing.
4. In Meta, verify the public HTTPS callback at /api/wa-pilot/webhook and subscribe the test account to messages. Only signed texts from the configured peer are recorded. Send from the approved phone and refresh Integrations. Check both the message and tenant isolation. The panel shows the last 50 events. Test text remains stored in the pilot table even after disabling the connection. Use synthetic data only.
5. For a controlled reply, configure WA_GRAPH_VERSION with a supported Graph API version including the v prefix. Set the binding's token to the scoped test access token and send to the JSON boolean true. Set WA_PILOT_SEND=true only for an authorized live test. Confirm manually. One attempt is permitted for the latest inbound text within 24 hours. No automatic retries on timeouts or ambiguous results. Refresh for delivery and read receipts. Acceptance does not imply delivery. A new incoming message is required after a failed or unresolved attempt.
6. Disable WA_PILOT_SEND first, then WA_PILOT_ENABLED, revoke test credentials and unsubscribe the test webhook when done. Turning off the integration does not delete data. No Meta developer approval or production coexistence is implied by a passing test suite.

Run `python -m pytest tests/test_wa_pilot.py -q` with mocked delivery and synthetic fixtures. The implementation follows [Meta verification](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/create-webhook-endpoint) and [delivery status events](https://developers.facebook.com/documentation/business-messaging/whatsapp/webhooks/reference/messages/status).

### NURA Intelligence · INT-01 through INT-03

- [Priority rules](services/intelligence.py) rank existing tasks and read-only suggestions. An appointment within one hour leads, followed by a recent attended visit linked to an accepted quote without a sale, overdue tasks, overdue installments and other accepted quotes. A linked visit must match the quote reference and contact in the same organization within seven days. Amounts do not determine priority.
- `GET /api/daily-queue` retains the source queues and returns ordered keys, reasons, suggestions and a summary. Due tasks take precedence over duplicate inactivity reminders. Moving a task to the end lasts for the current session and changes neither the appointment nor the underlying reminder. The default filter restores on reload.
- `GET /api/daily-queue?brief=true` returns counts, the top reason and the total of accepted quotes without linked sales in MXN cents. This is potential business, not receivables or cash. Inicio refreshes this summary when dashboard data loads.
- `GET /api/directory/{kind}/{id}` returns at most one recommendation. The profile can open appointments, rebooking, history, quotes, sale review or installment review. A missed visit suggests rebooking for up to seven days when no later interaction or replacement appointment is present. Financial actions keep existing role checks and confirmation flows.
- No scheduled jobs, schema changes, automatic messages, changes to sales or calls to Gemini are involved. Run `python -m pytest tests/test_intelligence.py -q` for priority, tenant isolation, settlement and browser checks.

### Follow-up and cash reconciliation · INT-05 / INT-06 / FIN-01

- Review and edit a bilingual, rule-based draft from an active profile. Copy or open WhatsApp manually. No generation API, auto-send, internal notes or inferred delivery.
- Tu Día flags open quotes expiring today through three days ahead (explicit optional date, never parsed from terms), attended visits in the last 14 days without a next step or later purchase, and return opportunities 90–180 days after the last sale. Suggestions are read-only. Existing follow-ups take precedence.
- Ventas → Corte de caja uses the CRM day and MXN cents, across the business. Includes commercial receipts on older sales. Pending is the balance on today's sales only. Count cash net of opening float. Cashiers may save cumulative, audited snapshots and browse history. Later transactions permit a new revision. Never add revisions together. No automatic cash movement or loan collections.

### Commercial follow-up · INT-07–09 / CRM-01–02 / ONB-01 / UX-01

- Inicio displays a daily summary and opens the most relevant task group. Tu Día segments current tasks by action, including quotes and reconnecting. Counts are tasks, not unique clients or revenue forecasts. An expiring quote already listed keeps a single card.
- Defaults above apply until an owner changes Tu Día → Ajustar seguimientos (CORE + COMMERCE). Set expiry notice (0–30 days), visit lookback (1–30 days) and inactivity before outreach (30–365 days, followed by a 90-day window). Revision checks protect against stale edits. Settings apply to the entire tenant. No messages are sent or scheduled, and no appointment changes automatically.
- The setup guide shows progress and the next action. A suggested draft is always editable. Review the contact and consent before sharing.

### Visual catalog

Open **Catálogo** from the sidebar, Cotizaciones or Ventas. Search active products and services by name or description, then filter by type. Each entry shows its MXN price and an optional photo. Editing and deactivating an item preserve existing quotes and recorded sales.

Owners, sales agents and credit advisors can manage items. Operations officers have read access. All routes require COMMERCE and use the authenticated organization. The browser accepts JPEG, PNG or WebP up to 12 MB, scales to 960 px and sends a Base64 JPEG. The server validates and re-encodes a metadata-free JPEG up to 760 px. The item list returns `has_photo` and loads images separately as needed.

| Operation | Contract |
|---|---|
| Create | `POST /api/commerce/items` accepts optional `photo_base64` without a data URL prefix |
| Edit | `PATCH /api/commerce/items/{id}` preserves an omitted photo, replaces a supplied photo and clears it on explicit null |
| Read photo | `GET /api/commerce/items/{id}/photo` returns a private JPEG or 404 for missing, inactive or cross-organization items |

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
| [db_config.py](db_config.py), [models.py](models.py), [alembic/versions](alembic/versions) | Connection settings, ORM and migrations 001–034 |
| [routers](routers) | HTTP endpoints. Calendar lives in leads, sales under /api/commerce |
| [services](services), [services/external](services/external) | Domain rules, serializers, audit and provider adapters |
| [static/css](static/css), [static/js](static/js) | app.css and real-estate.css, directory.css, inbox.css, integrations.css, scripts 00–20 including 09b |
| [tests](tests), [scripts](scripts), [.github/workflows](.github/workflows) | Regression tests, health and recovery checks, CI |

### Code index

Names below are file stems. A row groups related code for navigation. It does not define module dependencies.

| Area | Routers (.py) | Services (.py) | Browser scripts (.js) |
|---|---|---|---|
| Shell and administration | health, auth, admin, platform, assistant | modules, audit, external/email, external/gemini | 00-ui-kit, 02-http-i18n, 03-core-auth, 04-platform, 08-team-assistant, 09-extensions |
| Contacts and daily work | dashboard, directory, customers, leads, daily_queue | customer_detail, serializers_core, daily_queue | 05-dashboard-customers, 06-leads, 11-calendar, 12-daily-queue, 15-home, 18-directory |
| Direct credit | loans | financial_engine, serializers_lending | 01-financial-engine, 07-loans-payments, 09b-lending-extensions |
| Brokerage | broker | broker | 10-broker |
| Quotations and sales | commerce, sales | commerce, whatsapp_helper, sales, sales_pdf | 13-commerce, 14-sales |
| Setup and reporting | activation | activation | 16-activation |
| Private property pilot | real_estate | real_estate, estate_media, estate_opportunities, estate_referrals, estate_followups | 17-real-estate |

### Schema and documentation precedence

The single expected head is **034**. Revision 034 adds optional per-business reminder settings. Downgrade discards these preferences. Revision 033 adds optional quote validity and commercial cash closes. Downgrade removes both, including historical closes. Back up before rollback. Revision 032 adds wa_pilot_messages. Downgrading drops the isolated test transcript. Revision 031 creates inbox_threads, inbox_messages and inbox_templates. Downgrading 031 deletes their history and templates. Back up before rollback. Revision 030 adds a nullable, deferred JPEG column to commerce_items. Existing entries have no photo. Downgrading drops those images, so back up first. Revision 029 adds direct sales and sale-time line snapshots. Existing sales copy their linked quote lines. Direct sales use POST /api/commerce/sales with integer cents, quantities in hundredths, a per-line discount in cents and a retry key. Anonymous purchases require full payment. Repeat creates an editable draft with historical prices and no discounts. Revision 028 preserves resolved appointment times separately from pending reminders. Revision 027 tracks waived interest separately from cash and the original loan terms. Check [core/config.py](core/config.py), [core/schema_guard.py](core/schema_guard.py) and the migration chain together. Revision 019 added branding, 020 separated customer terms, 021 added commercial sales, 022 inventory, 023 media, 024 opportunities, 025 referrals and 026 follow-ups.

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
| `EMAIL_PROVIDER` | Optional | Leave unset or use `NONE` for assisted reset. Set `RESEND` only after setup. |
| `PASSWORD_RESET_BASE_URL` | With Resend | Trusted HTTPS origin of the app, e.g. `https://nura-crm-oregon.onrender.com`. No paths or query parameters. |
| `RESEND_FROM_EMAIL` | With Resend | Single sender address on a verified domain, without a display name. |
| `RESEND_API_KEY` | With Resend | Sending key stored only as a server-side secret. |

### Activating password recovery by email

1. Keep the provider disabled until the sending domain is ready. The application can stay on Render. The sender and app domains serve different purposes.
2. Verify a sending subdomain in Resend using its DNS instructions. Disable open and click tracking for recovery messages. Create a sending-only key restricted to that domain.
3. Configure the origin, sender and secret in Render, then enable the provider last. Never put a key or recovery link in source control or support logs.
4. Check `GET /api/auth/recovery-mode` and use a controlled test account to verify receipt, opening the link, changing the password and rejection of a reused link. The capability check validates local settings only. API acceptance does not establish inbox delivery.
5. To roll back, set `EMAIL_PROVIDER=NONE` and restart. Assisted reset remains available. No migration is required.

Resend links use a URL fragment to keep the token out of the initial HTTP request. The login page also accepts existing administrator links. Links expire after 30 minutes. Delivery runs after the generic response in an in-process task with a separate database session. It is best effort, with bounded HTTP timeouts and no automatic retries. A process restart may interrupt a request. On failure, request another link or contact an administrator. The integration covers password recovery only.

Run `python -m pytest tests/test_resend_recovery.py -q` for simulated delivery tests. These tests do not send email.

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
schema guard. The expected Alembic revision is `034`. Merging into `main` triggers a deployment.
Review the [operations guide](docs/OPERATIONS.md) before changing a schema, region or access rule.

## Tests

Use Python 3.12 with `requirements-test.txt` and a local Chrome or Chromium installation.
Run `python -m pytest -q` in a development shell with production variables removed.
Tests use ephemeral SQLite databases. Leave `NURA_TEST_POSTGRES_URL` unset except for
the isolated PostgreSQL test described in the operations guide. Use a fresh database per run.

# NURA CRM

NURA helps teams capture inquiries, turn quotes into sales and follow up with customers after a visit or purchase. Each organization has its own contacts, records, permissions and enabled modules.

**[Release #33](https://github.com/joseluisespinosa111095-droid/bank-assistant-api/pull/33) · 2026-12-26 · Alembic `034`**

[Guía rápida](#guía-rápida) · [Modules](#what-is-available) · [Local setup](#local-development) · [Deployment](#deployment-and-schema-checks) · [Tests](#tests)

## Guía rápida

1. **Inicio → Tu Día.** Revisa la primera recomendación. El botón abre el grupo de pendientes correspondiente. Los contadores representan tareas y un cliente puede tener varias.
2. **Clientes → Perfil.** Busca al cliente o crea su registro. En **Citas** puedes consultar visitas anteriores. Marcar una cita como atendida conserva el historial. El cobro se registra por separado.
3. **Cotizaciones.** Agrega productos o servicios del catálogo. La fecha de seguimiento indica cuándo contactar al cliente. **Válida hasta** indica cuándo vence la propuesta y es opcional.
4. **Ventas.** Registra una venta desde una cotización aceptada o usa **Nueva venta** para vender directamente. Si vendes sin identificar al cliente, cobra el importe completo. Para registrar un abono, abre **Registrar pago** desde el perfil.
5. **Tu Día → Retomar contacto.** Revisa el motivo, prepara el mensaje y edítalo antes de copiarlo o abrir WhatsApp. El envío es manual.

Para ajustar los avisos del equipo, abre **Tu Día → Ajustar seguimientos** con la cuenta del dueño. Para conciliar los cobros del negocio, abre **Ventas → Corte de caja**. Ambas funciones requieren el módulo comercial.

## Technical overview

FastAPI serves a Tailwind CSS and vanilla JavaScript SPA. SQLAlchemy and Alembic manage PostgreSQL in production. The sections below cover feature access, integration boundaries and operating procedures.

- [Pilot acceptance journeys (ES, schema 026)](docs/HAPPY_PATHS.md)
- [Private real estate operating rules (ES)](docs/REAL_ESTATE_PILOT.md)
- [Release, backup and recovery (schema 026)](docs/OPERATIONS.md)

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

### Commercial follow-up

**Inicio** shows appointments and a daily summary. **Tu Día** orders tasks by urgency, explains the recommendation and lets the team narrow the list to quotes, outreach, collections or scheduled work. Moving an item to the end affects the current session only. **Resultados** includes recent CRM activity.

[Priority rules](services/intelligence.py) run when data loads. A meeting within an hour takes priority. An attended visit can raise the priority of an accepted quote without a sale when the contact, quote reference and organization match within seven days. A missed visit can prompt rebooking for up to seven days. These rules and editable profile drafts work without Gemini. **NURA IA** is the separate conversational assistant.

#### Reminder settings

Owners with CORE and COMMERCE can change these values for their entire organization. Businesses without saved settings use the defaults.

| Setting in days | Default | Allowed | When the reminder appears |
|---|---:|---:|---|
| `expiry_days` | 3 | 0–30 | An open quote has an explicit `valid_until` date from today through the notice window. Zero means the expiry date only. Free-text terms are never parsed. |
| `visit_days` | 14 | 1–30 | The latest attended visit falls within the lookback period and there is no pending follow-up or later sale. |
| `return_days` | 90 | 30–365 | The last purchase reaches the inactivity threshold. The suggestion window lasts another 90 days. Recent receipts and later recorded interactions can suppress it. |

For example, a threshold of 180 days gives a return window of 180–270 days after purchase. Existing tasks can take precedence. An open quote already in the queue keeps one card when it nears expiry. The separate 72-hour inactivity filter remains available. These rules never schedule messages, change appointments or post payments.

| Endpoint | Contract |
|---|---|
| `GET /api/daily-queue` | Source queues, ordered priorities, reasons, suggestions and summary. Includes `reminders` for commercial teams. |
| `GET /api/daily-queue?brief=true` | Counts, top reason and accepted quote value without linked sales in MXN cents. This value represents potential sales. |
| `POST /api/daily-queue/reminders` | Owner only. Submit the three integer settings, current `revision` and CSRF header. Refresh after HTTP 409 to review another editor’s changes. |
| `GET /api/directory/{kind}/{id}` | Contact profile with at most one recommended next action. Existing role checks apply to sales and collections. |

### Sales and daily cash reconciliation

A won quote still needs a sale record. Direct sales use `POST /api/commerce/sales` with integer MXN cents, quantities in hundredths, a per-line discount in cents and a retry key. Repeating a sale creates an editable draft with historical prices and no discounts. Payment plans require a customer.

**Ventas → Corte de caja** covers commercial payments across the organization for the current day in `CRM_TIMEZONE`. Owners, credit advisors and operations officers can review and save closes. Sales agents cannot access them.

- **Total cobrado** includes cash, cards, transfers and other receipts dated today, including payments on earlier sales. Loan collections are separate.
- **Saldo pendiente** covers outstanding balances on sales made today. For example, a $500 payment on an older sale adds $500 to receipts and leaves this figure unchanged.
- **Diferencia** equals counted cash excluding the opening float minus recorded cash receipts. Review the difference before confirming.
- **Historial** preserves the operator, timestamp, amounts and revision. A later transaction permits another cumulative close. Use the latest revision for that day. Adding revisions together double-counts receipts.

Read `GET /api/commerce/cash-close` before submitting `POST /api/commerce/cash-close` with `day`, `revision`, `counted`, `expected` (the returned amounts) and the CSRF header. Refresh on HTTP 409. Browse previous snapshots with `GET /api/commerce/cash-close/history` and the optional `before` ID. Saving a close leaves sales and payments unchanged.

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

### Integration boundaries

| Workflow | Behavior |
|---|---|
| Profile and Inbox drafts | Staff review and send externally. Opening WhatsApp or recording a manual confirmation does not verify delivery. |
| WhatsApp Cloud API | Isolated test-number pilot only, disabled by default. A passing test suite does not establish live delivery. |
| Resend | Optional password recovery only. See [email setup](#activating-password-recovery-by-email). |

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
| Contacts and daily work | dashboard, directory, customers, leads, daily_queue | customer_detail, serializers_core, daily_queue, intelligence | 05-dashboard-customers, 06-leads, 11-calendar, 12-daily-queue, 15-home, 18-directory |
| Direct credit | loans | financial_engine, serializers_lending | 01-financial-engine, 07-loans-payments, 09b-lending-extensions |
| Brokerage | broker | broker | 10-broker |
| Quotations and sales | commerce, sales | commerce, whatsapp_helper, sales, sales_pdf, cash_close | 13-commerce, 14-sales |
| Inbox and test messaging | inbox, wa_pilot | Channel logic in routers | 19-inbox, 20-integrations |
| Setup and reporting | activation | activation | 16-activation |
| Private property pilot | real_estate | real_estate, estate_media, estate_opportunities, estate_referrals, estate_followups | 17-real-estate |

### Schema and documentation precedence

The single expected head is **034**. Check [core/config.py](core/config.py), [core/schema_guard.py](core/schema_guard.py) and [the migration chain](alembic/versions) together. Back up the database and verify restoration before a downgrade.

| Revision | Change | Data removed on downgrade |
|---|---|---|
| [034](alembic/versions/034_follow_up_rules.py) | Per-business reminder settings | Saved preferences |
| [033](alembic/versions/033_cash_closes.py) | Quote validity and commercial cash closes | Validity dates and close history |
| [032](alembic/versions/032_wa_pilot.py) | Isolated test messaging | Test transcript |
| [031](alembic/versions/031_inbox.py) | Inbox threads, messages and templates | Conversation history and templates |
| [030](alembic/versions/030_catalog_photos.py) | Optional catalog JPEGs | Catalog photos |

Earlier milestones include branding (019), customer terms (020), commercial sales (021), real estate inventory through follow-ups (022–026), waived loan interest (027), appointment history (028) and direct sales with line snapshots (029).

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
`alembic upgrade head && python -m scripts.check_private_db && uvicorn main:app --host 0.0.0.0 --port 10000`.
Render applies pending migrations and runs the private database check before FastAPI validates the schema at startup. After deployment, verify the commit in Render and check `GET /api/health` for HTTP 200. The expected Alembic revision is `034`. Merging into `main` triggers a deployment.
Use the current schema and startup command above when consulting the older [operations guide](docs/OPERATIONS.md) before changing a schema, region or access rule.

## Tests

Use Python 3.12 with `requirements-test.txt` and a local Chrome or Chromium installation.
Run `python -m pytest -q` in a development shell with production variables removed.
Tests use ephemeral SQLite databases. Leave `NURA_TEST_POSTGRES_URL` unset except for
the isolated PostgreSQL test described in the operations guide. Use a fresh database per run.


For focused regression checks on commercial follow-up, drafts, permissions and closes, run the following from the repository root.

```sh
python -m pytest -q tests/test_intelligence.py tests/test_follow_up_rules.py tests/test_recovery_and_close.py
```

The [release test run](https://github.com/joseluisespinosa111095-droid/bank-assistant-api/actions/runs/51985900103) passed 241 SQLite and browser tests plus 3 PostgreSQL checks. The workflow also verified a logical backup against a fresh database.

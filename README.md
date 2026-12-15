# NURA CRM (`bank-assistant-api`)

Multi-tenant SaaS CRM platform for financial institutions, direct lenders, and credit brokers built with **FastAPI**, **SQLAlchemy**, **Alembic**, **PostgreSQL**, and a modular **Tailwind CSS / Vanilla JS** SPA.

---

## Architecture & Modular Verticals

NURA enforces strict tenant isolation (composite `(tenant_id, ...)` foreign keys, atomic per-tenant sequences, and server-side RBAC + CSRF protection) with dynamically assignable verticals controlled per organization via `tenant_modules` and `require_module(...)`:

| Module | Scope | Description |
|---|---|---|
| **`CORE`** | Mandatory on all commercial tenants | Leads & commercial pipeline, visual calendar (calls & in-person appointments), customers directory, KYC document storage, team RBAC, append-only audit trail, and NURA AI Assistant (`google-genai`). |
| **`LENDING`** | Assignable (`CORE` required) | Direct credit origination (`LN-`), cent-exact flat/declining amortization engine, waterfall payment ledger (`PAY-`) with LIFO reversals, collections queue, and strict legal `lending_entity_name` contract printing. |
| **`BROKER`** | Assignable (`CORE` required) | Multi-lender credit brokerage: partner lender catalog, brokerage cases (`BRK-`), parallel lender submissions & offer comparison, single-offer selection, atomic funding + commission generation (`COM-`), and decoupled KPIs. |
| **`PLATFORM`** | System tenant (`slug="platform"`, `SUPERADMIN`) | Tenant onboarding, organization status control, module entitlement management (`GET /api/platform/modules`, `PATCH /api/platform/tenants/{id}/modules`), and platform-scoped audit trail. Never accesses commercial tenant data. |
| **`COMMERCE`** | Assignable | Item catalog, quotes and delivery workflows. |

`FINANCING` depends on COMMERCE and CORE and remains unassignable.

### Project Structure

```text
core/             # Config, security (PBKDF2/bcrypt, CSRF, rate limits), schema_guard, utils
dependencies/     # FastAPI auth, RBAC, tenant & require_module guards, DB session provider
routers/          # HTTP routers (auth, admin, customers, leads, loans, broker, commerce, daily_queue, dashboard, assistant, platform)
schemas/          # Pydantic v2 request contracts
services/         # HTTP-agnostic domain services (broker, modules, financial_engine, audit, customer_detail, serializers_*)
services/external/# External providers: Gemini AI (google-genai) & transactional email interface
alembic/          # Versioned database migrations (001 .. 019)
static/           # Modular frontend assets (CSS + JS 00..13) served by index.html
tests/            # Automated pytest suite (API, migrations, multi-tenant, AST purity, headless Chrome UI)
```

---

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
| `CRM_TIMEZONE` | Optional | Local business timezone for call buckets, calendar dates, and collections (default: `America/Mexico_City`). |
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
schema guard. The expected Alembic revision is `019`. Merging into `main` triggers a deployment.
Review the [operations guide](docs/OPERATIONS.md) before changing a schema, region or access rule.

## Tests

Use Python 3.12 with `requirements-test.txt` and a local Chrome or Chromium installation.
Run `python -m pytest -q` in a development shell with production variables removed.
Tests use ephemeral SQLite databases. Leave `NURA_TEST_POSTGRES_URL` unset except for
the isolated PostgreSQL test described in the operations guide. Use a fresh database per run.

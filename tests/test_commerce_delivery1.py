"""Tests for NURA ENTREGA 1 — Flujo Comercial Mínimo (CORE + COMMERCE, zero migrations).

Covers:
1. Frictionless lead creation with ONLY Name + Phone (omitting financial product_interest -> 'General',
   requested_amount_cents == 0) + backwards compatibility for Personal Loan / Business Loan.
2. Cross-table phone deduplication (active leads + customers within same tenant_id) returning 409
   with minimal tenant-safe payload `{code: 'DUPLICATE_PHONE', existing_contact: {...}}` and ZERO
   cross-tenant data leakage.
3. Strict 3-event WhatsApp lifecycle (`whatsapp_prepared`, `whatsapp_open_requested`,
   `whatsapp_send_confirmed`) across Commerce Quotes & Daily Queue:
   - `prepared` / `open_requested` / `/nudge` NEVER advance cadence, last_contact_at, quote status, or next_action_at.
   - `send_confirmed` logs effective follow-up in FollowUpLogModel (never mixed with AuditLogModel) and
     advances lead cadence_step while keeping agreed next_action_at.
4. CORE <-> COMMERCE architectural boundary (AST + zero circular imports):
   - `services/daily_queue.py` does NOT import `CommerceQuoteModel` or `CommerceQuoteItemModel`.
   - `services/commerce.py` does NOT import `services/daily_queue.py`.
   - `POST /api/daily-queue/deal/{id}/result` does NOT overwrite `quote.notes` and emits `COMMERCE_QUOTE_UPDATED`.
5. Commercial closure (`closed_won` / `closed_lost`) clears `next_action_at = None`, removes deal from
   Tu Dia en NURA, enables voluntary 1-click lead conversion, and works 100% in CORE+COMMERCE without LENDING.
"""
import ast
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

os.environ["ENVIRONMENT"] = "development"
os.environ["RENDER"] = "false"
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("RATE_LIMIT_HMAC_SECRET", "test-secret-key-at-least-32-chars-long-abc123")

import main
from core.utils import normalize_phone_number
from models import (
    AuditLogModel,
    CommerceQuoteModel,
    CustomerModel,
    FollowUpLogModel,
    LeadModel,
    TenantModel,
    TenantModuleModel,
    UserModel,
)
from services.modules import ensure_tenant_sequences_for_modules


def _clean_env(extra: dict | None = None) -> dict:
    env = {
        k: v
        for k, v in os.environ.items()
        if k not in ("DATABASE_URL", "MIGRATION_DATABASE_URL", "RENDER", "ENVIRONMENT")
    }
    env["PYTHONPATH"] = str(REPO_ROOT)
    env["RENDER"] = "false"
    env["ENVIRONMENT"] = "development"
    env["RATE_LIMIT_HMAC_SECRET"] = "test-secret-key-at-least-32-chars-long-abc123"
    if extra:
        env.update(extra)
    return env


def _run_alembic(args: list[str], db_url: str) -> subprocess.CompletedProcess:
    env = _clean_env({"MIGRATION_DATABASE_URL": db_url, "DATABASE_URL": db_url})
    return subprocess.run(
        [sys.executable, "-B", "-m", "alembic", *args],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )


def _make_sqlite_engine(db_path: Path):
    eng = create_engine(
        f"sqlite:///{db_path.as_posix()}",
        connect_args={"check_same_thread": False, "timeout": 15},
    )

    @event.listens_for(eng, "connect")
    def _configure_sqlite(dbapi_conn, _):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA busy_timeout=10000")
        cur.close()

    return eng


def _extract_imports(py_file: Path) -> set[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imports.add(node.module)
            for alias in node.names:
                imports.add(f"{node.module}.{alias.name}")
    return imports


@pytest.fixture(scope="module")
def d1_template_db(tmp_path_factory) -> Path:
    tmpl_dir = tmp_path_factory.mktemp("commerce_d1_template")
    tmpl_db = tmpl_dir / "template_020.db"
    db_url = f"sqlite:///{tmpl_db.as_posix()}"
    res = _run_alembic(["upgrade", "head"], db_url)
    assert res.returncode == 0, f"Alembic upgrade head failed:\n{res.stdout}\n{res.stderr}"
    return tmpl_db


@pytest.fixture()
def d1_env(d1_template_db: Path, tmp_path: Path):
    db_file = tmp_path / "d1_case.db"
    shutil.copy2(d1_template_db, db_file)
    eng = _make_sqlite_engine(db_file)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=eng)

    db = SessionLocal()
    try:
        pw_hash = main.pwd_context.hash("StrongPass123!")

        # Tenant A: CORE + COMMERCE (NO LENDING!)
        t_a = TenantModel(name="Taller Norte", slug="taller-norte", is_active=True)
        db.add(t_a)
        db.flush()
        db.add_all([
            TenantModuleModel(tenant_id=t_a.id, module_code="CORE", is_enabled=True),
            TenantModuleModel(tenant_id=t_a.id, module_code="COMMERCE", is_enabled=True),
        ])
        ensure_tenant_sequences_for_modules(db, t_a.id, ["CORE", "COMMERCE"])
        u_a = UserModel(
            tenant_id=t_a.id,
            email="ventas@tallernorte.mx",
            full_name="Carlos Ventas",
            password_hash=pw_hash,
            role="OWNER_ADMIN",
            is_superadmin=False,
            is_active=True,
        )

        # Tenant B: CORE + COMMERCE (separate tenant for multi-tenant isolation)
        t_b = TenantModel(name="Clinica Sur", slug="clinica-sur", is_active=True)
        db.add(t_b)
        db.flush()
        db.add_all([
            TenantModuleModel(tenant_id=t_b.id, module_code="CORE", is_enabled=True),
            TenantModuleModel(tenant_id=t_b.id, module_code="COMMERCE", is_enabled=True),
        ])
        ensure_tenant_sequences_for_modules(db, t_b.id, ["CORE", "COMMERCE"])
        u_b = UserModel(
            tenant_id=t_b.id,
            email="ventas@clinicasur.mx",
            full_name="Laura Clinica",
            password_hash=pw_hash,
            role="OWNER_ADMIN",
            is_superadmin=False,
            is_active=True,
        )

        # Tenant C: CORE-only (NO COMMERCE, NO LENDING)
        t_c = TenantModel(name="Despacho Core", slug="despacho-core", is_active=True)
        db.add(t_c)
        db.flush()
        db.add(TenantModuleModel(tenant_id=t_c.id, module_code="CORE", is_enabled=True))
        ensure_tenant_sequences_for_modules(db, t_c.id, ["CORE"])
        u_c = UserModel(
            tenant_id=t_c.id,
            email="owner@despachocore.mx",
            full_name="Ana Core",
            password_hash=pw_hash,
            role="OWNER_ADMIN",
            is_superadmin=False,
            is_active=True,
        )

        db.add_all([u_a, u_b, u_c])
        db.flush()

        # Existing Customer in Tenant A for cross-table dedup checks
        cust_a = CustomerModel(
            tenant_id=t_a.id,
            customer_number="CUST-90001",
            full_legal_name="Rosa Maria Cliente",
            first_name="Rosa Maria",
            last_name="Cliente",
            phone_primary="5544332211",
            phone_primary_normalized=normalize_phone_number("5544332211"),
            status="ACTIVE",
            owner_user_id=u_a.id,
            created_by_user_id=u_a.id,
        )
        db.add(cust_a)
        db.commit()

        env_info = {
            "SessionLocal": SessionLocal,
            "t_a": t_a.id,
            "t_b": t_b.id,
            "t_c": t_c.id,
            "u_a": u_a.id,
            "u_b": u_b.id,
            "u_c": u_c.id,
            "cust_a_id": cust_a.id,
        }
    finally:
        db.close()

    def _override_get_db():
        s = SessionLocal()
        try:
            yield s
        finally:
            s.close()

    main.app.dependency_overrides[main.get_db] = _override_get_db
    try:
        yield env_info
    finally:
        main.app.dependency_overrides.clear()
        eng.dispose()


def _login(email: str) -> tuple[TestClient, dict]:
    client = TestClient(main.app, base_url="http://localhost:8000")
    res = client.post(
        "/api/auth/login",
        json={"email": email, "password": "StrongPass123!"},
        headers={"Origin": "http://localhost:8000"},
    )
    assert res.status_code == 200, res.text
    csrf = client.cookies.get("csrf_token")
    assert csrf
    return client, {"X-CSRF-Token": csrf, "Origin": "http://localhost:8000"}


def test_01_ast_core_commerce_boundary_and_zero_circular_imports():
    """Verify CORE daily_queue never imports CommerceQuote models and zero circular imports exist."""
    dq_file = REPO_ROOT / "services" / "daily_queue.py"
    comm_file = REPO_ROOT / "services" / "commerce.py"
    wa_file = REPO_ROOT / "services" / "whatsapp_helper.py"

    dq_imports = _extract_imports(dq_file)
    comm_imports = _extract_imports(comm_file)
    wa_imports = _extract_imports(wa_file)

    # 1. services/daily_queue.py MUST NOT import CommerceQuoteModel or CommerceQuoteItemModel
    assert not any("CommerceQuoteModel" in imp or "CommerceQuoteItemModel" in imp for imp in dq_imports), dq_imports
    dq_src = dq_file.read_text(encoding="utf-8")
    assert "CommerceQuoteModel" not in dq_src
    assert "CommerceQuoteItemModel" not in dq_src

    # 2. services/commerce.py MUST NOT import services.daily_queue (no circular import!)
    assert not any("daily_queue" in imp for imp in comm_imports), comm_imports

    # 3. services/whatsapp_helper.py is pure stdlib (no services, models, fastapi)
    for forbidden in ("services", "models", "fastapi", "starlette", "sqlalchemy"):
        assert not any(imp == forbidden or imp.startswith(f"{forbidden}.") for imp in wa_imports), wa_imports

    # 4. Verify runtime clean import in both directions without cycles
    import importlib
    importlib.import_module("services.whatsapp_helper")
    importlib.import_module("services.commerce")
    importlib.import_module("services.daily_queue")


def test_02_frictionless_lead_creation_and_cross_table_dedup_isolation(d1_env):
    """Lead creation works with Name + Phone only, deduplicates across leads & customers, and isolates tenants."""
    c_a, h_a = _login("ventas@tallernorte.mx")
    c_b, h_b = _login("ventas@clinicasur.mx")

    # 1. Create lead with ONLY Name + Phone (omitting product_interest & requested_amount)
    r_create = c_a.post(
        "/api/leads",
        json={
            "first_name": "Diego",
            "last_name": "Morales",
            "phone_primary": "55 9000 1122",
        },
        headers=h_a,
    )
    assert r_create.status_code == 200, r_create.text
    lead_a = r_create.json()
    assert lead_a["product_interest"] == "General"
    assert lead_a["requested_amount_cents"] == 0
    assert lead_a["full_name"] == "Diego Morales"

    # Backwards compatibility: Personal Loan still accepted cleanly
    r_compat = c_a.post(
        "/api/leads",
        json={
            "first_name": "Elena",
            "last_name": "Vargas",
            "phone_primary": "55 9000 3344",
            "product_interest": "Personal Loan",
            "requested_amount_pesos": 25000,
        },
        headers=h_a,
    )
    assert r_compat.status_code == 200, r_compat.text
    assert r_compat.json()["product_interest"] == "Personal Loan"
    assert r_compat.json()["requested_amount_cents"] == 2500000

    # 2. Duplicate phone against ACTIVE lead in same tenant -> 409 DUPLICATE_PHONE minimal payload
    r_dup_lead = c_a.post(
        "/api/leads",
        json={
            "first_name": "Otro",
            "last_name": "Nombre",
            "phone_primary": "(55) 9000-1122",
        },
        headers=h_a,
    )
    assert r_dup_lead.status_code == 409, r_dup_lead.text
    detail_lead = r_dup_lead.json()["detail"]
    assert detail_lead["code"] == "DUPLICATE_PHONE"
    existing_l = detail_lead["existing_contact"]
    assert set(existing_l.keys()) == {"contact_type", "id", "code", "name", "phone"}
    assert existing_l["contact_type"] == "lead"
    assert existing_l["id"] == lead_a["id"]
    assert existing_l["code"] == lead_a["lead_number"]
    assert existing_l["name"] == "Diego Morales"

    # 3. Duplicate phone against EXISTING CUSTOMER in same tenant -> 409 DUPLICATE_PHONE
    r_dup_cust = c_a.post(
        "/api/leads",
        json={
            "first_name": "Rosa",
            "last_name": "Duplicada",
            "phone_primary": "55-4433-2211",
        },
        headers=h_a,
    )
    assert r_dup_cust.status_code == 409, r_dup_cust.text
    detail_cust = r_dup_cust.json()["detail"]
    assert detail_cust["code"] == "DUPLICATE_PHONE"
    existing_c = detail_cust["existing_contact"]
    assert set(existing_c.keys()) == {"contact_type", "id", "code", "name", "phone"}
    assert existing_c["contact_type"] == "customer"
    assert existing_c["id"] == d1_env["cust_a_id"]
    assert existing_c["code"] == "CUST-90001"
    assert existing_c["name"] == "Rosa Maria Cliente"

    # 4. Strict multi-tenant isolation: Tenant B CAN register the exact same phones (lead & customer)
    r_b1 = c_b.post(
        "/api/leads",
        json={"first_name": "Diego", "last_name": "Sur", "phone_primary": "55 9000 1122"},
        headers=h_b,
    )
    assert r_b1.status_code == 200, r_b1.text
    r_b2 = c_b.post(
        "/api/leads",
        json={"first_name": "Rosa", "last_name": "Sur", "phone_primary": "55 4433 2211"},
        headers=h_b,
    )
    assert r_b2.status_code == 200, r_b2.text


def test_03_three_event_whatsapp_lifecycle_strict_semantics_and_log_separation(d1_env):
    """Verify prepared -> open_requested -> send_confirmed semantics across Commerce & Daily Queue."""
    c_a, h_a = _login("ventas@tallernorte.mx")
    c_b, h_b = _login("ventas@clinicasur.mx")
    c_c, h_c = _login("owner@despachocore.mx")
    SessionLocal = d1_env["SessionLocal"]

    # Create lead + quote in Tenant A (CORE + COMMERCE, NO LENDING)
    r_ld = c_a.post(
        "/api/leads",
        json={"first_name": "Mateo", "last_name": "Luna", "phone_primary": "5581112233"},
        headers=h_a,
    )
    assert r_ld.status_code == 200, r_ld.text
    lead_id = r_ld.json()["id"]

    due_now = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    r_q = c_a.post(
        "/api/commerce/quotes",
        json={
            "lead_id": lead_id,
            "status": "quoted",
            "next_action_at": due_now,
            "notes": "Garantia 12 meses incluida. Precio valido 7 dias.",
            "items": [
                {"description": "Servicio mayor automotriz", "quantity": 1, "unit_price": 4500.0},
            ],
        },
        headers=h_a,
    )
    assert r_q.status_code == 201, r_q.text
    quote = r_q.json()
    quote_id = quote["id"]
    orig_next_action = quote["next_action_at"]

    # Step 1: whatsapp_prepared on quote
    r_prep = c_a.post(
        f"/api/commerce/quotes/{quote_id}/whatsapp-events",
        json={"event": "whatsapp_prepared", "template_mode": "share"},
        headers=h_a,
    )
    assert r_prep.status_code == 200, r_prep.text
    prep_data = r_prep.json()
    assert prep_data["event"] == "whatsapp_prepared"
    assert prep_data["status"] == "quoted"
    assert quote["quote_number"] in prep_data["message"]
    assert prep_data["whatsapp_url"].startswith("https://wa.me/525581112233?text=")

    # Pre-existing notes are internal even if they look like customer terms.
    assert quote["customer_terms"] is None
    assert "Garantia" not in prep_data["message"] and "Garantia" not in prep_data["whatsapp_url"]
    # Step 2: whatsapp_open_requested on quote -> does NOT alter status or next_action_at
    edited_msg = f"Hola Mateo, te envio cotizacion {quote['quote_number']} por $4,500.00 MXN."
    r_open = c_a.post(
        f"/api/commerce/quotes/{quote_id}/whatsapp-events",
        json={"event": "whatsapp_open_requested", "message": edited_msg},
        headers=h_a,
    )
    assert r_open.status_code == 200, r_open.text
    assert r_open.json()["event"] == "whatsapp_open_requested"
    assert r_open.json()["status"] == "quoted"

    # Also verify /api/daily-queue/lead/{id}/nudge logs open_requested and does NOT advance cadence
    r_lead_nudge = c_a.post(f"/api/daily-queue/lead/{lead_id}/nudge", headers=h_a)
    assert r_lead_nudge.status_code == 200, r_lead_nudge.text
    assert r_lead_nudge.json()["event"] == "whatsapp_open_requested"
    assert r_lead_nudge.json()["cadence_step"] == 0

    # Step 3: whatsapp_send_confirmed on quote AND lead
    r_conf_q = c_a.post(
        f"/api/commerce/quotes/{quote_id}/whatsapp-events",
        json={"event": "whatsapp_send_confirmed", "message": edited_msg},
        headers=h_a,
    )
    assert r_conf_q.status_code == 200, r_conf_q.text
    assert r_conf_q.json()["event"] == "whatsapp_send_confirmed"
    assert r_conf_q.json()["status"] == "quoted"

    r_conf_l = c_a.post(
        f"/api/daily-queue/lead/{lead_id}/whatsapp-event",
        json={"event": "whatsapp_send_confirmed"},
        headers=h_a,
    )
    assert r_conf_l.status_code == 200, r_conf_l.text
    assert r_conf_l.json()["cadence_step"] == 1

    # Verify cross-tenant isolation (404) & CORE-only gating (403)
    assert c_b.post(
        f"/api/commerce/quotes/{quote_id}/whatsapp-events",
        json={"event": "whatsapp_prepared"},
        headers=h_b,
    ).status_code == 404
    assert c_c.post(
        f"/api/commerce/quotes/{quote_id}/whatsapp-events",
        json={"event": "whatsapp_prepared"},
        headers=h_c,
    ).status_code == 403

    # Verify DB state: commercial logs in FollowUpLogModel, security events in AuditLogModel, next_action_at preserved
    db = SessionLocal()
    try:
        q_db = db.query(CommerceQuoteModel).filter(CommerceQuoteModel.id == quote_id).one()
        assert q_db.status == "quoted"
        assert q_db.next_action_at is not None
        assert q_db.next_action_at.replace(tzinfo=timezone.utc).isoformat() == orig_next_action

        deal_logs = (
            db.query(FollowUpLogModel)
            .filter(
                FollowUpLogModel.tenant_id == d1_env["t_a"],
                FollowUpLogModel.entity_type == "deal",
                FollowUpLogModel.entity_id == quote_id,
            )
            .order_by(FollowUpLogModel.id.asc())
            .all()
        )
        assert [lg.channel for lg in deal_logs] == [
            "whatsapp_prepared",
            "whatsapp_open_requested",
            "whatsapp_send_confirmed",
        ]

        wa_audits = (
            db.query(AuditLogModel)
            .filter(
                AuditLogModel.tenant_id == d1_env["t_a"],
                AuditLogModel.resource_id == q_db.quote_number,
                AuditLogModel.event_type.in_(
                    ["WHATSAPP_PREPARED", "WHATSAPP_OPEN_REQUESTED", "WHATSAPP_SEND_CONFIRMED"]
                ),
            )
            .all()
        )
        assert {a.event_type for a in wa_audits} == {
            "WHATSAPP_PREPARED",
            "WHATSAPP_OPEN_REQUESTED",
            "WHATSAPP_SEND_CONFIRMED",
        }
    finally:
        db.close()


def test_04_daily_queue_deal_result_preserves_quote_notes_and_closure_clears_next_action(d1_env):
    """Tu Dia follow-up preserves quote.notes, emits audit, clears next_action_at on close, and supports 3A conversion."""
    c_a, h_a = _login("ventas@tallernorte.mx")
    SessionLocal = d1_env["SessionLocal"]

    # Create lead (CORE+COMMERCE, zero LENDING)
    r_ld = c_a.post(
        "/api/leads",
        json={"first_name": "Valeria", "last_name": "Rios", "phone_primary": "5582223344"},
        headers=h_a,
    )
    assert r_ld.status_code == 200, r_ld.text
    lead_id = r_ld.json()["id"]

    commercial_terms = "Condiciones comerciales: 50% anticipo, entrega en 48h, IVA incluido."
    due_past = (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat()

    r_q1 = c_a.post(
        "/api/commerce/quotes",
        json={
            "lead_id": lead_id,
            "status": "quoted",
            "next_action_at": due_past,
            "notes": commercial_terms,
            "items": [{"description": "Instalacion completa", "quantity": 1, "unit_price": 8900.0}],
        },
        headers=h_a,
    )
    assert r_q1.status_code == 201, r_q1.text
    q1 = r_q1.json()
    q1_id = q1["id"]

    # Also create a second quote to verify closed_lost via PATCH clears next_action_at
    r_q2 = c_a.post(
        "/api/commerce/quotes",
        json={
            "lead_id": lead_id,
            "status": "quoted",
            "next_action_at": due_past,
            "notes": "Cotizacion alterna",
            "items": [{"description": "Mantenimiento basico", "quantity": 1, "unit_price": 1500.0}],
        },
        headers=h_a,
    )
    assert r_q2.status_code == 201, r_q2.text
    q2_id = r_q2.json()["id"]

    # 1. Confirm q1 appears in Tu Dia due_today
    dq_before = c_a.get("/api/daily-queue").json()
    assert "LENDING" not in dq_before["enabled_modules"]
    assert any(it["entity_type"] == "deal" and it["entity_id"] == q1_id for it in dq_before["due_today"])

    # 2. Reschedule q1 +3 days from Tu Dia -> quote.notes MUST NOT be overwritten!
    future_3d = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()
    r_resched = c_a.post(
        f"/api/daily-queue/deal/{q1_id}/result",
        json={
            "note": "Cliente pidio retomar en 3 dias",
            "channel": "call",
            "stage": "follow_up",
            "next_action_at": future_3d,
        },
        headers=h_a,
    )
    assert r_resched.status_code == 200, r_resched.text
    assert r_resched.json()["stage"] == "follow_up"

    r_q1_check = c_a.get(f"/api/commerce/quotes/{q1_id}")
    assert r_q1_check.status_code == 200
    assert r_q1_check.json()["notes"] == commercial_terms
    assert r_q1_check.json()["status"] == "follow_up"

    # 3. Close q1 as closed_won from Tu Dia -> clears next_action_at, preserves quote.notes, returns lead info for 3A
    r_won = c_a.post(
        f"/api/daily-queue/deal/{q1_id}/result",
        json={
            "note": "Acepto cotizacion y pago de contado",
            "channel": "note",
            "stage": "closed_won",
        },
        headers=h_a,
    )
    assert r_won.status_code == 200, r_won.text
    won_payload = r_won.json()
    assert won_payload["stage"] == "closed_won"
    assert won_payload["next_action_at"] is None
    assert won_payload["contact_type"] == "lead"
    assert won_payload["lead_id"] == lead_id
    assert won_payload["lead_stage"] != "CONVERTED"

    # 4. Close q2 as closed_lost via PATCH /api/commerce/quotes/{id} -> clears next_action_at even if omitted/sent
    r_lost = c_a.patch(
        f"/api/commerce/quotes/{q2_id}",
        json={"status": "closed_lost", "next_action_at": due_past},
        headers=h_a,
    )
    assert r_lost.status_code == 200, r_lost.text
    assert r_lost.json()["status"] == "closed_lost"
    assert r_lost.json()["next_action_at"] is None

    # 5. Neither closed quote remains in Tu Dia
    dq_after = c_a.get("/api/daily-queue").json()
    remaining_deals = [
        it["entity_id"]
        for it in (dq_after["due_today"] + dq_after["cooling_down"])
        if it["entity_type"] == "deal"
    ]
    assert q1_id not in remaining_deals
    assert q2_id not in remaining_deals

    # 6. Lead was NOT auto-converted; voluntary 1-click conversion works in CORE+COMMERCE without LENDING
    lead_before_conv = c_a.get(f"/api/leads/{lead_id}").json()
    assert lead_before_conv["stage"] != "CONVERTED"
    r_conv = c_a.post(f"/api/leads/{lead_id}/convert", json={}, headers=h_a)
    assert r_conv.status_code == 200, r_conv.text
    assert r_conv.json()["customer"]["customer_number"].startswith("CUST-")

    # 7. DB verification: quote.notes untouched, next_action_at NULL, FollowUpLogModel & COMMERCE_QUOTE_UPDATED audit present
    db = SessionLocal()
    try:
        q1_db = db.query(CommerceQuoteModel).filter(CommerceQuoteModel.id == q1_id).one()
        assert q1_db.notes == commercial_terms
        assert q1_db.next_action_at is None
        assert q1_db.status == "closed_won"

        q2_db = db.query(CommerceQuoteModel).filter(CommerceQuoteModel.id == q2_id).one()
        assert q2_db.next_action_at is None
        assert q2_db.status == "closed_lost"

        follow_logs = (
            db.query(FollowUpLogModel)
            .filter(
                FollowUpLogModel.tenant_id == d1_env["t_a"],
                FollowUpLogModel.entity_type == "deal",
                FollowUpLogModel.entity_id == q1_id,
            )
            .all()
        )
        assert len(follow_logs) == 2
        assert any("retomar en 3 dias" in lg.message_summary for lg in follow_logs)

        update_audits = (
            db.query(AuditLogModel)
            .filter(
                AuditLogModel.tenant_id == d1_env["t_a"],
                AuditLogModel.resource_id == q1_db.quote_number,
                AuditLogModel.event_type == "COMMERCE_QUOTE_UPDATED",
            )
            .all()
        )
        assert len(update_audits) >= 2
    finally:
        db.close()


def test_05_quote_terms_020_head_and_quote_pdf_print_rules():
    """Check the quote terms migration and quote PDF boundaries."""
    from core.config import EXPECTED_ALEMBIC_REVISION

    assert EXPECTED_ALEMBIC_REVISION == "034"
    versions = sorted(p.name for p in (REPO_ROOT / "alembic" / "versions").glob("*.py"))
    assert "020_quote_customer_terms.py" in versions
    assert "030_catalog_photos.py" in versions
    assert "031_inbox.py" in versions
    assert "032_wa_pilot.py" in versions
    assert "033_cash_closes.py" in versions
    assert "034_follow_up_rules.py" in versions
    assert "029_direct_sales.py" in versions
    assert "028_appointment_history.py" in versions

    commerce_js = (REPO_ROOT / "static" / "js" / "13-commerce.js").read_text(encoding="utf-8")
    start_idx = commerce_js.index("function buildCommerceQuotePrintHtml")
    end_idx = commerce_js.index("async function printCommerceQuote", start_idx)
    print_fn_src = commerce_js[start_idx:end_idx]
    assert "quote.notes" not in print_fn_src
    assert "quote.customer_terms" in print_fn_src
    assert "Estatus:" not in print_fn_src
    assert "print-commerce-quote-table" in print_fn_src

    css_src = (REPO_ROOT / "static" / "css" / "app.css").read_text(encoding="utf-8")
    assert ".print-commerce-quote-table tfoot { display: table-row-group !important; }" in css_src


def test_06_a1_qualified_zero_amount_allowed_in_commerce_rejected_in_lending(d1_env):
    """A1: QUALIFIED+ with $0 amount succeeds in CORE+COMMERCE and keeps 422 guard in CORE+LENDING."""
    SessionLocal = d1_env["SessionLocal"]
    db = SessionLocal()
    try:
        default_org = db.query(TenantModel).filter(TenantModel.slug == "default-org").one()
        lending_user = UserModel(
            tenant_id=default_org.id,
            email="lending.owner@default.mx",
            full_name="Lending Owner",
            password_hash=main.pwd_context.hash("StrongPass123!"),
            role="OWNER_ADMIN",
            is_superadmin=False,
            is_active=True,
        )
        db.add(lending_user)
        db.commit()
    finally:
        db.close()

    c_comm, h_comm = _login("ventas@tallernorte.mx")
    c_lend, h_lend = _login("lending.owner@default.mx")

    # 1. CORE + COMMERCE (no LENDING): create with $0, PATCH to QUALIFIED -> 200 OK; daily queue -> 200 OK
    r_c_lead = c_comm.post(
        "/api/leads",
        json={"first_name": "Valeria", "last_name": "Comercial", "phone_primary": "5588001122"},
        headers=h_comm,
    )
    assert r_c_lead.status_code == 200, r_c_lead.text
    c_lead_id = r_c_lead.json()["id"]
    assert r_c_lead.json()["requested_amount_cents"] == 0

    r_c_qual = c_comm.patch(
        f"/api/leads/{c_lead_id}",
        json={"stage": "QUALIFIED"},
        headers=h_comm,
    )
    assert r_c_qual.status_code == 200, r_c_qual.text
    assert r_c_qual.json()["stage"] == "QUALIFIED"

    r_c_dq = c_comm.post(
        f"/api/daily-queue/lead/{c_lead_id}/result",
        json={
            "note": "Prospecto calificado comercialmente sin monto de credito",
            "channel": "call",
            "stage": "QUALIFIED",
            "next_action_at": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(),
        },
        headers=h_comm,
    )
    assert r_c_dq.status_code == 200, r_c_dq.text
    assert r_c_dq.json()["stage"] == "QUALIFIED"

    # Also creating directly in QUALIFIED with $0 succeeds in CORE + COMMERCE
    r_c_direct = c_comm.post(
        "/api/leads",
        json={"first_name": "Directo", "last_name": "Comercial", "phone_primary": "5588001133", "stage": "QUALIFIED"},
        headers=h_comm,
    )
    assert r_c_direct.status_code == 200, r_c_direct.text
    assert r_c_direct.json()["stage"] == "QUALIFIED"

    # 2. CORE + LENDING (default-org): $0 amount MUST still be rejected with 422 on create, PATCH, and daily queue
    r_l_direct = c_lend.post(
        "/api/leads",
        json={"first_name": "Directo", "last_name": "Credito", "phone_primary": "5588002211", "stage": "QUALIFIED"},
        headers=h_lend,
    )
    assert r_l_direct.status_code == 422, r_l_direct.text

    r_l_lead = c_lend.post(
        "/api/leads",
        json={"first_name": "Mateo", "last_name": "Credito", "phone_primary": "5588002222"},
        headers=h_lend,
    )
    assert r_l_lead.status_code == 200, r_l_lead.text
    l_lead_id = r_l_lead.json()["id"]

    r_l_patch = c_lend.patch(
        f"/api/leads/{l_lead_id}",
        json={"stage": "QUALIFIED"},
        headers=h_lend,
    )
    assert r_l_patch.status_code == 422, r_l_patch.text

    r_l_dq = c_lend.post(
        f"/api/daily-queue/lead/{l_lead_id}/result",
        json={
            "note": "Intento calificar sin monto en LENDING",
            "channel": "call",
            "stage": "QUALIFIED",
            "next_action_at": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(),
        },
        headers=h_lend,
    )
    assert r_l_dq.status_code == 422, r_l_dq.text


def test_07_b4_daily_queue_preserves_last_note_when_whatsapp_prepared_abandoned(d1_env):
    """B4: Abandoned whatsapp_prepared must never overwrite a real follow-up note or quote.notes in Tu Dia."""
    c_a, h_a = _login("ventas@tallernorte.mx")
    lead_id = c_a.post(
        "/api/leads",
        json={"first_name": "Elena", "last_name": "Negociacion", "phone_primary": "5577112233"},
        headers=h_a,
    ).json()["id"]

    due_now = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    initial_terms = "Entrega en 48 horas con instalacion incluida."
    q1 = c_a.post(
        "/api/commerce/quotes",
        json={
            "lead_id": lead_id,
            "next_action_at": due_now,
            "notes": initial_terms,
            "items": [{"description": "Kit Solar Basico", "quantity": 1, "unit_price": 8500}],
        },
        headers=h_a,
    )
    assert q1.status_code == 201, q1.text
    q1_id = q1.json()["id"]

    # 1. Abandon whatsapp_prepared right after creation -> Tu Dia still shows quote.notes, NOT WhatsApp template
    r_prep_1 = c_a.post(
        f"/api/commerce/quotes/{q1_id}/whatsapp-events",
        json={"event": "whatsapp_prepared"},
        headers=h_a,
    )
    assert r_prep_1.status_code == 200, r_prep_1.text

    dq1 = c_a.get("/api/daily-queue").json()
    deal1 = next(it for it in dq1["due_today"] if it["entity_type"] == "deal" and it["entity_id"] == q1_id)
    assert deal1["last_note"] == initial_terms

    # 2. Record a real negotiation follow-up note, then abandon another whatsapp_prepared
    negotiation_note = "Pide 5% de descuento si cierra hoy antes de las 5pm"
    r_res = c_a.post(
        f"/api/daily-queue/deal/{q1_id}/result",
        json={
            "note": negotiation_note,
            "channel": "call",
            "stage": "follow_up",
            "next_action_at": due_now,
        },
        headers=h_a,
    )
    assert r_res.status_code == 200, r_res.text

    r_prep_2 = c_a.post(
        f"/api/commerce/quotes/{q1_id}/whatsapp-events",
        json={"event": "whatsapp_prepared", "message": "Mensaje borrador abandonado"},
        headers=h_a,
    )
    assert r_prep_2.status_code == 200, r_prep_2.text

    dq2 = c_a.get("/api/daily-queue").json()
    deal2 = next(it for it in dq2["due_today"] if it["entity_type"] == "deal" and it["entity_id"] == q1_id)
    assert deal2["last_note"] == negotiation_note


def test_08_block_a_b_frontend_structure_contracts():
    """Verify A3 modal Escape handlers, B1 sidebar catalog, B2 mobile COMMERCE bar, and B3 quote duplication."""
    ui_kit_js = (REPO_ROOT / "static" / "js" / "00-ui-kit.js").read_text(encoding="utf-8")
    assert "'whatsapp-prepare-modal': 'closeWhatsAppPrepareModal'" in ui_kit_js
    assert "'commerce-won-convert-modal': 'closeCommerceWonConvertModal'" in ui_kit_js
    assert "'daily-queue-result-modal': 'closeDailyQueueResultModal'" in ui_kit_js

    index_html = (REPO_ROOT / "index.html").read_text(encoding="utf-8")
    assert 'id="side-btn-commerce-catalog"' in index_html
    assert 'id="btn-daily-queue"' in index_html
    assert 'id="btn-commerce"' in index_html
    assert 'id="team-reset-link-box"' in index_html

    commerce_js = (REPO_ROOT / "static" / "js" / "13-commerce.js").read_text(encoding="utf-8")
    assert "async function duplicateCommerceQuote(" in commerce_js
    assert "function openCommerceCatalogFromNav()" in commerce_js




def test_customer_terms_are_separate_from_team_notes(d1_env):
    c_a, h_a = _login("ventas@tallernorte.mx")
    lead = c_a.post("/api/leads", headers=h_a, json={
        "first_name": "Ana", "last_name": "Ruiz", "phone_primary": "5581112266",
    }).json()
    quote = c_a.post("/api/commerce/quotes", headers=h_a, json={
        "lead_id": lead["id"], "notes": "PRIVADO",
        "customer_terms": "Vigencia siete dias",
        "next_action_at": datetime.now(timezone.utc).isoformat(),
        "items": [{"description": "Servicio", "quantity": 1, "unit_price": 1500}],
    }).json()
    assert quote["customer_terms"] == "Vigencia siete dias"
    quote_id = quote["id"]
    endpoint = f"/api/commerce/quotes/{quote_id}"
    assert c_a.patch(endpoint, headers=h_a, json={"customer_terms": "  Precio por 7 dias  "}).status_code == 200
    updated = c_a.patch(endpoint, headers=h_a, json={"notes": "PRIVADO llamar el viernes"}).json()
    assert updated["customer_terms"] == "Precio por 7 dias"
    for mode in ("share", "followup"):
        shared = c_a.post(endpoint + "/whatsapp-events", headers=h_a,
                          json={"event": "whatsapp_prepared", "template_mode": mode}).json()
        assert "PRIVADO" not in shared["message"] and "PRIVADO" not in shared["whatsapp_url"]
        assert ("Precio por 7 dias" in shared["message"]) == (mode == "share")
    cleared = c_a.patch(endpoint, headers=h_a, json={"customer_terms": None}).json()
    assert cleared["customer_terms"] is None and cleared["notes"].startswith("PRIVADO")


def test_quote_terms_upgrade_keeps_legacy_notes_private(tmp_path):
    import sqlite3

    path = tmp_path / "legacy.db"
    url = f"sqlite:///{path.as_posix()}"
    up = _run_alembic(["upgrade", "019"], url)
    assert up.returncode == 0, up.stderr
    with sqlite3.connect(path) as db:
        db.execute("""INSERT INTO commerce_quotes
            (tenant_id, lead_id, quote_number, notes, next_action_at)
            VALUES (1, 1, 'COT-TEST', 'Llamar', CURRENT_TIMESTAMP)""")
    up = _run_alembic(["upgrade", "head"], url)
    assert up.returncode == 0, up.stderr
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT notes,customer_terms FROM commerce_quotes").fetchall() == [("Llamar", None)]
    down = _run_alembic(["downgrade", "019"], url)
    assert down.returncode == 0, down.stderr
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT notes FROM commerce_quotes").fetchall() == [("Llamar",)]


def test_catalog_photo_scope_and_lifecycle(d1_env):
    from base64 import b64encode
    from io import BytesIO
    from PIL import Image

    owner, headers = _login('ventas@tallernorte.mx')
    other, _ = _login('ventas@clinicasur.mx')
    core, _ = _login('owner@despachocore.mx')
    items = '/api/commerce/items'
    raw = BytesIO()
    Image.new('RGBA', (980, 420), 'blue').save(raw, 'PNG')
    data = dict(name='Consulta', unit_price=990, photo_base64=b64encode(raw.getvalue()).decode())
    created = owner.post(items, headers=headers, json=data)
    assert created.status_code == 201, created.text[:200]
    item = created.json()
    assert item['has_photo'] and 'photo_base64' not in item
    url = items + '/' + str(item['id'])
    photo = url + '/photo'
    assert other.get(photo).status_code == 404
    assert core.get(photo).status_code == 403
    assert owner.patch(url, headers=headers, json={'unit_price': 1200}).json()['has_photo']
    image = owner.get(photo)
    assert image.headers['content-type'] == 'image/jpeg'
    assert 'no-store' in image.headers['cache-control']
    with Image.open(BytesIO(image.content)) as thumb:
        assert thumb.format == 'JPEG' and thumb.width == 760
    assert owner.patch(url, headers=headers, json={'photo_base64':'not-image'}).status_code == 422
    assert owner.get(photo).content == image.content
    assert not owner.patch(url, headers=headers, json={'photo_base64':None}).json()['has_photo']
    assert owner.get(photo).status_code == 404
    assert owner.patch(url, headers=headers, json=data).json()['has_photo']
    assert owner.delete(url, headers=headers).is_success
    assert owner.get(photo).status_code == 404

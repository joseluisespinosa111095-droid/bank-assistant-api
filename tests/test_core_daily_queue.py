"""Tests for CORE transversal active follow-up engine ("Tu Dia en NURA").

Covers:
1. Migration 017 upgrade, downgrade (017->016), re-upgrade (016->017) on SQLite,
   offline PostgreSQL SQL generation, new columns on `leads`, new table `follow_up_logs`,
   and untouched COMMERCE catalog assignability (remains false).
2. Strict multi-tenant isolation across GET /api/daily-queue, nudge, and result.
3. "Zero orphan leads" rule (422 when open lead lacks next_action_at in result / explicit null,
   automatic +24h safe default on legacy POST /api/leads, clean close on LOST).
4. GET /api/daily-queue logic: due_today, cooling_down (>72h), collections_due with LENDING
   enabled (overdue + next 48h only) vs [] without LENDING (+ 403 on loan nudge/result),
   and BROKER active offers included only when BROKER is enabled.
5. POST /api/daily-queue/{entity_type}/{entity_id}/nudge for lead (cadence 0->1->2->3->3 cap,
   Spanish templates, wa.me URL, follow_up_logs, last_contact_at, missing phone handling)
   and loan (collections Spanish template, wa.me URL, follow_up_logs).
"""
from datetime import date, datetime, timedelta, timezone
import os
from pathlib import Path
import shutil
import subprocess
import sys
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import sessionmaker

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

os.environ["ENVIRONMENT"] = "development"
os.environ["RENDER"] = "false"
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("RATE_LIMIT_HMAC_SECRET", "test-secret-key-at-least-32-chars-long-abc123")

import main
from core.utils import get_local_day_bounds_utc, normalize_phone_number
from models import (
    AuditLogModel,
    BrokerCaseModel,
    CustomerModel,
    FollowUpLogModel,
    InteractionModel,
    LeadModel,
    LoanInstallmentModel,
    LoanModel,
    PlatformModuleModel,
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


@pytest.fixture(scope="module")
def dq_template_db(tmp_path_factory) -> Path:
    tmpl_dir = tmp_path_factory.mktemp("core_dq_template")
    tmpl_db = tmpl_dir / "template_017.db"
    db_url = f"sqlite:///{tmpl_db.as_posix()}"
    res = _run_alembic(["upgrade", "head"], db_url)
    assert res.returncode == 0, f"Alembic upgrade head failed:\n{res.stdout}\n{res.stderr}"
    return tmpl_db


@pytest.fixture()
def dq_env(dq_template_db: Path, tmp_path: Path):
    db_file = tmp_path / "dq_case.db"
    shutil.copy2(dq_template_db, db_file)
    eng = _make_sqlite_engine(db_file)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=eng)

    db = SessionLocal()
    try:
        pw_hash = main.pwd_context.hash("StrongPass123!")

        # Tenant A: default-org (CORE + LENDING)
        t_a = db.query(TenantModel).filter(TenantModel.slug == "default-org").one()
        u_a = UserModel(
            tenant_id=t_a.id,
            email="owner@tenanta.com",
            full_name="Owner Tenant A",
            password_hash=pw_hash,
            role="OWNER_ADMIN",
            is_superadmin=False,
            is_active=True,
        )

        # Tenant B: CORE + LENDING (for strict isolation testing)
        t_b = TenantModel(name="Tenant B Lending", slug="tenant-b-dq", is_active=True)
        db.add(t_b)
        db.flush()
        db.add_all([
            TenantModuleModel(tenant_id=t_b.id, module_code="CORE", is_enabled=True),
            TenantModuleModel(
                tenant_id=t_b.id,
                module_code="LENDING",
                is_enabled=True,
                config_json={"lending_entity_name": "Tenant B Financiera"},
            ),
        ])
        ensure_tenant_sequences_for_modules(db, t_b.id, ["CORE", "LENDING"])
        u_b = UserModel(
            tenant_id=t_b.id,
            email="owner@tenantb.com",
            full_name="Owner Tenant B",
            password_hash=pw_hash,
            role="OWNER_ADMIN",
            is_superadmin=False,
            is_active=True,
        )

        # Tenant C: CORE-only (no LENDING, no BROKER)
        t_c = TenantModel(name="Tenant C Core Only", slug="tenant-c-core", is_active=True)
        db.add(t_c)
        db.flush()
        db.add(TenantModuleModel(tenant_id=t_c.id, module_code="CORE", is_enabled=True))
        ensure_tenant_sequences_for_modules(db, t_c.id, ["CORE"])
        u_c = UserModel(
            tenant_id=t_c.id,
            email="owner@tenantc.com",
            full_name="Owner Tenant C",
            password_hash=pw_hash,
            role="OWNER_ADMIN",
            is_superadmin=False,
            is_active=True,
        )

        # Tenant D: CORE + BROKER (no LENDING)
        t_d = TenantModel(name="Tenant D Broker", slug="tenant-d-broker", is_active=True)
        db.add(t_d)
        db.flush()
        db.add_all([
            TenantModuleModel(tenant_id=t_d.id, module_code="CORE", is_enabled=True),
            TenantModuleModel(tenant_id=t_d.id, module_code="BROKER", is_enabled=True),
        ])
        ensure_tenant_sequences_for_modules(db, t_d.id, ["CORE", "BROKER"])
        u_d = UserModel(
            tenant_id=t_d.id,
            email="owner@tenantd.com",
            full_name="Owner Tenant D",
            password_hash=pw_hash,
            role="OWNER_ADMIN",
            is_superadmin=False,
            is_active=True,
        )

        db.add_all([u_a, u_b, u_c, u_d])
        db.commit()
        ids = {
            "t_a": t_a.id,
            "u_a": u_a.id,
            "t_b": t_b.id,
            "u_b": u_b.id,
            "t_c": t_c.id,
            "u_c": u_c.id,
            "t_d": t_d.id,
            "u_d": u_d.id,
        }
    finally:
        db.close()

    def _override_get_db():
        s = SessionLocal()
        try:
            yield s
        finally:
            s.close()

    prev_override = main.app.dependency_overrides.get(main.get_db)
    main.app.dependency_overrides[main.get_db] = _override_get_db
    try:
        yield {"SessionLocal": SessionLocal, **ids}
    finally:
        if prev_override is None:
            main.app.dependency_overrides.pop(main.get_db, None)
        else:
            main.app.dependency_overrides[main.get_db] = prev_override
        eng.dispose()


def _login(email: str) -> tuple[TestClient, dict]:
    client = TestClient(main.app, base_url="http://localhost:8000")
    r = client.post(
        "/api/auth/login",
        json={"email": email, "password": "StrongPass123!"},
        headers={"Origin": "http://localhost:8000"},
    )
    assert r.status_code == 200, r.text
    csrf = client.cookies.get("csrf_token", "")
    assert csrf
    return client, {"X-CSRF-Token": csrf, "Origin": "http://localhost:8000"}


def _seed_active_loan(
    db,
    *,
    tenant_id: int,
    owner_user_id: int,
    customer_number: str,
    customer_name: str,
    phone: str,
    loan_number: str,
    idem_key: str,
    due_date: date,
    remaining_cents: int = 350000,
    status: str = "ACTIVE",
) -> tuple[CustomerModel, LoanModel]:
    cust = CustomerModel(
        tenant_id=tenant_id,
        customer_number=customer_number,
        entity_type="INDIVIDUAL",
        full_legal_name=customer_name,
        first_name=customer_name.split()[0],
        last_name=customer_name.split()[-1],
        phone_primary=phone,
        phone_primary_normalized=normalize_phone_number(phone),
        status="ACTIVE",
        verification_status="VERIFIED",
        owner_user_id=owner_user_id,
        created_by_user_id=owner_user_id,
    )
    db.add(cust)
    db.flush()

    loan = LoanModel(
        tenant_id=tenant_id,
        loan_number=loan_number,
        idempotency_key=idem_key,
        request_payload_hash="a" * 64,
        customer_id=cust.id,
        status=status,
        product_name="Personal Loan",
        currency="MXN",
        principal_cents=remaining_cents,
        monthly_interest_rate_bps=0,
        assumed_interest_months=1,
        term_installments_count=1,
        contract_rules_json="{}",
        monthly_interest_amount_cents=0,
        total_interest_cents=0,
        total_repayment_cents=remaining_cents,
        regular_installment_cents=remaining_cents,
        final_installment_cents=remaining_cents,
        start_date=due_date - timedelta(days=7),
        first_payment_date=due_date,
        maturity_date=due_date,
        unpaid_principal_cents=remaining_cents,
        remaining_contractual_interest_cents=0,
        remaining_contract_total_cents=remaining_cents,
        amount_paid_cents=0,
        owner_user_id=owner_user_id,
        created_by_user_id=owner_user_id,
    )
    db.add(loan)
    db.flush()

    inst = LoanInstallmentModel(
        tenant_id=tenant_id,
        loan_id=loan.id,
        installment_number=1,
        due_date=due_date,
        beginning_principal_cents=remaining_cents,
        principal_due_cents=remaining_cents,
        interest_due_cents=0,
        scheduled_payment_cents=remaining_cents,
        ending_principal_cents=0,
        principal_paid_cents=0,
        interest_paid_cents=0,
        amount_paid_cents=0,
        remaining_amount_cents=remaining_cents,
        paid_at=None,
    )
    db.add(inst)
    db.flush()
    return cust, loan


def test_01_migration_017_upgrade_downgrade_schema_and_pg_sql(tmp_path: Path):
    db_file = tmp_path / "mig017.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    r_up = _run_alembic(["upgrade", "017"], db_url)
    assert r_up.returncode == 0, f"alembic upgrade 017 failed:\n{r_up.stdout}\n{r_up.stderr}"

    eng = _make_sqlite_engine(db_file)
    try:
        insp = inspect(eng)
        with eng.connect() as conn:
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() == "017"
            commerce_assignable = conn.execute(
                text("SELECT is_assignable FROM platform_modules WHERE code = 'COMMERCE'")
            ).scalar()
            assert bool(commerce_assignable) is False

        lead_cols = {c["name"]: c for c in insp.get_columns("leads")}
        for col in ("next_action_at", "next_action_note", "last_contact_at", "cadence_step"):
            assert col in lead_cols, f"Missing leads.{col}"
        assert bool(lead_cols["cadence_step"]["nullable"]) is False
        assert "ix_leads_next_action_at" in {ix["name"] for ix in insp.get_indexes("leads")}

        assert "follow_up_logs" in set(insp.get_table_names())
        log_cols = {c["name"] for c in insp.get_columns("follow_up_logs")}
        assert {
            "id",
            "tenant_id",
            "entity_type",
            "entity_id",
            "user_id",
            "channel",
            "message_summary",
            "created_at",
        }.issubset(log_cols)
        log_indexes = {ix["name"] for ix in insp.get_indexes("follow_up_logs")}
        assert "ix_follow_up_logs_tenant_entity_created" in log_indexes
    finally:
        eng.dispose()

    assert int(main.EXPECTED_ALEMBIC_REVISION) >= 17

    # Downgrade 017 -> 016
    r_down = _run_alembic(["downgrade", "016"], db_url)
    assert r_down.returncode == 0, f"downgrade 016 failed:\n{r_down.stdout}\n{r_down.stderr}"
    eng = _make_sqlite_engine(db_file)
    try:
        insp = inspect(eng)
        assert "follow_up_logs" not in set(insp.get_table_names())
        lead_cols_after = {c["name"] for c in insp.get_columns("leads")}
        for col in ("next_action_at", "next_action_note", "last_contact_at", "cadence_step"):
            assert col not in lead_cols_after
    finally:
        eng.dispose()

    # Re-upgrade 016 -> 017
    r_reup = _run_alembic(["upgrade", "017"], db_url)
    assert r_reup.returncode == 0, f"re-upgrade 017 failed:\n{r_reup.stdout}\n{r_reup.stderr}"

    # Offline PostgreSQL SQL verification
    pg_url = "postgresql://user:pass@localhost:5432/nura_test"
    r_pg_up = _run_alembic(["upgrade", "016:017", "--sql"], pg_url)
    assert r_pg_up.returncode == 0, r_pg_up.stderr
    assert "CREATE TABLE follow_up_logs" in r_pg_up.stdout
    assert "ix_follow_up_logs_tenant_entity_created" in r_pg_up.stdout
    assert "ADD COLUMN cadence_step" in r_pg_up.stdout

    r_pg_down = _run_alembic(["downgrade", "017:016", "--sql"], pg_url)
    assert r_pg_down.returncode == 0, r_pg_down.stderr
    assert "DROP TABLE follow_up_logs" in r_pg_down.stdout


def test_02_daily_queue_blocks_and_module_decoupling(dq_env):
    SessionLocal = dq_env["SessionLocal"]
    now_utc = datetime.now(timezone.utc)
    _, _, _, today_local = get_local_day_bounds_utc()

    db = SessionLocal()
    try:
        # Tenant A (CORE + LENDING):
        # 1) Lead due today (overdue by 2 hours)
        lead_due = LeadModel(
            tenant_id=dq_env["t_a"],
            lead_number="LD-90001",
            full_name="Ana Sofia Torres",
            first_name="Ana",
            last_name="Torres",
            phone_primary="9841112233",
            phone_primary_normalized="9841112233",
            product_interest="Personal Loan",
            requested_amount_cents=4500000,
            stage="QUALIFIED",
            next_action_at=now_utc - timedelta(hours=2),
            next_action_note="Confirmar comprobante de ingresos",
            last_contact_at=now_utc - timedelta(hours=10),
            cadence_step=1,
            owner_user_id=dq_env["u_a"],
            created_by_user_id=dq_env["u_a"],
        )
        # 2) Lead cooling down (>72h without contact, next_action_at in future)
        lead_cool = LeadModel(
            tenant_id=dq_env["t_a"],
            lead_number="LD-90002",
            full_name="Roberto Diaz",
            first_name="Roberto",
            last_name="Diaz",
            phone_primary="9842223344",
            phone_primary_normalized="9842223344",
            product_interest="Business Loan",
            requested_amount_cents=12000000,
            stage="CONTACTED",
            next_action_at=now_utc + timedelta(days=3),
            last_contact_at=now_utc - timedelta(hours=90),
            cadence_step=0,
            owner_user_id=dq_env["u_a"],
            created_by_user_id=dq_env["u_a"],
        )
        # 3) Closed LOST lead (must never appear in due_today or cooling_down)
        lead_lost = LeadModel(
            tenant_id=dq_env["t_a"],
            lead_number="LD-90003",
            full_name="Cliente Perdido",
            phone_primary="9843334455",
            phone_primary_normalized="9843334455",
            product_interest="Personal Loan",
            requested_amount_cents=1000000,
            stage="LOST",
            lost_reason="Sin interes",
            next_action_at=now_utc - timedelta(hours=5),
            last_contact_at=now_utc - timedelta(hours=120),
            owner_user_id=dq_env["u_a"],
            created_by_user_id=dq_env["u_a"],
        )
        db.add_all([lead_due, lead_cool, lead_lost])

        # Active loan overdue yesterday -> MUST appear in collections_due
        _, loan_overdue = _seed_active_loan(
            db,
            tenant_id=dq_env["t_a"],
            owner_user_id=dq_env["u_a"],
            customer_number="CUST-90001",
            customer_name="Carlos Ramirez",
            phone="9844445566",
            loan_number="LN-90001",
            idem_key="dq-loan-overdue-1",
            due_date=today_local - timedelta(days=1),
            remaining_cents=350000,
        )
        # Active loan due tomorrow (within 48h) -> MUST appear in collections_due
        _, loan_soon = _seed_active_loan(
            db,
            tenant_id=dq_env["t_a"],
            owner_user_id=dq_env["u_a"],
            customer_number="CUST-90002",
            customer_name="Lucia Herrera",
            phone="9845556677",
            loan_number="LN-90002",
            idem_key="dq-loan-soon-2",
            due_date=today_local + timedelta(days=1),
            remaining_cents=200000,
        )
        # A second payment in the same window is included in the card total only.
        db.add(LoanInstallmentModel(
            tenant_id=dq_env["t_a"], loan_id=loan_soon.id, installment_number=2,
            due_date=today_local + timedelta(days=1), beginning_principal_cents=50000,
            principal_due_cents=50000, interest_due_cents=0, scheduled_payment_cents=50000,
            ending_principal_cents=0, principal_paid_cents=0, interest_paid_cents=0,
            amount_paid_cents=0, remaining_amount_cents=50000,
        ))
        # Active loan due in 10 days -> MUST NOT appear in collections_due
        _, loan_far = _seed_active_loan(
            db,
            tenant_id=dq_env["t_a"],
            owner_user_id=dq_env["u_a"],
            customer_number="CUST-90003",
            customer_name="Mario Vega",
            phone="9846667788",
            loan_number="LN-90003",
            idem_key="dq-loan-far-3",
            due_date=today_local + timedelta(days=10),
            remaining_cents=250000,
        )

        # Tenant C (CORE-only): 1 due lead, zero LENDING entitlement
        lead_core = LeadModel(
            tenant_id=dq_env["t_c"],
            lead_number="LD-80001",
            full_name="Elena Morales",
            phone_primary="9847778899",
            phone_primary_normalized="9847778899",
            product_interest="Personal Loan",
            requested_amount_cents=3000000,
            stage="NEW",
            next_action_at=now_utc - timedelta(minutes=30),
            owner_user_id=dq_env["u_c"],
            created_by_user_id=dq_env["u_c"],
        )
        db.add(lead_core)

        # Tenant D (CORE + BROKER): 1 OFFERS_RECEIVED broker case
        cust_d = CustomerModel(
            tenant_id=dq_env["t_d"],
            customer_number="CUST-70001",
            entity_type="BUSINESS",
            full_legal_name="Comercializadora Maya SA",
            phone_primary="9848889900",
            phone_primary_normalized="9848889900",
            status="ACTIVE",
            verification_status="VERIFIED",
            owner_user_id=dq_env["u_d"],
            created_by_user_id=dq_env["u_d"],
        )
        db.add(cust_d)
        db.flush()
        brk_case = BrokerCaseModel(
            tenant_id=dq_env["t_d"],
            case_number="BRK-70001",
            idempotency_key="dq-brk-1",
            request_payload_hash="b" * 64,
            customer_id=cust_d.id,
            status="OFFERS_RECEIVED",
            product_type="PyME Working Capital",
            requested_amount_cents=50000000,
            owner_user_id=dq_env["u_d"],
            created_by_user_id=dq_env["u_d"],
        )
        db.add(brk_case)
        db.commit()

        lead_due_id = lead_due.id
        lead_cool_id = lead_cool.id
        lead_lost_id = lead_lost.id
        loan_overdue_id = loan_overdue.id
        loan_soon_id = loan_soon.id
        loan_far_id = loan_far.id
        lead_core_id = lead_core.id
        brk_case_id = brk_case.id
    finally:
        db.close()

    # Verify Tenant A (CORE + LENDING)
    c_a, _ = _login("owner@tenanta.com")
    r_a = c_a.get("/api/daily-queue")
    assert r_a.status_code == 200, r_a.text
    qa = r_a.json()

    due_ids = [x["entity_id"] for x in qa["due_today"]]
    cool_ids = [x["entity_id"] for x in qa["cooling_down"]]
    coll_ids = [x["entity_id"] for x in qa["collections_due"]]

    assert lead_due_id in due_ids
    assert lead_cool_id not in due_ids
    assert lead_lost_id not in due_ids
    assert lead_cool_id in cool_ids
    assert lead_lost_id not in cool_ids

    # Collections ordered by urgency (overdue first, then due soon; far loan excluded)
    assert coll_ids == [loan_overdue_id, loan_soon_id]
    assert loan_far_id not in coll_ids
    assert qa["collections_due"][0]["source_module"] == "LENDING"
    assert qa["collections_due"][0]["amount"] == 3500.0
    assert qa["collections_due"][0]["installment_count"] == 1
    grouped = qa["collections_due"][1]
    assert grouped["installment_count"] == 2
    assert grouped["amount_cents"] == 250000
    assert grouped["first_installment_cents"] == 200000

    # Verify Tenant C (CORE-only): collections_due is [] without error and loan nudge is 403
    c_c, h_c = _login("owner@tenantc.com")
    r_c = c_c.get("/api/daily-queue")
    assert r_c.status_code == 200, r_c.text
    qc = r_c.json()
    assert [x["entity_id"] for x in qc["due_today"]] == [lead_core_id]
    assert qc["collections_due"] == []

    r_c_loan = c_c.post(f"/api/daily-queue/loan/{loan_overdue_id}/nudge", headers=h_c)
    assert r_c_loan.status_code == 403

    # Verify Tenant D (CORE + BROKER): broker case appears in due_today, collections_due is []
    c_d, _ = _login("owner@tenantd.com")
    r_d = c_d.get("/api/daily-queue")
    assert r_d.status_code == 200, r_d.text
    qd = r_d.json()
    assert qd["collections_due"] == []
    assert any(
        x["source_module"] == "BROKER" and x["entity_type"] == "broker_case" and x["entity_id"] == brk_case_id
        for x in qd["due_today"]
    )


def test_03_strict_multitenant_isolation(dq_env):
    SessionLocal = dq_env["SessionLocal"]
    now_utc = datetime.now(timezone.utc)
    _, _, _, today_local = get_local_day_bounds_utc()

    db = SessionLocal()
    try:
        lead_b = LeadModel(
            tenant_id=dq_env["t_b"],
            lead_number="LD-B0001",
            full_name="Prospecto Tenant B",
            phone_primary="9849990001",
            phone_primary_normalized="9849990001",
            product_interest="Personal Loan",
            requested_amount_cents=2500000,
            stage="NEW",
            next_action_at=now_utc - timedelta(hours=1),
            owner_user_id=dq_env["u_b"],
            created_by_user_id=dq_env["u_b"],
        )
        db.add(lead_b)
        _, loan_b = _seed_active_loan(
            db,
            tenant_id=dq_env["t_b"],
            owner_user_id=dq_env["u_b"],
            customer_number="CUST-B0001",
            customer_name="Cliente Tenant B",
            phone="9849990002",
            loan_number="LN-B0001",
            idem_key="dq-iso-loan-b",
            due_date=today_local,
            remaining_cents=180000,
        )
        db.commit()
        lead_b_id = lead_b.id
        loan_b_id = loan_b.id
    finally:
        db.close()

    c_a, h_a = _login("owner@tenanta.com")

    # Tenant A must NEVER see Tenant B records in GET /api/daily-queue
    r_q = c_a.get("/api/daily-queue")
    assert r_q.status_code == 200
    body = r_q.json()
    all_a_ids = {
        (item["entity_type"], item["entity_id"])
        for block in ("due_today", "cooling_down", "collections_due")
        for item in body[block]
    }
    assert ("lead", lead_b_id) not in all_a_ids
    assert ("loan", loan_b_id) not in all_a_ids

    # Tenant A attempting nudge or result on Tenant B's lead or loan -> 404
    assert c_a.post(f"/api/daily-queue/lead/{lead_b_id}/nudge", headers=h_a).status_code == 404
    assert c_a.post(f"/api/daily-queue/loan/{loan_b_id}/nudge", headers=h_a).status_code == 404
    assert c_a.post(
        f"/api/daily-queue/lead/{lead_b_id}/result",
        headers=h_a,
        json={"note": "Cross-tenant attempt", "next_action_at": (now_utc + timedelta(days=1)).isoformat()},
    ).status_code == 404
    assert c_a.post(
        f"/api/daily-queue/loan/{loan_b_id}/result",
        headers=h_a,
        json={"note": "Cross-tenant loan attempt"},
    ).status_code == 404

    db = SessionLocal()
    try:
        assert db.query(FollowUpLogModel).count() == 0
    finally:
        db.close()


def test_04_zero_orphan_leads_rule_and_result_flow(dq_env):
    SessionLocal = dq_env["SessionLocal"]
    c_a, h_a = _login("owner@tenanta.com")
    now_utc = datetime.now(timezone.utc)

    # 1. Legacy POST /api/leads without next_action_at gets safe default (~now+24h)
    r_create = c_a.post(
        "/api/leads",
        headers=h_a,
        json={
            "first_name": "Diego",
            "last_name": "Salazar",
            "phone_primary": "9841239876",
            "product_interest": "Personal Loan",
            "requested_amount_pesos": 30000,
        },
    )
    assert r_create.status_code == 200, r_create.text
    lead_data = r_create.json()
    assert lead_data["next_action_at"] is not None
    assert lead_data["cadence_step"] == 0
    lead_id = lead_data["id"]

    # 2. Explicit next_action_at=None on open lead creation -> 422
    r_bad_create = c_a.post(
        "/api/leads",
        headers=h_a,
        json={
            "first_name": "Huerfano",
            "last_name": "Test",
            "phone_primary": "9841239877",
            "product_interest": "Personal Loan",
            "requested_amount_pesos": 20000,
            "next_action_at": None,
        },
    )
    assert r_bad_create.status_code == 422

    # 3. Explicit next_action_at=None on PATCH open lead -> 422
    r_bad_patch = c_a.patch(
        f"/api/leads/{lead_id}",
        headers=h_a,
        json={"next_action_at": None},
    )
    assert r_bad_patch.status_code == 422

    # 4. POST /api/daily-queue/lead/{id}/result keeping lead open WITHOUT next_action_at -> 422
    r_orphan = c_a.post(
        f"/api/daily-queue/lead/{lead_id}/result",
        headers=h_a,
        json={"note": "Hable con el cliente, dice que revisara.", "stage": "CONTACTED"},
    )
    assert r_orphan.status_code == 422

    # 5. POST /api/daily-queue/lead/{id}/result WITH next_action_at -> 200 + updates lead + follow_up_logs
    next_dt = (now_utc + timedelta(days=2)).replace(microsecond=0).isoformat()
    r_ok = c_a.post(
        f"/api/daily-queue/lead/{lead_id}/result",
        headers=h_a,
        json={
            "note": "Interesado, enviar tabla de pagos el lunes",
            "channel": "call",
            "stage": "QUALIFIED",
            "next_action_at": next_dt,
            "next_action_note": "Enviar tabla de pagos",
        },
    )
    assert r_ok.status_code == 200, r_ok.text
    res_ok = r_ok.json()
    assert res_ok["stage"] == "QUALIFIED"
    assert res_ok["next_action_at"] is not None
    assert res_ok["next_action_note"] == "Enviar tabla de pagos"
    assert res_ok["last_contact_at"] is not None

    # 6. Closing lead as LOST without next_action_at succeeds and clears next_action_at
    r_lost = c_a.post(
        f"/api/daily-queue/lead/{lead_id}/result",
        headers=h_a,
        json={"note": "Decidio no continuar por ahora", "stage": "LOST"},
    )
    assert r_lost.status_code == 200, r_lost.text
    assert r_lost.json()["stage"] == "LOST"
    assert r_lost.json()["next_action_at"] is None

    db = SessionLocal()
    try:
        logs = (
            db.query(FollowUpLogModel)
            .filter(
                FollowUpLogModel.tenant_id == dq_env["t_a"],
                FollowUpLogModel.entity_type == "lead",
                FollowUpLogModel.entity_id == lead_id,
            )
            .order_by(FollowUpLogModel.id.asc())
            .all()
        )
        assert len(logs) == 2
        assert logs[0].channel == "call"
        assert logs[1].channel == "note"
    finally:
        db.close()


def test_05_nudge_lead_cadence_and_loan_collections_and_missing_phone(dq_env):
    SessionLocal = dq_env["SessionLocal"]
    _, _, _, today_local = get_local_day_bounds_utc()

    db = SessionLocal()
    try:
        lead = LeadModel(
            tenant_id=dq_env["t_a"],
            lead_number="LD-95001",
            full_name="Valeria Mendoza",
            first_name="Valeria",
            last_name="Mendoza",
            phone_primary="9847001122",
            phone_primary_normalized="9847001122",
            product_interest="Personal Loan",
            requested_amount_cents=6000000,
            stage="NEW",
            cadence_step=0,
            owner_user_id=dq_env["u_a"],
            created_by_user_id=dq_env["u_a"],
        )
        lead_no_phone = LeadModel(
            tenant_id=dq_env["t_a"],
            lead_number="LD-95002",
            full_name="Sin Telefono",
            phone_primary="N/A",
            phone_primary_normalized="000",
            product_interest="Personal Loan",
            requested_amount_cents=0,
            stage="NEW",
            cadence_step=0,
            owner_user_id=dq_env["u_a"],
            created_by_user_id=dq_env["u_a"],
        )
        db.add_all([lead, lead_no_phone])

        _, loan = _seed_active_loan(
            db,
            tenant_id=dq_env["t_a"],
            owner_user_id=dq_env["u_a"],
            customer_number="CUST-95001",
            customer_name="Fernando Castillo",
            phone="+52 984 800 3344",
            loan_number="LN-95001",
            idem_key="dq-nudge-loan-1",
            due_date=today_local,
            remaining_cents=425050,
        )
        db.commit()
        lead_id = lead.id
        lead_no_phone_id = lead_no_phone.id
        loan_id = loan.id
    finally:
        db.close()

    c_a, h_a = _login("owner@tenanta.com")

    # CSRF required on nudge and whatsapp-event
    assert c_a.post(f"/api/daily-queue/lead/{lead_id}/nudge").status_code == 403
    assert c_a.post(
        f"/api/daily-queue/lead/{lead_id}/whatsapp-event",
        json={"event": "whatsapp_send_confirmed"},
    ).status_code == 403

    # Opening wa.me via /nudge logs whatsapp_open_requested and does NOT advance cadence_step or last_contact_at
    r_open = c_a.post(f"/api/daily-queue/lead/{lead_id}/nudge", headers=h_a)
    assert r_open.status_code == 200, r_open.text
    open_data = r_open.json()
    assert open_data["event"] == "whatsapp_open_requested"
    assert open_data["entity_type"] == "lead"
    assert open_data["entity_id"] == lead_id
    assert open_data["cadence_step"] == 0
    assert open_data["whatsapp_url"].startswith("https://wa.me/529847001122?text=")
    assert unquote(open_data["whatsapp_url"].split("?text=", 1)[1]) == open_data["message"]

    # Explicit manual confirmation via /whatsapp-event advances cadence: 0->1, 1->2, 2->3, 3->3 (cap 3)
    messages = []
    for expected_step in (1, 2, 3, 3):
        r = c_a.post(
            f"/api/daily-queue/lead/{lead_id}/whatsapp-event",
            json={"event": "whatsapp_send_confirmed"},
            headers=h_a,
        )
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["event"] == "whatsapp_send_confirmed"
        assert data["entity_type"] == "lead"
        assert data["entity_id"] == lead_id
        assert data["cadence_step"] == expected_step
        assert data["logged_at"] is not None
        assert data["whatsapp_url"].startswith("https://wa.me/529847001122?text=")
        assert unquote(data["whatsapp_url"].split("?text=", 1)[1]) == data["message"]
        assert "Valeria" in data["message"]
        assert "$60,000.00 MXN" in data["message"]
        messages.append(data["message"])

    # Templates across steps 1, 2, 3 and general follow-up are distinct
    assert len(set(messages)) == 4

    # Missing/invalid phone handled cleanly without error: /nudge keeps step=0, send_confirmed advances step=1
    r_np_open = c_a.post(f"/api/daily-queue/lead/{lead_no_phone_id}/nudge", headers=h_a)
    assert r_np_open.status_code == 200, r_np_open.text
    assert r_np_open.json()["whatsapp_url"] is None
    assert r_np_open.json()["cadence_step"] == 0

    r_np = c_a.post(
        f"/api/daily-queue/lead/{lead_no_phone_id}/whatsapp-event",
        json={"event": "whatsapp_send_confirmed"},
        headers=h_a,
    )
    assert r_np.status_code == 200, r_np.text
    assert r_np.json()["whatsapp_url"] is None
    assert r_np.json()["cadence_step"] == 1

    # Loan nudge generates friendly collections reminder with amount + due date + wa.me link
    r_ln = c_a.post(f"/api/daily-queue/loan/{loan_id}/nudge", headers=h_a)
    assert r_ln.status_code == 200, r_ln.text
    ln_data = r_ln.json()
    assert ln_data["event"] == "whatsapp_open_requested"
    assert ln_data["entity_type"] == "loan"
    assert ln_data["entity_id"] == loan_id
    assert ln_data["cadence_step"] == 0
    assert ln_data["whatsapp_url"].startswith("https://wa.me/529848003344?text=")
    assert "Fernando" in ln_data["message"]
    assert "LN-95001" in ln_data["message"]
    assert "$4,250.50 MXN" in ln_data["message"]
    assert today_local.isoformat() in ln_data["message"]

    # Verify DB persistence: follow_up_logs + last_contact_at + cadence_step
    db = SessionLocal()
    try:
        lead_ref = db.query(LeadModel).filter(LeadModel.id == lead_id).one()
        assert lead_ref.cadence_step == 3
        assert lead_ref.last_contact_at is not None

        lead_open_logs = (
            db.query(FollowUpLogModel)
            .filter(
                FollowUpLogModel.tenant_id == dq_env["t_a"],
                FollowUpLogModel.entity_type == "lead",
                FollowUpLogModel.entity_id == lead_id,
                FollowUpLogModel.channel == "whatsapp_open_requested",
            )
            .all()
        )
        assert len(lead_open_logs) == 1

        lead_confirmed_logs = (
            db.query(FollowUpLogModel)
            .filter(
                FollowUpLogModel.tenant_id == dq_env["t_a"],
                FollowUpLogModel.entity_type == "lead",
                FollowUpLogModel.entity_id == lead_id,
                FollowUpLogModel.channel == "whatsapp_send_confirmed",
            )
            .all()
        )
        assert len(lead_confirmed_logs) == 4

        loan_logs = (
            db.query(FollowUpLogModel)
            .filter(
                FollowUpLogModel.tenant_id == dq_env["t_a"],
                FollowUpLogModel.entity_type == "loan",
                FollowUpLogModel.entity_id == loan_id,
                FollowUpLogModel.channel == "whatsapp_open_requested",
            )
            .all()
        )
        assert len(loan_logs) == 1
        assert "LN-95001" in loan_logs[0].message_summary
    finally:
        db.close()


def test_06_customer_and_lead_calendar_activities_integrate_with_agenda_and_daily_queue(dq_env):
    """Scheduling calls/appointments for Customers (and Leads) via Agenda integrates with Calendar and Tu Dia en NURA."""
    SessionLocal = dq_env["SessionLocal"]
    _, _, _, today_local = get_local_day_bounds_utc()

    # Seed Customer in Tenant C (CORE-only!) + Customer in Tenant B (for cross-tenant isolation) + Lead in Tenant C
    db = SessionLocal()
    try:
        cust_c = CustomerModel(
            tenant_id=dq_env["t_c"],
            customer_number="CUST-77001",
            entity_type="INDIVIDUAL",
            full_legal_name="Lucia Morales Mendez",
            first_name="Lucia",
            last_name="Morales Mendez",
            phone_primary="9846112233",
            phone_primary_normalized=normalize_phone_number("9846112233"),
            status="ACTIVE",
            verification_status="VERIFIED",
            owner_user_id=dq_env["u_c"],
            created_by_user_id=dq_env["u_c"],
        )
        cust_b = CustomerModel(
            tenant_id=dq_env["t_b"],
            customer_number="CUST-88001",
            entity_type="INDIVIDUAL",
            full_legal_name="Cliente Tenant B",
            first_name="Cliente",
            last_name="Tenant B",
            phone_primary="9846998877",
            phone_primary_normalized=normalize_phone_number("9846998877"),
            status="ACTIVE",
            verification_status="VERIFIED",
            owner_user_id=dq_env["u_b"],
            created_by_user_id=dq_env["u_b"],
        )
        lead_c = LeadModel(
            tenant_id=dq_env["t_c"],
            lead_number="LD-77001",
            full_name="Andres Navarro",
            first_name="Andres",
            last_name="Navarro",
            phone_primary="9846223344",
            phone_primary_normalized=normalize_phone_number("9846223344"),
            product_interest="Personal Loan",
            requested_amount_cents=2500000,
            stage="CONTACTED",
            next_action_at=datetime.now(timezone.utc) + timedelta(days=5),
            next_follow_up_at=datetime.now(timezone.utc) + timedelta(days=5),
            owner_user_id=dq_env["u_c"],
            created_by_user_id=dq_env["u_c"],
        )
        db.add_all([cust_c, cust_b, lead_c])
        db.commit()
        cust_c_id = cust_c.id
        cust_b_id = cust_b.id
        lead_c_id = lead_c.id
    finally:
        db.close()

    c_c, h_c = _login("owner@tenantc.com")  # CORE-only tenant!
    sched_today = f"{today_local.isoformat()}T11:30"

    # 1. Validation: neither lead_id nor customer_id -> 422; both -> 422; cross-tenant customer -> 404
    r_empty = c_c.post(
        "/api/leads/calendar",
        json={"activity_type": "MEETING", "scheduled_at": sched_today},
        headers=h_c,
    )
    assert r_empty.status_code == 422

    r_both = c_c.post(
        "/api/leads/calendar",
        json={"lead_id": lead_c_id, "customer_id": cust_c_id, "activity_type": "CALL", "scheduled_at": sched_today},
        headers=h_c,
    )
    assert r_both.status_code == 422

    r_cross = c_c.post(
        "/api/leads/calendar",
        json={"customer_id": cust_b_id, "activity_type": "CALL", "scheduled_at": sched_today},
        headers=h_c,
    )
    assert r_cross.status_code == 404

    # 2. Schedule an in-person appointment for Customer on CORE-only tenant
    r_cust_appt = c_c.post(
        "/api/leads/calendar",
        json={
            "customer_id": cust_c_id,
            "activity_type": "MEETING",
            "scheduled_at": sched_today,
            "notes": "Firma de documentos en sucursal",
        },
        headers=h_c,
    )
    assert r_cust_appt.status_code == 201, r_cust_appt.text
    appt = r_cust_appt.json()
    assert appt["contact_type"] == "customer"
    assert appt["entity_kind"] == "CUSTOMER"
    assert appt["customer_id"] == cust_c_id
    assert appt["lead_id"] is None
    assert appt["record_number"] == "CUST-77001"
    assert appt["person_name"] == "Lucia Morales Mendez"
    assert appt["phone_primary"] == "9846112233"
    assert appt["activity_type"] == "MEETING"
    assert appt["interaction_id"] is not None

    # Also schedule a call today for Lead in same tenant
    r_lead_appt = c_c.post(
        "/api/leads/calendar",
        json={
            "lead_id": lead_c_id,
            "activity_type": "CALL",
            "scheduled_at": f"{today_local.isoformat()}T10:15",
            "notes": "Confirmar requisitos del credito",
        },
        headers=h_c,
    )
    assert r_lead_appt.status_code == 201, r_lead_appt.text
    assert r_lead_appt.json()["contact_type"] == "lead"

    # 3. Verify GET /api/leads/calendar returns BOTH Customer and Lead with full contact metadata
    r_cal = c_c.get(f"/api/leads/calendar?year={today_local.year}&month={today_local.month}")
    assert r_cal.status_code == 200, r_cal.text
    cal_events = r_cal.json()["events"]
    cust_events = [e for e in cal_events if e["contact_type"] == "customer" and e["customer_id"] == cust_c_id]
    lead_events = [e for e in cal_events if e["contact_type"] == "lead" and e["lead_id"] == lead_c_id]
    assert len(cust_events) == 1
    assert cust_events[0]["record_number"] == "CUST-77001"
    assert cust_events[0]["person_name"] == "Lucia Morales Mendez"
    assert cust_events[0]["phone_primary"] == "9846112233"
    assert cust_events[0]["activity_type"] == "MEETING"
    assert len(lead_events) >= 1
    assert lead_events[0]["record_number"] == "LD-77001"
    assert lead_events[0]["phone_primary"] == "9846223344"
    assert lead_events[0]["notes"] == "Confirmar requisitos del credito"

    # 4. Verify BOTH appear inside "Tu Dia en NURA" -> due_today (even on CORE-only tenant)
    r_dq = c_c.get("/api/daily-queue")
    assert r_dq.status_code == 200, r_dq.text
    dq_data = r_dq.json()
    assert dq_data["collections_due"] == []  # CORE-only stays clean
    due_today = dq_data["due_today"]
    cust_dq = [i for i in due_today if i["entity_type"] == "customer" and i["entity_id"] == cust_c_id]
    lead_dq = [i for i in due_today if i["entity_type"] == "lead" and i["entity_id"] == lead_c_id]
    assert len(cust_dq) == 1
    assert cust_dq[0]["contact_type"] == "customer"
    assert cust_dq[0]["activity_type"] == "MEETING"
    assert cust_dq[0]["reference_code"] == "CUST-77001"
    assert cust_dq[0]["phone"] == "9846112233"
    assert cust_dq[0]["last_note"] == "Firma de documentos en sucursal"
    assert len(lead_dq) == 1
    assert lead_dq[0]["contact_type"] == "lead"
    assert lead_dq[0]["activity_type"] == "CALL"

    # 5. WhatsApp nudge on Customer appointment generates wa.me URL and logs WHATSAPP interaction
    r_nudge = c_c.post(f"/api/daily-queue/customer/{cust_c_id}/nudge", headers=h_c)
    assert r_nudge.status_code == 200, r_nudge.text
    nudge_data = r_nudge.json()
    assert nudge_data["entity_type"] == "customer"
    assert nudge_data["whatsapp_url"].startswith("https://wa.me/529846112233?text=")
    assert "Lucia" in nudge_data["message"]
    assert "cita" in nudge_data["message"].lower()

    # 6. Mark Customer appointment completed via POST /api/daily-queue/customer/{id}/result -> clears from due_today
    r_done = c_c.post(
        f"/api/daily-queue/customer/{cust_c_id}/result",
        json={
            "note": "Cita completada, documentos firmados",
            "channel": "meeting",
            "interaction_id": cust_dq[0]["interaction_id"],
        },
        headers=h_c,
    )
    assert r_done.status_code == 200, r_done.text
    assert r_done.json()["next_action_at"] is None

    r_dq_after = c_c.get("/api/daily-queue")
    assert r_dq_after.status_code == 200
    assert [i for i in r_dq_after.json()["due_today"] if i["entity_type"] == "customer" and i["entity_id"] == cust_c_id] == []

    # 7. Reschedule workflow: schedule overdue customer call, then reschedule +3 days -> leaves due_today & moves in calendar
    yesterday_iso = (today_local - timedelta(days=1)).isoformat()
    r_overdue = c_c.post(
        "/api/leads/calendar",
        json={
            "customer_id": cust_c_id,
            "activity_type": "CALL",
            "scheduled_at": f"{yesterday_iso}T09:00",
            "notes": "Llamada vencida de seguimiento",
        },
        headers=h_c,
    )
    assert r_overdue.status_code == 201, r_overdue.text

    r_dq_ov = c_c.get("/api/daily-queue")
    ov_items = [i for i in r_dq_ov.json()["due_today"] if i["entity_type"] == "customer" and i["entity_id"] == cust_c_id]
    assert len(ov_items) == 1
    assert ov_items[0]["urgency_label"] == "Atrasado"

    future_day = today_local + timedelta(days=3)
    r_resched = c_c.post(
        f"/api/daily-queue/customer/{cust_c_id}/result",
        json={
            "note": "Cliente pidio llamar en 3 dias",
            "channel": "call",
            "next_action_at": f"{future_day.isoformat()}T15:00",
        },
        headers=h_c,
    )
    assert r_resched.status_code == 200, r_resched.text
    assert r_resched.json()["next_action_at"] is not None

    r_dq_final = c_c.get("/api/daily-queue")
    assert [i for i in r_dq_final.json()["due_today"] if i["entity_type"] == "customer" and i["entity_id"] == cust_c_id] == []

    r_cal_future = c_c.get(f"/api/leads/calendar?year={future_day.year}&month={future_day.month}")
    assert r_cal_future.status_code == 200
    future_cust_events = [
        e for e in r_cal_future.json()["events"]
        if e["contact_type"] == "customer" and e["customer_id"] == cust_c_id and e["date"] == future_day.isoformat()
    ]
    assert len(future_cust_events) == 1

    # Verify Tenant B cannot see Tenant C's customer appointment in calendar or daily queue
    c_b, h_b = _login("owner@tenantb.com")
    r_b_cal = c_b.get(f"/api/leads/calendar?year={future_day.year}&month={future_day.month}")
    assert all(e["customer_id"] != cust_c_id for e in r_b_cal.json()["events"])
    assert c_b.post(f"/api/daily-queue/customer/{cust_c_id}/nudge", headers=h_b).status_code == 404

    # Verify interaction history on Customer recorded the WhatsApp nudge and result notes
    db = SessionLocal()
    try:
        inters = (
            db.query(InteractionModel)
            .filter(InteractionModel.tenant_id == dq_env["t_c"], InteractionModel.customer_id == cust_c_id)
            .all()
        )
        assert any(i.interaction_type == "WHATSAPP" for i in inters)
        assert any("Cita completada" in i.content for i in inters)
    finally:
        db.close()


def test_07_calendar_disposition_outcomes_for_leads_and_customers_core_only_and_isolation(dq_env):
    """
    CORE appointment disposition (`POST /api/leads/calendar/disposition`):
    - Covers all 4 outcomes (attended, no_show, rescheduled, cancelled) for BOTH Lead and Customer.
    - Works on CORE-only tenant (no COMMERCE/LENDING/BROKER).
    - Logs history visible in Recent CRM Activity (`GET /api/dashboard/summary`) and follow_up_logs (leads).
    - no_show returns Spanish WhatsApp reschedule suggestion + wa.me URL.
    - Enforces multi-tenant isolation (404 across tenants, zero mutations).
    """
    SessionLocal = dq_env["SessionLocal"]
    today_local = get_local_day_bounds_utc()[3]
    tomorrow_local = today_local + timedelta(days=1)

    db = SessionLocal()
    try:
        cust_c = CustomerModel(
            tenant_id=dq_env["t_c"],
            customer_number="CUST-78001",
            entity_type="INDIVIDUAL",
            first_name="Valeria",
            last_name="Soto Rivas",
            full_legal_name="Valeria Soto Rivas",
            phone_primary="9846334455",
            phone_primary_normalized="9846334455",
            status="ACTIVE",
            verification_status="VERIFIED",
            owner_user_id=dq_env["u_c"],
            created_by_user_id=dq_env["u_c"],
        )
        lead_c = LeadModel(
            tenant_id=dq_env["t_c"],
            lead_number="LD-78001",
            entity_type="INDIVIDUAL",
            first_name="Diego",
            last_name="Navarro Cruz",
            full_name="Diego Navarro Cruz",
            phone_primary="9846445566",
            phone_primary_normalized="9846445566",
            stage="QUALIFIED",
            source="REFERRAL",
            product_interest="Commercial",
            requested_amount_cents=1500000,
            owner_user_id=dq_env["u_c"],
            created_by_user_id=dq_env["u_c"],
        )
        db.add_all([cust_c, lead_c])
        db.commit()
        db.refresh(cust_c)
        db.refresh(lead_c)
        cust_c_id = cust_c.id
        lead_c_id = lead_c.id
    finally:
        db.close()

    c_c, h_c = _login("owner@tenantc.com")
    c_b, h_b = _login("owner@tenantb.com")

    # Validation checks (422)
    assert c_c.post(
        "/api/leads/calendar/disposition",
        json={"contact_type": "invalid", "contact_id": lead_c_id, "outcome": "attended"},
        headers=h_c,
    ).status_code == 422
    assert c_c.post(
        "/api/leads/calendar/disposition",
        json={"contact_type": "lead", "contact_id": lead_c_id, "outcome": "unknown"},
        headers=h_c,
    ).status_code == 422
    assert c_c.post(
        "/api/leads/calendar/disposition",
        json={"contact_type": "lead", "contact_id": lead_c_id, "outcome": "rescheduled"},
        headers=h_c,
    ).status_code == 422

    # --- LEAD FLOW: all 4 outcomes on CORE-only tenant ---
    r_sched_l1 = c_c.post(
        "/api/leads/calendar",
        json={
            "lead_id": lead_c_id,
            "activity_type": "MEETING",
            "scheduled_at": f"{today_local.isoformat()}T09:30",
            "notes": "Presentacion inicial",
        },
        headers=h_c,
    )
    assert r_sched_l1.status_code == 201, r_sched_l1.text

    # 1. Lead rescheduled -> moves from today to tomorrow & logs RESCHEDULED
    r_l_resched = c_c.post(
        "/api/leads/calendar/disposition",
        json={
            "contact_type": "lead",
            "contact_id": lead_c_id,
            "outcome": "rescheduled",
            "next_action_at": f"{tomorrow_local.isoformat()}T11:00",
            "note": "Pidió moverla a mañana",
        },
        headers=h_c,
    )
    assert r_l_resched.status_code == 200, r_l_resched.text
    d_lr = r_l_resched.json()
    assert d_lr["outcome"] == "rescheduled"
    assert d_lr["rescheduled_date"] == tomorrow_local.isoformat()
    assert d_lr["rescheduled_time"] == "11:00"

    r_cal_l_tom = c_c.get(f"/api/leads/calendar?year={tomorrow_local.year}&month={tomorrow_local.month}")
    assert r_cal_l_tom.status_code == 200
    l_tom_events = [e for e in r_cal_l_tom.json()["events"] if e["contact_type"] == "lead" and e["lead_id"] == lead_c_id]
    assert len(l_tom_events) == 1
    assert l_tom_events[0]["date"] == tomorrow_local.isoformat()
    assert l_tom_events[0]["time"] == "11:00"

    # 2. Lead attended -> clears scheduled appointment & logs ATTENDED
    r_l_att = c_c.post(
        "/api/leads/calendar/disposition",
        json={
            "contact_type": "lead",
            "contact_id": lead_c_id,
            "outcome": "attended",
            "note": "Interesado en avanzar",
        },
        headers=h_c,
    )
    assert r_l_att.status_code == 200, r_l_att.text
    assert r_l_att.json()["outcome"] == "attended"
    assert "Interesado en avanzar" in r_l_att.json()["note"]
    r_cal_after_att = c_c.get(f"/api/leads/calendar?year={tomorrow_local.year}&month={tomorrow_local.month}")
    assert all(e["lead_id"] != lead_c_id for e in r_cal_after_att.json()["events"])

    # 3. Lead no_show -> clears appointment & returns WhatsApp reschedule link
    assert c_c.post(
        "/api/leads/calendar",
        json={"lead_id": lead_c_id, "activity_type": "MEETING", "scheduled_at": f"{today_local.isoformat()}T13:00"},
        headers=h_c,
    ).status_code == 201
    r_l_ns = c_c.post(
        "/api/leads/calendar/disposition",
        json={"contact_type": "lead", "contact_id": lead_c_id, "outcome": "no_show", "note": "No llegó"},
        headers=h_c,
    )
    assert r_l_ns.status_code == 200, r_l_ns.text
    d_lns = r_l_ns.json()
    assert d_lns["outcome"] == "no_show"
    assert d_lns["whatsapp_url"].startswith("https://wa.me/529846445566?text=")
    assert "reagendemos" in (d_lns["whatsapp_message"] or "").lower()

    # 4. Lead cancelled -> clears appointment & logs CANCELLED
    assert c_c.post(
        "/api/leads/calendar",
        json={"lead_id": lead_c_id, "activity_type": "CALL", "scheduled_at": f"{today_local.isoformat()}T14:00"},
        headers=h_c,
    ).status_code == 201
    r_l_can = c_c.post(
        "/api/leads/calendar/disposition",
        json={"contact_type": "lead", "contact_id": lead_c_id, "outcome": "cancelled", "note": "Canceló por viaje"},
        headers=h_c,
    )
    assert r_l_can.status_code == 200, r_l_can.text
    assert r_l_can.json()["outcome"] == "cancelled"
    r_cal_l_final = c_c.get(f"/api/leads/calendar?year={today_local.year}&month={today_local.month}")
    assert all(e["lead_id"] != lead_c_id for e in r_cal_l_final.json()["events"])

    # --- CUSTOMER FLOW: all 4 outcomes + multi-appointment precision via interaction_id ---
    r_c1 = c_c.post(
        "/api/leads/calendar",
        json={"customer_id": cust_c_id, "activity_type": "MEETING", "scheduled_at": f"{today_local.isoformat()}T10:00", "notes": "Cita 1"},
        headers=h_c,
    )
    r_c2 = c_c.post(
        "/api/leads/calendar",
        json={"customer_id": cust_c_id, "activity_type": "CALL", "scheduled_at": f"{today_local.isoformat()}T16:00", "notes": "Cita 2"},
        headers=h_c,
    )
    assert r_c1.status_code == 201 and r_c2.status_code == 201
    inter_c1_id = r_c1.json()["interaction_id"]
    inter_c2_id = r_c2.json()["interaction_id"]

    # 1. Customer attended ONLY on inter_c1 -> inter_c2 stays scheduled!
    r_c_att = c_c.post(
        "/api/leads/calendar/disposition",
        json={
            "contact_type": "customer",
            "contact_id": cust_c_id,
            "interaction_id": inter_c1_id,
            "outcome": "attended",
            "note": "Revisión completada",
        },
        headers=h_c,
    )
    assert r_c_att.status_code == 200, r_c_att.text
    r_cal_c_mid = c_c.get(f"/api/leads/calendar?year={today_local.year}&month={today_local.month}")
    c_mid_events = [e for e in r_cal_c_mid.json()["events"] if e["contact_type"] == "customer" and e["customer_id"] == cust_c_id]
    assert len(c_mid_events) == 1
    assert c_mid_events[0]["interaction_id"] == inter_c2_id

    # 2. Customer rescheduled on inter_c2 -> moves to tomorrow
    r_c_resched = c_c.post(
        "/api/leads/calendar/disposition",
        json={
            "contact_type": "customer",
            "contact_id": cust_c_id,
            "interaction_id": inter_c2_id,
            "outcome": "rescheduled",
            "next_action_at": f"{tomorrow_local.isoformat()}T12:30",
            "note": "Reagendada al mediodía",
        },
        headers=h_c,
    )
    assert r_c_resched.status_code == 200, r_c_resched.text
    assert r_c_resched.json()["rescheduled_date"] == tomorrow_local.isoformat()
    assert r_c_resched.json()["rescheduled_time"] == "12:30"

    # 3. Customer no_show -> clears rescheduled slot & returns wa.me URL
    r_c_ns = c_c.post(
        "/api/leads/calendar/disposition",
        json={"contact_type": "customer", "contact_id": cust_c_id, "outcome": "no_show"},
        headers=h_c,
    )
    assert r_c_ns.status_code == 200, r_c_ns.text
    d_cns = r_c_ns.json()
    assert d_cns["outcome"] == "no_show"
    assert d_cns["whatsapp_url"].startswith("https://wa.me/529846334455?text=")
    assert "reagendemos" in (d_cns["whatsapp_message"] or "").lower()

    # 4. Customer cancelled -> clears appointment & logs CANCELLED
    r_c3 = c_c.post(
        "/api/leads/calendar",
        json={"customer_id": cust_c_id, "activity_type": "CALL", "scheduled_at": f"{today_local.isoformat()}T18:00"},
        headers=h_c,
    )
    assert r_c3.status_code == 201
    r_c_can = c_c.post(
        "/api/leads/calendar/disposition",
        json={"contact_type": "customer", "contact_id": cust_c_id, "outcome": "cancelled", "note": "Ya resuelto por teléfono"},
        headers=h_c,
    )
    assert r_c_can.status_code == 200, r_c_can.text
    assert r_c_can.json()["outcome"] == "cancelled"

    # Verify Recent CRM Activity in CORE dashboard reflects the recorded dispositions
    r_dash = c_c.get("/api/dashboard/summary")
    assert r_dash.status_code == 200
    recent_outcomes = {item.get("outcome") for item in r_dash.json().get("recent_activity", [])}
    assert "CANCELLED" in recent_outcomes
    assert "NO_SHOW" in recent_outcomes

    # Multi-tenant isolation: Tenant B receives 404 on Tenant C's lead & customer
    assert c_b.post(
        "/api/leads/calendar/disposition",
        json={"contact_type": "lead", "contact_id": lead_c_id, "outcome": "attended"},
        headers=h_b,
    ).status_code == 404
    assert c_b.post(
        "/api/leads/calendar/disposition",
        json={"contact_type": "customer", "contact_id": cust_c_id, "outcome": "attended"},
        headers=h_b,
    ).status_code == 404

    # Verify follow_up_logs recorded lead dispositions
    db = SessionLocal()
    try:
        lead_logs = (
            db.query(FollowUpLogModel)
            .filter(
                FollowUpLogModel.tenant_id == dq_env["t_c"],
                FollowUpLogModel.entity_type == "lead",
                FollowUpLogModel.entity_id == lead_c_id,
            )
            .all()
        )
        assert len(lead_logs) >= 4
    finally:
        db.close()


def test_calendar_quick_create_and_conflicts(dq_env):
    client, headers = _login("owner@tenantc.com")
    url = "/api/leads/calendar"
    slot = {"activity_type": "MEETING", "scheduled_at": "2027-05-07T11:30",
            "notes": "Primera visita", "check_conflicts": True}
    contact = {"first_name": "Ana", "last_name": "Luna", "phone_primary": "6641234500"}
    payload = dict(slot, new_lead=contact)
    assert client.post(url, json=payload).status_code == 403
    assert client.post(url, headers=headers, json=dict(payload, customer_id=1)).status_code == 422
    created = client.post(url, headers=headers, json=payload)
    assert created.status_code == 201, created.text
    lead = created.json()["lead_id"]
    assert client.get("/api/leads?stage=OPEN&search=6641234500").json()["items"][0]["id"] == lead
    assert client.post(url, headers=headers, json=payload).json()["detail"]["code"] == "DUPLICATE_PHONE"
    assert client.post(url, headers=headers, json=dict(slot, lead_id=lead, check_conflicts=False)).status_code == 409
    second = dict(slot, new_lead=dict(contact, phone_primary="6641234501"))
    conflict = client.post(url, headers=headers, json=second)
    assert conflict.status_code == 409 and conflict.json()["detail"]["code"] == "SLOT_OCCUPIED"
    assert client.get("/api/leads?search=6641234501").json()["total"] == 0
    assert client.post(url, headers=headers, json=dict(second, check_conflicts=False)).status_code == 201
    other, other_headers = _login("owner@tenantb.com")
    assert other.post(url, headers=other_headers, json=dict(slot, lead_id=lead)).status_code == 404
    assert other.post(url, headers=other_headers, json=payload).status_code == 201
    with dq_env["SessionLocal"]() as db:
        assert db.query(InteractionModel).filter_by(lead_id=lead).count() == 1
        db.get(UserModel, dq_env["u_c"]).role = "OPERATIONS_OFFICER"
        db.commit()
    assert client.post(url, headers=headers, json=payload).status_code == 403
    existing = dict(slot, lead_id=lead, scheduled_at="2027-05-08T12:30")
    assert client.post(url, headers=headers, json=existing).status_code == 201


def test_filtered_lead_totals_and_tenant_counters(dq_env, monkeypatch):
    from routers import leads
    start = datetime(2027, 1, 2, tzinfo=timezone.utc)
    end = start + timedelta(days=1) - timedelta(microseconds=1)
    horizon = end + timedelta(days=7)
    monkeypatch.setattr(leads, "get_local_day_bounds_utc", lambda: (start, end, horizon, start.date()))
    client, _ = _login("owner@tenantc.com")
    assert client.get("/api/leads").json()["call_list_counts"]["open_total"] == 0
    with dq_env["SessionLocal"]() as db:
        for i, (stage, when, org) in enumerate([
            ("NEW", None, "c"), ("CONTACTED", None, "c"), ("NEW", start, "c"),
            ("CONTACTED", end, "c"), ("NEW", horizon, "c"),
            ("NEW", start - timedelta(seconds=1), "c"),
            ("NEW", horizon + timedelta(seconds=1), "c"),
            ("LOST", start, "c"), ("NEW", start, "b"),
        ]):
            db.add(LeadModel(tenant_id=dq_env["t_" + org], lead_number=f"TEST-{i}",
                             full_name=f"Persona {i}", stage=stage, next_follow_up_at=when,
                             phone_primary=f"551111111{i}", phone_primary_normalized=f"551111111{i}",
                             owner_user_id=dq_env["u_" + org], created_by_user_id=dq_env["u_" + org]))
        db.commit()
    for params, count in [({"stage": "OPEN"}, 7), ({"search": "Persona 2"}, 1),
                          ({"stage": "LOST"}, 1), ({"search": "ausente"}, 0)]:
        res = client.get("/api/leads", params={**params, "page": 10, "page_size": 1})
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["items"] == [] and data["total"] == count
        assert data["call_list_counts"] == {"open_total": 7, "overdue": 1, "today": 3, "upcoming": 1}

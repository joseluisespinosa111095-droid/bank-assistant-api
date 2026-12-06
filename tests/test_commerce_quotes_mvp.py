"""Tests for NURA COMMERCE — Entrega 1 (Catalogo Ligero + Cotizador WhatsApp).

Covers:
1. Alembic migration 018 upgrade, downgrade (018->017), re-upgrade (017->018),
   offline PostgreSQL SQL generation, schema constraints, COMMERCE assignability,
   and AST purity (zero Lending/Broker cross-imports; zero HTTP in services/commerce.py).
2. Catalog CRUD (GET/POST/PATCH/DELETE soft delete `is_active=False`, CSRF & validation).
3. Quote creation with Lead (`lead_id`) and Customer (`customer_id`), sequential
   per-tenant numbering (`COT-00001`), server-side subtotal/total calculation,
   mandatory `next_action_at` for open quotes (default +24h), contact metadata
   for WhatsApp links, and exact `open_pipeline_amount` calculation across statuses.
4. Strict multi-tenant isolation across two COMMERCE tenants and 403 gating for
   CORE-only tenants without COMMERCE enabled.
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
from core.utils import normalize_phone_number
from models import (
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
def commerce_template_db(tmp_path_factory) -> Path:
    tmpl_dir = tmp_path_factory.mktemp("commerce_mvp_template")
    tmpl_db = tmpl_dir / "template_018.db"
    db_url = f"sqlite:///{tmpl_db.as_posix()}"
    res = _run_alembic(["upgrade", "head"], db_url)
    assert res.returncode == 0, f"Alembic upgrade head failed:\n{res.stdout}\n{res.stderr}"
    return tmpl_db


@pytest.fixture()
def commerce_env(commerce_template_db: Path, tmp_path: Path):
    db_file = tmp_path / "commerce_case.db"
    shutil.copy2(commerce_template_db, db_file)
    eng = _make_sqlite_engine(db_file)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=eng)

    db = SessionLocal()
    try:
        pw_hash = main.pwd_context.hash("StrongPass123!")

        # Tenant A: CORE + COMMERCE
        t_a = TenantModel(name="Comercial Alpha", slug="commerce-alpha", is_active=True)
        db.add(t_a)
        db.flush()
        db.add_all([
            TenantModuleModel(tenant_id=t_a.id, module_code="CORE", is_enabled=True),
            TenantModuleModel(tenant_id=t_a.id, module_code="COMMERCE", is_enabled=True),
        ])
        ensure_tenant_sequences_for_modules(db, t_a.id, ["CORE", "COMMERCE"])
        u_a = UserModel(
            tenant_id=t_a.id,
            email="owner@alpha-comm.io",
            full_name="Alpha Owner",
            password_hash=pw_hash,
            role="OWNER_ADMIN",
            is_superadmin=False,
            is_active=True,
        )

        # Tenant B: CORE + COMMERCE (for strict cross-tenant isolation)
        t_b = TenantModel(name="Comercial Beta", slug="commerce-beta", is_active=True)
        db.add(t_b)
        db.flush()
        db.add_all([
            TenantModuleModel(tenant_id=t_b.id, module_code="CORE", is_enabled=True),
            TenantModuleModel(tenant_id=t_b.id, module_code="COMMERCE", is_enabled=True),
        ])
        ensure_tenant_sequences_for_modules(db, t_b.id, ["CORE", "COMMERCE"])
        u_b = UserModel(
            tenant_id=t_b.id,
            email="owner@beta-comm.io",
            full_name="Beta Owner",
            password_hash=pw_hash,
            role="OWNER_ADMIN",
            is_superadmin=False,
            is_active=True,
        )

        # Tenant C: CORE-only (NO COMMERCE)
        t_c = TenantModel(name="Core Solo", slug="core-solo-comm", is_active=True)
        db.add(t_c)
        db.flush()
        db.add(TenantModuleModel(tenant_id=t_c.id, module_code="CORE", is_enabled=True))
        ensure_tenant_sequences_for_modules(db, t_c.id, ["CORE"])
        u_c = UserModel(
            tenant_id=t_c.id,
            email="owner@core-solo.io",
            full_name="Core Owner",
            password_hash=pw_hash,
            role="OWNER_ADMIN",
            is_superadmin=False,
            is_active=True,
        )

        db.add_all([u_a, u_b, u_c])
        db.flush()

        # Seed a Lead and Customer in Tenant A, and a Lead in Tenant B
        lead_a = LeadModel(
            tenant_id=t_a.id,
            lead_number="LD-00001",
            full_name="Sofia Herrera",
            first_name="Sofia",
            last_name="Herrera",
            phone_primary="9841112233",
            phone_primary_normalized=normalize_phone_number("9841112233"),
            product_interest="Personal Loan",
            requested_amount_cents=0,
            stage="CONTACTED",
            next_action_at=datetime.now(timezone.utc) + timedelta(days=2),
            owner_user_id=u_a.id,
            created_by_user_id=u_a.id,
        )
        cust_a = CustomerModel(
            tenant_id=t_a.id,
            customer_number="CUST-00001",
            entity_type="INDIVIDUAL",
            full_legal_name="Diego Salinas",
            first_name="Diego",
            last_name="Salinas",
            phone_primary="9845556677",
            phone_primary_normalized=normalize_phone_number("9845556677"),
            status="ACTIVE",
            verification_status="VERIFIED",
            owner_user_id=u_a.id,
            created_by_user_id=u_a.id,
        )
        lead_b = LeadModel(
            tenant_id=t_b.id,
            lead_number="LD-00001",
            full_name="Prospecto Beta",
            first_name="Prospecto",
            last_name="Beta",
            phone_primary="9849990000",
            phone_primary_normalized=normalize_phone_number("9849990000"),
            product_interest="Personal Loan",
            requested_amount_cents=0,
            stage="NEW",
            next_action_at=datetime.now(timezone.utc) + timedelta(days=2),
            owner_user_id=u_b.id,
            created_by_user_id=u_b.id,
        )
        db.add_all([lead_a, cust_a, lead_b])
        db.commit()

        ids = {
            "t_a": t_a.id,
            "u_a": u_a.id,
            "lead_a": lead_a.id,
            "cust_a": cust_a.id,
            "t_b": t_b.id,
            "u_b": u_b.id,
            "lead_b": lead_b.id,
            "t_c": t_c.id,
            "u_c": u_c.id,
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


def test_01_migration_018_upgrade_downgrade_pg_sql_and_ast_purity(tmp_path: Path):
    # AST purity checks: services/commerce.py HTTP-free & zero Lending/Broker cross-imports
    svc_imports = _extract_imports(REPO_ROOT / "services" / "commerce.py")
    assert not any(tok in imp.lower() for imp in svc_imports for tok in ("fastapi", "starlette", "loan", "lending", "broker"))

    router_imports = _extract_imports(REPO_ROOT / "routers" / "commerce.py")
    assert not any(tok in imp.lower() for imp in router_imports for tok in ("loan", "lending", "broker"))

    db_file = tmp_path / "mig018.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    r_up = _run_alembic(["upgrade", "head"], db_url)
    assert r_up.returncode == 0, f"alembic upgrade head failed:\n{r_up.stdout}\n{r_up.stderr}"

    eng = _make_sqlite_engine(db_file)
    try:
        insp = inspect(eng)
        tables = set(insp.get_table_names())
        assert {"commerce_items", "commerce_quotes", "commerce_quote_items"}.issubset(tables)

        with eng.connect() as conn:
            assert int(conn.execute(text("SELECT version_num FROM alembic_version")).scalar()) >= 18
            assert bool(
                conn.execute(text("SELECT is_assignable FROM platform_modules WHERE code = 'COMMERCE'")).scalar()
            ) is True
            assert bool(
                conn.execute(text("SELECT is_assignable FROM platform_modules WHERE code = 'FINANCING'")).scalar()
            ) is False
            # No automatic backfill of COMMERCE onto existing default-org tenant
            assert conn.execute(text("SELECT COUNT(*) FROM tenant_modules WHERE module_code = 'COMMERCE'")).scalar() == 0
    finally:
        eng.dispose()

    assert int(main.EXPECTED_ALEMBIC_REVISION) >= 18

    # Clean downgrade 018 -> 017
    r_down = _run_alembic(["downgrade", "017"], db_url)
    assert r_down.returncode == 0, f"downgrade 017 failed:\n{r_down.stdout}\n{r_down.stderr}"
    eng = _make_sqlite_engine(db_file)
    try:
        tables_after = set(inspect(eng).get_table_names())
        assert "commerce_items" not in tables_after
        assert "commerce_quotes" not in tables_after
        assert "commerce_quote_items" not in tables_after
        with eng.connect() as conn:
            assert bool(
                conn.execute(text("SELECT is_assignable FROM platform_modules WHERE code = 'COMMERCE'")).scalar()
            ) is False
    finally:
        eng.dispose()

    # Re-upgrade 017 -> 018
    r_reup = _run_alembic(["upgrade", "018"], db_url)
    assert r_reup.returncode == 0, f"re-upgrade 018 failed:\n{r_reup.stdout}\n{r_reup.stderr}"

    # Offline PostgreSQL SQL verification
    pg_url = "postgresql://user:pass@localhost:5432/nura_test"
    r_pg_up = _run_alembic(["upgrade", "017:018", "--sql"], pg_url)
    assert r_pg_up.returncode == 0, r_pg_up.stderr
    assert "CREATE TABLE commerce_items" in r_pg_up.stdout
    assert "CREATE TABLE commerce_quotes" in r_pg_up.stdout
    assert "CREATE TABLE commerce_quote_items" in r_pg_up.stdout
    assert "ON DELETE CASCADE" in r_pg_up.stdout

    r_pg_down = _run_alembic(["downgrade", "018:017", "--sql"], pg_url)
    assert r_pg_down.returncode == 0, r_pg_down.stderr
    assert "DROP TABLE commerce_quote_items" in r_pg_down.stdout


def test_02_commerce_catalog_crud_and_soft_delete(commerce_env):
    c_a, h_a = _login("owner@alpha-comm.io")
    try:
        # CSRF required
        assert c_a.post(
            "/api/commerce/items",
            json={"name": "Sin CSRF", "item_type": "service", "unit_price": 500},
        ).status_code == 403

        # Validation errors
        assert c_a.post(
            "/api/commerce/items",
            headers=h_a,
            json={"name": "Invalido", "item_type": "subscription", "unit_price": 500},
        ).status_code == 422
        assert c_a.post(
            "/api/commerce/items",
            headers=h_a,
            json={"name": "Negativo", "item_type": "product", "unit_price": -10},
        ).status_code == 422

        # Create service & product
        r1 = c_a.post(
            "/api/commerce/items",
            headers=h_a,
            json={
                "name": "Diagnostico Empresarial",
                "item_type": "service",
                "unit_price": 2500.50,
                "description": "Sesion de evaluacion integral",
            },
        )
        assert r1.status_code == 201, r1.text
        item1 = r1.json()
        assert item1["item_type"] == "service"
        assert item1["unit_price"] == 2500.5
        assert item1["is_active"] is True

        r2 = c_a.post(
            "/api/commerce/items",
            headers=h_a,
            json={"name": "Kit de Instalacion", "item_type": "product", "unit_price": 1200},
        )
        assert r2.status_code == 201, r2.text
        item2 = r2.json()
        assert item2["item_type"] == "product"

        # Update price
        r_upd = c_a.patch(
            f"/api/commerce/items/{item1['id']}",
            headers=h_a,
            json={"unit_price": 3000.00},
        )
        assert r_upd.status_code == 200, r_upd.text
        assert r_upd.json()["unit_price"] == 3000.0

        # Soft delete item2 (is_active=False)
        r_del = c_a.delete(f"/api/commerce/items/{item2['id']}", headers=h_a)
        assert r_del.status_code == 200, r_del.text
        assert r_del.json()["is_active"] is False

        # Active listing hides deactivated item; include_inactive=true reveals it
        r_list = c_a.get("/api/commerce/items")
        assert r_list.status_code == 200
        assert [i["id"] for i in r_list.json()["items"]] == [item1["id"]]

        r_list_all = c_a.get("/api/commerce/items?include_inactive=true")
        assert r_list_all.status_code == 200
        assert {i["id"] for i in r_list_all.json()["items"]} == {item1["id"], item2["id"]}
    finally:
        c_a.close()


def test_03_quotes_with_lead_and_customer_open_pipeline_calculation(commerce_env):
    c_a, h_a = _login("owner@alpha-comm.io")
    try:
        cat = c_a.post(
            "/api/commerce/items",
            headers=h_a,
            json={"name": "Consultoria Comercial", "item_type": "service", "unit_price": 2500.00},
        ).json()

        # Must specify either lead_id OR customer_id (not neither, not both)
        assert c_a.post(
            "/api/commerce/quotes",
            headers=h_a,
            json={"items": [{"item_id": cat["id"], "quantity": 1}]},
        ).status_code == 422
        assert c_a.post(
            "/api/commerce/quotes",
            headers=h_a,
            json={
                "lead_id": commerce_env["lead_a"],
                "customer_id": commerce_env["cust_a"],
                "items": [{"item_id": cat["id"], "quantity": 1}],
            },
        ).status_code == 422

        # Explicit null next_action_at on open status -> 422
        assert c_a.post(
            "/api/commerce/quotes",
            headers=h_a,
            json={
                "lead_id": commerce_env["lead_a"],
                "status": "quoted",
                "next_action_at": None,
                "items": [{"item_id": cat["id"], "quantity": 1}],
            },
        ).status_code == 422

        # 1. Create Quote #1 for Lead (omits next_action_at -> auto +24h; backend computes subtotals & total)
        r_q1 = c_a.post(
            "/api/commerce/quotes",
            headers=h_a,
            json={
                "lead_id": commerce_env["lead_a"],
                "notes": "Vigencia 7 dias",
                "items": [
                    {"item_id": cat["id"], "quantity": 2},  # 2 * 2500.00 = 5000.00
                    {"description": "Implementacion express", "quantity": 1, "unit_price": 2500.00},  # 2500.00
                ],
            },
        )
        assert r_q1.status_code == 201, r_q1.text
        q1 = r_q1.json()
        assert q1["quote_number"] == "COT-00001"
        assert q1["status"] == "quoted"
        assert q1["contact_type"] == "lead"
        assert q1["contact_name"] == "Sofia Herrera"
        assert q1["contact_phone"] == "9841112233"
        assert q1["contact_code"] == "LD-00001"
        assert q1["total_amount"] == 7500.0
        assert q1["next_action_at"] is not None
        assert len(q1["items"]) == 2
        assert q1["items"][0]["subtotal"] == 5000.0

        # 2. Create Quote #2 for Customer with edited unit price & explicit next_action_at
        tomorrow = (datetime.now(timezone.utc) + timedelta(days=1)).replace(microsecond=0).isoformat()
        r_q2 = c_a.post(
            "/api/commerce/quotes",
            headers=h_a,
            json={
                "customer_id": commerce_env["cust_a"],
                "status": "follow_up",
                "next_action_at": tomorrow,
                "items": [
                    {"item_id": cat["id"], "quantity": 1.5, "unit_price": 2833.67},  # 4250.505 -> 4250.51
                ],
            },
        )
        assert r_q2.status_code == 201, r_q2.text
        q2 = r_q2.json()
        assert q2["quote_number"] == "COT-00002"
        assert q2["status"] == "follow_up"
        assert q2["contact_type"] == "customer"
        assert q2["contact_name"] == "Diego Salinas"
        assert q2["contact_phone"] == "9845556677"
        assert q2["contact_code"] == "CUST-00001"
        assert q2["total_amount"] == 4250.51

        # 3. Verify open_pipeline_amount = 7500.00 + 4250.51 = 11750.51 even when filtering by status
        r_list = c_a.get("/api/commerce/quotes")
        assert r_list.status_code == 200, r_list.text
        data_all = r_list.json()
        assert data_all["open_pipeline_amount"] == 11750.51
        assert data_all["open_quotes_count"] == 2
        assert data_all["counts"]["quoted"] == 1
        assert data_all["counts"]["follow_up"] == 1

        r_filt = c_a.get("/api/commerce/quotes?status=follow_up")
        assert r_filt.status_code == 200
        assert len(r_filt.json()["items"]) == 1
        assert r_filt.json()["items"][0]["quote_number"] == "COT-00002"
        assert r_filt.json()["open_pipeline_amount"] == 11750.51

        # 4. Cannot clear next_action_at on an open quote
        assert c_a.patch(
            f"/api/commerce/quotes/{q1['id']}",
            headers=h_a,
            json={"next_action_at": None},
        ).status_code == 422

        # 5. Closing q1 as closed_won removes it from open_pipeline_amount
        r_won = c_a.patch(
            f"/api/commerce/quotes/{q1['id']}",
            headers=h_a,
            json={"status": "closed_won", "next_action_at": None, "notes": "Aceptada por WhatsApp"},
        )
        assert r_won.status_code == 200, r_won.text
        assert r_won.json()["status"] == "closed_won"

        r_after_won = c_a.get("/api/commerce/quotes").json()
        assert r_after_won["open_pipeline_amount"] == 4250.51
        assert r_after_won["counts"]["closed_won"] == 1

        # 6. Closing q2 as closed_lost brings open_pipeline_amount to 0.00
        r_lost = c_a.patch(
            f"/api/commerce/quotes/{q2['id']}",
            headers=h_a,
            json={"status": "closed_lost"},
        )
        assert r_lost.status_code == 200, r_lost.text
        assert c_a.get("/api/commerce/quotes").json()["open_pipeline_amount"] == 0.0
    finally:
        c_a.close()


def test_04_strict_multitenant_isolation_and_core_only_gating(commerce_env):
    c_a, h_a = _login("owner@alpha-comm.io")
    c_b, h_b = _login("owner@beta-comm.io")
    c_c, h_c = _login("owner@core-solo.io")
    try:
        # Tenant A seeds an item and a quote
        item_a = c_a.post(
            "/api/commerce/items",
            headers=h_a,
            json={"name": "Servicio Privado Alpha", "item_type": "service", "unit_price": 1000.0},
        ).json()
        quote_a = c_a.post(
            "/api/commerce/quotes",
            headers=h_a,
            json={
                "lead_id": commerce_env["lead_a"],
                "items": [{"item_id": item_a["id"], "quantity": 3}],
            },
        ).json()
        assert quote_a["quote_number"] == "COT-00001"

        # Tenant B sees ZERO of Tenant A's catalog items or quotes
        assert c_b.get("/api/commerce/items").json()["items"] == []
        b_quotes = c_b.get("/api/commerce/quotes").json()
        assert b_quotes["items"] == []
        assert b_quotes["open_pipeline_amount"] == 0.0

        # Tenant B gets 404 trying to mutate Tenant A's item/quote or reference Tenant A's contacts/items
        assert c_b.patch(f"/api/commerce/items/{item_a['id']}", headers=h_b, json={"name": "Hack"}).status_code == 404
        assert c_b.delete(f"/api/commerce/items/{item_a['id']}", headers=h_b).status_code == 404
        assert c_b.patch(f"/api/commerce/quotes/{quote_a['id']}", headers=h_b, json={"status": "closed_lost"}).status_code == 404
        assert c_b.post(
            "/api/commerce/quotes",
            headers=h_b,
            json={"lead_id": commerce_env["lead_a"], "items": [{"description": "X", "quantity": 1, "unit_price": 100}]},
        ).status_code == 404
        assert c_b.post(
            "/api/commerce/quotes",
            headers=h_b,
            json={"customer_id": commerce_env["cust_a"], "items": [{"description": "X", "quantity": 1, "unit_price": 100}]},
        ).status_code == 404
        assert c_b.post(
            "/api/commerce/quotes",
            headers=h_b,
            json={"lead_id": commerce_env["lead_b"], "items": [{"item_id": item_a["id"], "quantity": 1}]},
        ).status_code == 404

        # Tenant B has its own independent COT-00001 sequence
        quote_b = c_b.post(
            "/api/commerce/quotes",
            headers=h_b,
            json={"lead_id": commerce_env["lead_b"], "items": [{"description": "Paquete Beta", "quantity": 1, "unit_price": 500}]},
        )
        assert quote_b.status_code == 201, quote_b.text
        assert quote_b.json()["quote_number"] == "COT-00001"

        # Tenant C (CORE-only, no COMMERCE) gets 403 on all COMMERCE endpoints
        assert c_c.get("/api/commerce/items").status_code == 403
        assert c_c.post("/api/commerce/items", headers=h_c, json={"name": "No", "item_type": "service", "unit_price": 10}).status_code == 403
        assert c_c.patch(f"/api/commerce/items/{item_a['id']}", headers=h_c, json={"name": "No"}).status_code == 403
        assert c_c.delete(f"/api/commerce/items/{item_a['id']}", headers=h_c).status_code == 403
        assert c_c.get("/api/commerce/quotes").status_code == 403
        assert c_c.post("/api/commerce/quotes", headers=h_c, json={"lead_id": 1, "items": [{"description": "No", "quantity": 1, "unit_price": 10}]}).status_code == 403
        assert c_c.patch(f"/api/commerce/quotes/{quote_a['id']}", headers=h_c, json={"status": "closed_lost"}).status_code == 403
    finally:
        c_a.close()
        c_b.close()
        c_c.close()


def test_05_commerce_summary_and_daily_queue_integration_and_core_only_isolation(commerce_env):
    c_a, h_a = _login("owner@alpha-comm.io")
    c_c, h_c = _login("owner@core-solo.io")
    SessionLocal = commerce_env["SessionLocal"]
    now_utc = datetime.now(timezone.utc)
    try:
        # 1. Seed 4 quotes in Tenant A (CORE + COMMERCE):
        #    q_due: quoted, due today (-1h) -> $6,000.00 (should appear in due_today + open_pipeline)
        #    q_cool: follow_up, next_action +5d, updated_at 90h ago -> $4,500.00 (cooling_down + open_pipeline)
        #    q_won_month: closed_won this month -> $12,300.50 (won_month_amount)
        #    q_won_old: closed_won 45 days ago -> $9,999.00 (NOT in won_month_amount)
        r_due = c_a.post(
            "/api/commerce/quotes",
            headers=h_a,
            json={
                "lead_id": commerce_env["lead_a"],
                "status": "quoted",
                "next_action_at": (now_utc - timedelta(hours=1)).isoformat(),
                "notes": "Confirmar presupuesto hoy",
                "items": [{"description": "Auditoria Comercial", "quantity": 2, "unit_price": 3000.0}],
            },
        )
        assert r_due.status_code == 201, r_due.text
        q_due = r_due.json()

        r_cool = c_a.post(
            "/api/commerce/quotes",
            headers=h_a,
            json={
                "customer_id": commerce_env["cust_a"],
                "status": "follow_up",
                "next_action_at": (now_utc + timedelta(days=5)).isoformat(),
                "notes": "Cliente revisando propuesta",
                "items": [{"description": "Paquete CRM", "quantity": 1, "unit_price": 4500.0}],
            },
        )
        assert r_cool.status_code == 201, r_cool.text
        q_cool = r_cool.json()

        r_won = c_a.post(
            "/api/commerce/quotes",
            headers=h_a,
            json={
                "customer_id": commerce_env["cust_a"],
                "status": "closed_won",
                "items": [{"description": "Implementacion Anual", "quantity": 1, "unit_price": 12300.50}],
            },
        )
        assert r_won.status_code == 201, r_won.text

        r_won_old = c_a.post(
            "/api/commerce/quotes",
            headers=h_a,
            json={
                "customer_id": commerce_env["cust_a"],
                "status": "closed_won",
                "items": [{"description": "Proyecto Mes Anterior", "quantity": 1, "unit_price": 9999.0}],
            },
        )
        assert r_won_old.status_code == 201, r_won_old.text
        q_won_old = r_won_old.json()

        # Backdate q_cool.updated_at by 90h and q_won_old.updated_at/created_at by 45 days
        db = SessionLocal()
        try:
            cool_row = db.query(CommerceQuoteModel).filter(CommerceQuoteModel.id == q_cool["id"]).one()
            cool_row.updated_at = now_utc - timedelta(hours=90)
            old_row = db.query(CommerceQuoteModel).filter(CommerceQuoteModel.id == q_won_old["id"]).one()
            old_row.created_at = now_utc - timedelta(days=45)
            old_row.updated_at = now_utc - timedelta(days=45)
            db.commit()
        finally:
            db.close()

        # 2. Verify GET /api/commerce/summary calculations
        r_sum = c_a.get("/api/commerce/summary")
        assert r_sum.status_code == 200, r_sum.text
        summary = r_sum.json()
        assert summary["open_pipeline_amount"] == 10500.0  # 6000 + 4500
        assert summary["open_quotes_count"] == 2
        assert summary["won_month_amount"] == 12300.5
        assert summary["won_month_count"] == 1
        assert len(summary["recent_quotes"]) == 4

        # CORE-only tenant blocked 403 on /api/commerce/summary
        assert c_c.get("/api/commerce/summary").status_code == 403

        # 3. Verify GET /api/daily-queue injects COMMERCE quotes into due_today & cooling_down
        r_dq = c_a.get("/api/daily-queue")
        assert r_dq.status_code == 200, r_dq.text
        dq = r_dq.json()
        due_deals = [i for i in dq["due_today"] if i["source_module"] == "COMMERCE"]
        cool_deals = [i for i in dq["cooling_down"] if i["source_module"] == "COMMERCE"]

        assert len(due_deals) == 1
        assert due_deals[0]["entity_type"] == "deal"
        assert due_deals[0]["entity_id"] == q_due["id"]
        assert due_deals[0]["reference_code"] == q_due["quote_number"]
        assert due_deals[0]["client_name"] == "Sofia Herrera"
        assert due_deals[0]["phone"] == "9841112233"
        assert due_deals[0]["amount"] == 6000.0
        assert due_deals[0]["contact_type"] == "lead"

        assert len(cool_deals) == 1
        assert cool_deals[0]["entity_type"] == "deal"
        assert cool_deals[0]["entity_id"] == q_cool["id"]
        assert cool_deals[0]["reference_code"] == q_cool["quote_number"]
        assert cool_deals[0]["client_name"] == "Diego Salinas"
        assert cool_deals[0]["amount"] == 4500.0
        assert cool_deals[0]["contact_type"] == "customer"
        assert "+90h" in cool_deals[0]["urgency_label"]

        # 4. CORE-only tenant receives 200 on /api/daily-queue with ZERO COMMERCE items and 403 on deal actions
        r_dq_core = c_c.get("/api/daily-queue")
        assert r_dq_core.status_code == 200, r_dq_core.text
        dq_core = r_dq_core.json()
        assert all(i["source_module"] != "COMMERCE" for i in dq_core["due_today"])
        assert all(i["source_module"] != "COMMERCE" for i in dq_core["cooling_down"])
        assert c_c.post(f"/api/daily-queue/deal/{q_due['id']}/nudge", headers=h_c).status_code == 403
        assert c_c.post(
            f"/api/daily-queue/deal/{q_due['id']}/result",
            headers=h_c,
            json={"note": "No permitido", "channel": "note", "stage": "closed_lost"},
        ).status_code == 403

        # 5. WhatsApp nudge on COMMERCE deal generates wa.me URL & logs into follow_up_logs
        r_nudge = c_a.post(f"/api/daily-queue/deal/{q_due['id']}/nudge", headers=h_a)
        assert r_nudge.status_code == 200, r_nudge.text
        nudge = r_nudge.json()
        assert nudge["entity_type"] == "deal"
        assert nudge["whatsapp_url"].startswith("https://wa.me/529841112233?text=")
        assert q_due["quote_number"] in nudge["message"]
        assert "$6,000.00 MXN" in nudge["message"]

        # 6. Record result changing q_due to closed_won -> leaves due_today & increments won_month_amount
        r_res = c_a.post(
            f"/api/daily-queue/deal/{q_due['id']}/result",
            headers=h_a,
            json={
                "note": "Cliente confirmo compra y deposito anticipo",
                "channel": "whatsapp",
                "stage": "closed_won",
            },
        )
        assert r_res.status_code == 200, r_res.text
        assert r_res.json()["stage"] == "closed_won"

        dq_after = c_a.get("/api/daily-queue").json()
        assert [i for i in dq_after["due_today"] if i["entity_type"] == "deal" and i["entity_id"] == q_due["id"]] == []

        sum_after = c_a.get("/api/commerce/summary").json()
        assert sum_after["open_pipeline_amount"] == 4500.0
        assert sum_after["open_quotes_count"] == 1
        assert sum_after["won_month_amount"] == 18300.5  # 12300.50 + 6000.00
        assert sum_after["won_month_count"] == 2

        # Verify follow_up_logs persisted both nudge and result under entity_type='deal'
        db = SessionLocal()
        try:
            logs = (
                db.query(FollowUpLogModel)
                .filter(
                    FollowUpLogModel.tenant_id == commerce_env["t_a"],
                    FollowUpLogModel.entity_type == "deal",
                    FollowUpLogModel.entity_id == q_due["id"],
                )
                .all()
            )
            assert len(logs) == 2
        finally:
            db.close()
    finally:
        c_a.close()
        c_c.close()

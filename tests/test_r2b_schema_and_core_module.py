"""R2B Tests: Migration 016, ORM-vs-Alembic Parity, Read-Only schema_guard, and require_module("CORE").

100% isolated on ephemeral SQLite databases in tmp_path.
Covers:
1. Migration 016: alembic upgrade head -> 016, downgrade 015 -> re-upgrade 016 on SQLite,
   plus offline PostgreSQL SQL verification (`alembic upgrade 015:016 --sql`) containing
   idempotent `DROP CONSTRAINT IF EXISTS` and `CREATE OR REPLACE FUNCTION assert_loan_ledger_integrity`.
2. Zero-drift parity between `models.Base.metadata` and `alembic upgrade head` across
   tables, columns, nullability, foreign keys, AND indexes.
3. Static AST / source verification that `core/schema_guard.py` contains ZERO DDL statements
   and uses `.connect()` (read-only) rather than `.begin()`.
4. Live enforcement of `require_module("CORE")`: disabling `CORE` in `tenant_modules` blocks
   customers, leads, leads/calendar, dashboard, and assistant with 403 (`MODULE_ACCESS_DENIED`),
   while preserving `/api/auth/me` and `/api/admin/users`.
"""
import ast
import os
from pathlib import Path
import subprocess
import sys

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
from models import AuditLogModel, Base, TenantModel, TenantModuleModel, UserModel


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


def test_01_migration_016_upgrade_downgrade_and_pg_offline_sql(tmp_path):
    db_file = tmp_path / "mig016.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    # 1. Clean upgrade to head -> 016
    r_up = _run_alembic(["upgrade", "head"], db_url)
    assert r_up.returncode == 0, f"alembic upgrade head failed:\n{r_up.stdout}\n{r_up.stderr}"

    eng = _make_sqlite_engine(db_file)
    try:
        with eng.connect() as conn:
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() == "016"
    finally:
        eng.dispose()
    assert main.EXPECTED_ALEMBIC_REVISION == "016"

    # 2. Downgrade 016 -> 015
    r_down = _run_alembic(["downgrade", "015"], db_url)
    assert r_down.returncode == 0, f"alembic downgrade 015 failed:\n{r_down.stdout}\n{r_down.stderr}"
    eng = _make_sqlite_engine(db_file)
    try:
        with eng.connect() as conn:
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() == "015"
    finally:
        eng.dispose()

    # 3. Re-upgrade 015 -> 016
    r_reup = _run_alembic(["upgrade", "016"], db_url)
    assert r_reup.returncode == 0, f"alembic upgrade 016 failed:\n{r_reup.stdout}\n{r_reup.stderr}"
    eng = _make_sqlite_engine(db_file)
    try:
        with eng.connect() as conn:
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() == "016"
    finally:
        eng.dispose()

    # 4. Offline PostgreSQL SQL verification (upgrade 015:016 --sql and downgrade 016:015 --sql)
    pg_url = "postgresql://user:pass@localhost:5432/nura_test"
    r_pg_up = _run_alembic(["upgrade", "015:016", "--sql"], pg_url)
    assert r_pg_up.returncode == 0, f"PG offline upgrade SQL failed:\n{r_pg_up.stderr}"
    sql_up = r_pg_up.stdout
    assert "ALTER TABLE loans DROP CONSTRAINT IF EXISTS" in sql_up
    assert "FLAT_ORIGINAL_PRINCIPAL" in sql_up
    assert "CREATE OR REPLACE FUNCTION assert_loan_ledger_integrity(p_loan_id INTEGER)" in sql_up
    assert "unpaid principal + remaining interest != remaining total" in sql_up

    r_pg_down = _run_alembic(["downgrade", "016:015", "--sql"], pg_url)
    assert r_pg_down.returncode == 0, f"PG offline downgrade SQL failed:\n{r_pg_down.stderr}"
    assert "CREATE OR REPLACE FUNCTION assert_loan_ledger_integrity(p_loan_id INTEGER)" in r_pg_down.stdout


def test_02_zero_schema_drift_between_models_and_alembic_head(tmp_path):
    db_file = tmp_path / "parity016.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    r_up = _run_alembic(["upgrade", "head"], db_url)
    assert r_up.returncode == 0, f"alembic upgrade head failed:\n{r_up.stdout}\n{r_up.stderr}"

    eng = _make_sqlite_engine(db_file)
    try:
        insp = inspect(eng)
        db_tables = set(insp.get_table_names()) - {"alembic_version"}
        orm_tables = set(Base.metadata.tables.keys())

        assert orm_tables == db_tables, (
            f"ORM-only tables: {sorted(orm_tables - db_tables)}; "
            f"DB-only tables: {sorted(db_tables - orm_tables)}"
        )

        for tname in sorted(orm_tables):
            orm_t = Base.metadata.tables[tname]
            orm_cols = {c.name: c for c in orm_t.columns}
            db_cols = {c["name"]: c for c in insp.get_columns(tname)}
            assert set(orm_cols) == set(db_cols), f"Column diff in {tname}"

            for cn in sorted(orm_cols):
                assert bool(orm_cols[cn].nullable) == bool(db_cols[cn]["nullable"]), (
                    f"Nullability diff on {tname}.{cn}"
                )

            assert len(orm_t.foreign_key_constraints) == len(insp.get_foreign_keys(tname)), (
                f"FK count diff in {tname}"
            )

            orm_idx = {ix.name for ix in orm_t.indexes} | {
                f"ix_{tname}_{c.name}" for c in orm_t.columns if c.index
            }
            db_idx = {ix["name"] for ix in insp.get_indexes(tname)}
            assert orm_idx == db_idx, (
                f"Index diff in {tname}: orm_only={sorted(orm_idx - db_idx)} "
                f"db_only={sorted(db_idx - orm_idx)}"
            )
    finally:
        eng.dispose()


def test_03_schema_guard_is_strictly_read_only_and_contains_zero_ddl():
    guard_path = REPO_ROOT / "core" / "schema_guard.py"
    src = guard_path.read_text(encoding="utf-8")
    upper_src = src.upper()

    for forbidden in ("ALTER TABLE", "CREATE OR REPLACE", "DROP CONSTRAINT", "CREATE TABLE", "DROP TABLE"):
        assert forbidden not in upper_src, f"Forbidden DDL '{forbidden}' found in core/schema_guard.py"

    # AST verification: uses .connect(), never .begin()
    tree = ast.parse(src, filename=str(guard_path))
    called_attrs = {
        node.func.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    }
    assert "connect" in called_attrs, "core/schema_guard.py should use db_engine.connect()"
    assert "begin" not in called_attrs, "core/schema_guard.py must not open a write transaction with .begin()"


def test_04_require_module_core_enforced_live_while_auth_and_admin_remain_accessible(tmp_path):
    db_file = tmp_path / "core_mod.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    r_up = _run_alembic(["upgrade", "head"], db_url)
    assert r_up.returncode == 0, f"alembic upgrade head failed:\n{r_up.stdout}\n{r_up.stderr}"

    eng = _make_sqlite_engine(db_file)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=eng)

    db = SessionLocal()
    try:
        t_a = db.query(TenantModel).filter(TenantModel.slug == "default-org").one()
        u_owner = UserModel(
            tenant_id=t_a.id,
            email="corecheck@r2b.nura.io",
            full_name="Core Check Owner",
            password_hash=main.pwd_context.hash("StrongPass123!"),
            role="OWNER_ADMIN",
            is_superadmin=False,
            is_active=True,
        )
        db.add(u_owner)
        db.commit()
        tenant_id = t_a.id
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
        client = TestClient(main.app, base_url="http://localhost:8000")
        r_login = client.post(
            "/api/auth/login",
            json={"email": "corecheck@r2b.nura.io", "password": "StrongPass123!"},
            headers={"Origin": "http://localhost:8000"},
        )
        assert r_login.status_code == 200, r_login.text
        hdr = {"X-CSRF-Token": client.cookies.get("csrf_token", ""), "Origin": "http://localhost:8000"}

        # With CORE enabled, all CORE routes respond 200
        assert client.get("/api/customers").status_code == 200
        assert client.get("/api/leads").status_code == 200
        assert client.get("/api/leads/calendar?year=2026&month=11").status_code == 200
        assert client.get("/api/dashboard/summary").status_code == 200
        assert client.get("/api/conversations").status_code == 200

        # Disable CORE directly in tenant_modules (simulating missing/revoked CORE entitlement)
        db = SessionLocal()
        try:
            tm = (
                db.query(TenantModuleModel)
                .filter(TenantModuleModel.tenant_id == tenant_id, TenantModuleModel.module_code == "CORE")
                .one()
            )
            tm.is_enabled = False
            db.commit()
        finally:
            db.close()

        # All CORE-protected routes must fail-closed with 403 MODULE_ACCESS_DENIED (same active session)
        core_probes = [
            ("GET", "/api/customers", None),
            ("POST", "/api/customers", {"entity_type": "INDIVIDUAL", "first_name": "X", "last_name": "Y", "phone_primary": "5511009988"}),
            ("GET", "/api/leads", None),
            ("GET", "/api/leads/calendar?year=2026&month=11", None),
            ("POST", "/api/leads", {"entity_type": "INDIVIDUAL", "first_name": "X", "last_name": "Y", "phone_primary": "5511009988", "source": "OTHER", "product_interest": "Personal Loan"}),
            ("GET", "/api/dashboard/summary", None),
            ("GET", "/api/conversations", None),
            ("POST", "/api/conversations", {"title": "Blocked"}),
            ("POST", "/chat-ejecutivo", {"mensaje": "Hola"}),
        ]
        for method, path, body in core_probes:
            if method == "GET":
                resp = client.get(path)
            else:
                resp = client.post(path, json=body, headers=hdr)
            assert resp.status_code == 403, f"Expected 403 on {method} {path}, got {resp.status_code}: {resp.text}"
            assert "CORE" in resp.text

        # Auth (/api/auth/me) and Admin (/api/admin/users) MUST remain accessible (not gated by require_module("CORE"))
        r_me = client.get("/api/auth/me")
        assert r_me.status_code == 200, r_me.text
        assert "CORE" not in r_me.json()["enabled_modules"]

        r_admin = client.get("/api/admin/users")
        assert r_admin.status_code == 200, r_admin.text

        # Confirm MODULE_ACCESS_DENIED events were audited for CORE
        db = SessionLocal()
        try:
            denied_count = (
                db.query(AuditLogModel)
                .filter(
                    AuditLogModel.tenant_id == tenant_id,
                    AuditLogModel.event_type == "MODULE_ACCESS_DENIED",
                    AuditLogModel.resource_id == "CORE",
                )
                .count()
            )
            assert denied_count == len(core_probes)
        finally:
            db.close()
    finally:
        if prev_override is None:
            main.app.dependency_overrides.pop(main.get_db, None)
        else:
            main.app.dependency_overrides[main.get_db] = prev_override
        eng.dispose()

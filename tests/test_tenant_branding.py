"""Tests for Tenant White-Label Branding (Migration 019 + /api/auth/me + PATCH /api/tenant/branding)."""
import base64
import os
from pathlib import Path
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
os.environ["RATE_LIMIT_HMAC_SECRET"] = "test-secret-key-at-least-32-chars-long-abc123"

import main
from models import TenantModel, TenantModuleModel, UserModel

# Minimal valid 1x1 transparent PNG
SAMPLE_PNG_B64 = (
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII="
)
SAMPLE_PNG_DATA_URL = f"data:image/png;base64,{SAMPLE_PNG_B64}"
SAMPLE_SVG_DATA_URL = (
    "data:image/svg+xml;base64,"
    + base64.b64encode(
        b'<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64"><rect width="64" height="64" fill="#0066CC"/></svg>'
    ).decode("ascii")
)
UNSAFE_SVG_DATA_URL = (
    "data:image/svg+xml;base64,"
    + base64.b64encode(
        b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    ).decode("ascii")
)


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
    alembic_exe = Path(sys.executable).parent / ("alembic.exe" if os.name == "nt" else "alembic")
    cmd = [str(alembic_exe), *args] if alembic_exe.exists() else [sys.executable, "-m", "alembic", *args]
    return subprocess.run(
        cmd,
        cwd=str(REPO_ROOT),
        env=_clean_env({"DATABASE_URL": db_url}),
        capture_output=True,
        text=True,
        timeout=60,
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


def test_01_migration_019_upgrade_downgrade_and_pg_sql(tmp_path):
    db_file = tmp_path / "mig019.db"
    db_url = f"sqlite:///{db_file.as_posix()}"

    r_up = _run_alembic(["upgrade", "head"], db_url)
    assert r_up.returncode == 0, f"alembic upgrade head failed:\n{r_up.stdout}\n{r_up.stderr}"

    eng = _make_sqlite_engine(db_file)
    try:
        cols = {c["name"] for c in inspect(eng).get_columns("tenants")}
        assert {"logo_data_url", "business_phone", "business_address"}.issubset(cols)
        with eng.connect() as conn:
            assert conn.execute(text("SELECT version_num FROM alembic_version")).scalar() == "019"
    finally:
        eng.dispose()

    assert main.EXPECTED_ALEMBIC_REVISION == "019"

    # Downgrade 019 -> 018 removes branding columns cleanly
    r_down = _run_alembic(["downgrade", "018"], db_url)
    assert r_down.returncode == 0, f"downgrade 018 failed:\n{r_down.stdout}\n{r_down.stderr}"
    eng = _make_sqlite_engine(db_file)
    try:
        cols_after = {c["name"] for c in inspect(eng).get_columns("tenants")}
        assert "logo_data_url" not in cols_after
        assert "business_phone" not in cols_after
        assert "business_address" not in cols_after
    finally:
        eng.dispose()

    # Re-upgrade 018 -> 019
    r_reup = _run_alembic(["upgrade", "019"], db_url)
    assert r_reup.returncode == 0, f"re-upgrade 019 failed:\n{r_reup.stdout}\n{r_reup.stderr}"

    # PostgreSQL offline SQL verification
    pg_url = "postgresql://user:pass@localhost:5432/nura_test"
    r_pg = _run_alembic(["upgrade", "018:019", "--sql"], pg_url)
    assert r_pg.returncode == 0, r_pg.stderr
    assert "logo_data_url" in r_pg.stdout
    assert "business_phone" in r_pg.stdout
    assert "business_address" in r_pg.stdout


@pytest.fixture()
def branding_env(tmp_path):
    db_file = tmp_path / "branding.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    r_up = _run_alembic(["upgrade", "head"], db_url)
    assert r_up.returncode == 0, r_up.stderr

    eng = _make_sqlite_engine(db_file)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=eng)

    def _override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    main.app.dependency_overrides[main.get_db] = _override_get_db

    db = SessionLocal()
    try:
        pw_hash = main.pwd_context.hash("StrongPass123!")

        # Tenant A: CORE-only (proves CORE compatibility)
        t_a = TenantModel(name="Dental Ángeles", slug="dental-angeles", is_active=True)
        # Tenant B: CORE + COMMERCE + LENDING (hybrid)
        t_b = TenantModel(name="Clínica Norte", slug="clinica-norte", is_active=True)
        db.add_all([t_a, t_b])
        db.flush()

        db.add(TenantModuleModel(tenant_id=t_a.id, module_code="CORE", is_enabled=True))
        for m in ("CORE", "COMMERCE", "LENDING"):
            db.add(TenantModuleModel(tenant_id=t_b.id, module_code=m, is_enabled=True))

        users = [
            UserModel(
                tenant_id=t_a.id, email="owner.a@brand.io", full_name="Owner A",
                password_hash=pw_hash, role="OWNER_ADMIN", is_active=True, preferred_language="es",
            ),
            UserModel(
                tenant_id=t_a.id, email="sales.a@brand.io", full_name="Sales A",
                password_hash=pw_hash, role="SALES_AGENT", is_active=True, preferred_language="es",
            ),
            UserModel(
                tenant_id=t_a.id, email="readonly.a@brand.io", full_name="ReadOnly A",
                password_hash=pw_hash, role="READ_ONLY", is_active=True, preferred_language="es",
            ),
            UserModel(
                tenant_id=t_b.id, email="owner.b@brand.io", full_name="Owner B",
                password_hash=pw_hash, role="OWNER_ADMIN", is_active=True, preferred_language="es",
            ),
        ]
        db.add_all(users)
        db.commit()
    finally:
        db.close()

    yield {"SessionLocal": SessionLocal}

    main.app.dependency_overrides.clear()
    eng.dispose()


def _login(email: str) -> tuple[TestClient, dict, dict]:
    client = TestClient(main.app)
    r = client.post(
        "/api/auth/login",
        json={"email": email, "password": "StrongPass123!"},
        headers={"Origin": "http://localhost:8000"},
    )
    assert r.status_code == 200, r.text
    csrf = client.cookies.get("csrf_token", "")
    headers = {"X-CSRF-Token": csrf, "Origin": "http://localhost:8000"}
    return client, headers, r.json()


def test_02_tenant_branding_rbac_validation_size_limit_and_isolation(branding_env):
    c_owner_a, h_owner_a, login_a = _login("owner.a@brand.io")
    c_sales_a, h_sales_a, _ = _login("sales.a@brand.io")
    c_ro_a, h_ro_a, _ = _login("readonly.a@brand.io")
    c_owner_b, h_owner_b, _ = _login("owner.b@brand.io")

    try:
        # Initial state: branding fields exposed as None
        assert login_a["logo_data_url"] is None
        assert login_a["business_phone"] is None
        assert login_a["business_address"] is None
        me_a0 = c_owner_a.get("/api/auth/me").json()
        assert me_a0["logo_data_url"] is None
        assert me_a0["business_phone"] is None
        assert me_a0["business_address"] is None

        # 1. Non-OWNER_ADMIN roles are strictly rejected with 403
        for client_non_owner, hdr in ((c_sales_a, h_sales_a), (c_ro_a, h_ro_a)):
            r_deny = client_non_owner.patch(
                "/api/tenant/branding",
                json={"business_phone": "9840001111"},
                headers=hdr,
            )
            assert r_deny.status_code == 403, r_deny.text

        # 2. Format & size validations (422)
        bad_logos = [
            "https://example.com/logo.png",
            "data:text/html;base64,PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg==",
            "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7",
            "data:image/png;base64,!!!not-valid-base64!!!",
            UNSAFE_SVG_DATA_URL,
            "data:image/png;base64," + base64.b64encode(b"\x89PNG" + (b"A" * (310 * 1024))).decode("ascii"),
        ]
        for bad in bad_logos:
            r_bad = c_owner_a.patch(
                "/api/tenant/branding",
                json={"logo_data_url": bad},
                headers=h_owner_a,
            )
            assert r_bad.status_code == 422, f"Expected 422 for bad logo prefix={bad[:40]}: {r_bad.text}"

        # 3. OWNER_ADMIN saves PNG logo + phone + address -> persisted & reflected in /api/auth/me
        r_ok = c_owner_a.patch(
            "/api/tenant/branding",
            json={
                "logo_data_url": SAMPLE_PNG_DATA_URL,
                "business_phone": "984 123 4567",
                "business_address": "Av. Constituyentes 120, Centro",
            },
            headers=h_owner_a,
        )
        assert r_ok.status_code == 200, r_ok.text
        d_ok = r_ok.json()
        assert d_ok["logo_data_url"] == SAMPLE_PNG_DATA_URL
        assert d_ok["business_phone"] == "984 123 4567"
        assert d_ok["business_address"] == "Av. Constituyentes 120, Centro"

        # Reflected in /api/auth/me for BOTH OWNER_ADMIN and SALES_AGENT of Tenant A
        me_owner_a = c_owner_a.get("/api/auth/me").json()
        me_sales_a = c_sales_a.get("/api/auth/me").json()
        assert me_owner_a["logo_data_url"] == SAMPLE_PNG_DATA_URL
        assert me_owner_a["business_phone"] == "984 123 4567"
        assert me_owner_a["business_address"] == "Av. Constituyentes 120, Centro"
        assert me_sales_a["logo_data_url"] == SAMPLE_PNG_DATA_URL
        assert me_sales_a["business_phone"] == "984 123 4567"

        # 4. Strict multi-tenant isolation: Tenant B sees zero leakage from Tenant A
        me_owner_b = c_owner_b.get("/api/auth/me").json()
        assert me_owner_b["logo_data_url"] is None
        assert me_owner_b["business_phone"] is None
        assert me_owner_b["business_address"] is None

        # Tenant B sets its own clean SVG logo independently
        r_b = c_owner_b.patch(
            "/api/tenant/branding",
            json={"logo_data_url": SAMPLE_SVG_DATA_URL, "business_phone": "555 999 0000"},
            headers=h_owner_b,
        )
        assert r_b.status_code == 200, r_b.text
        assert c_owner_b.get("/api/auth/me").json()["logo_data_url"] == SAMPLE_SVG_DATA_URL
        assert c_owner_a.get("/api/auth/me").json()["logo_data_url"] == SAMPLE_PNG_DATA_URL

        # 5. Removing logo with logo_data_url: null keeps phone/address intact
        r_clear = c_owner_a.patch(
            "/api/tenant/branding",
            json={"logo_data_url": None},
            headers=h_owner_a,
        )
        assert r_clear.status_code == 200, r_clear.text
        d_clr = r_clear.json()
        assert d_clr["logo_data_url"] is None
        assert d_clr["business_phone"] == "984 123 4567"
        assert d_clr["business_address"] == "Av. Constituyentes 120, Centro"
    finally:
        c_owner_a.close()
        c_sales_a.close()
        c_ro_a.close()
        c_owner_b.close()

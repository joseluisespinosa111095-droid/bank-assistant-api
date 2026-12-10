"""R2A Safety Net Tests: Team Administration & RBAC (`routers/admin.py`).

100% isolated on ephemeral SQLite databases in tmp_path / tmp_path_factory.
Covers:
- RBAC matrix: SALES_AGENT, CREDIT_ADVISOR, OPERATIONS_OFFICER blocked 403 on all 4 admin endpoints.
- POST /api/auth/register: OWNER_ADMIN creates user + USER_CREATED audit; 400 invalid role; 400 duplicate email.
- PATCH /api/admin/users/{id}: blocks self-demotion/deactivation (400); protects last active OWNER_ADMIN (400);
  allows demoting/deactivating a second OWNER_ADMIN when >=2 active exist, revoking their session immediately
  and auditing USER_UPDATED; 404 for users of another tenant.
- GET /api/admin/audit-logs: returns only tenant-scoped events (`scope == "TENANT"`).
"""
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
from models import AuditLogModel, TenantModel, TenantModuleModel, UserModel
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
def admin_template_db(tmp_path_factory) -> Path:
    tmpl_dir = tmp_path_factory.mktemp("r2a_admin_template")
    tmpl_db = tmpl_dir / "template.db"
    env = _clean_env(
        {
            "MIGRATION_DATABASE_URL": f"sqlite:///{tmpl_db.as_posix()}",
            "DATABASE_URL": f"sqlite:///{tmpl_db.as_posix()}",
        }
    )
    res = subprocess.run(
        [sys.executable, "-B", "-m", "alembic", "upgrade", "head"],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"Alembic upgrade failed:\n{res.stdout}\n{res.stderr}"
    return tmpl_db


@pytest.fixture()
def admin_env(admin_template_db: Path, tmp_path: Path):
    db_file = tmp_path / "admin_case.db"
    shutil.copy2(admin_template_db, db_file)

    eng = _make_sqlite_engine(db_file)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=eng)

    db = SessionLocal()
    try:
        pw_hash = main.pwd_context.hash("StrongPass123!")
        t_a = db.query(TenantModel).filter(TenantModel.slug == "default-org").one()
        t_b = TenantModel(name="Tenant B Admin", slug="tenant-b-admin", is_active=True)
        db.add(t_b)
        db.flush()
        db.add(TenantModuleModel(tenant_id=t_b.id, module_code="CORE", is_enabled=True))
        ensure_tenant_sequences_for_modules(db, t_b.id, ["CORE"])

        u_owner = UserModel(tenant_id=t_a.id, email="owner1@team.nura.io", full_name="Owner One", password_hash=pw_hash, role="OWNER_ADMIN", is_superadmin=False, is_active=True)
        u_sales = UserModel(tenant_id=t_a.id, email="sales@team.nura.io", full_name="Sales One", password_hash=pw_hash, role="SALES_AGENT", is_superadmin=False, is_active=True)
        u_adv = UserModel(tenant_id=t_a.id, email="advisor@team.nura.io", full_name="Advisor One", password_hash=pw_hash, role="CREDIT_ADVISOR", is_superadmin=False, is_active=True)
        u_ops = UserModel(tenant_id=t_a.id, email="ops@team.nura.io", full_name="Ops One", password_hash=pw_hash, role="OPERATIONS_OFFICER", is_superadmin=False, is_active=True)
        u_b_owner = UserModel(tenant_id=t_b.id, email="owner@tenantb.nura.io", full_name="Owner B", password_hash=pw_hash, role="OWNER_ADMIN", is_superadmin=False, is_active=True)
        db.add_all([u_owner, u_sales, u_adv, u_ops, u_b_owner])
        db.flush()

        # Seed a PLATFORM audit event and a Tenant B audit event to confirm GET /api/admin/audit-logs isolation
        db.add_all([
            AuditLogModel(tenant_id=None, scope="PLATFORM", event_type="PLATFORM_SECRET_EVT", resource_type="platform", outcome="SUCCESS"),
            AuditLogModel(tenant_id=t_b.id, scope="TENANT", event_type="TENANT_B_SECRET_EVT", resource_type="user", outcome="SUCCESS"),
        ])
        db.commit()
        ids = {
            "tenant_a": t_a.id,
            "tenant_b": t_b.id,
            "owner1_id": u_owner.id,
            "sales_id": u_sales.id,
            "b_owner_id": u_b_owner.id,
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


def _login(email: str, password: str = "StrongPass123!") -> tuple[TestClient, dict]:
    client = TestClient(main.app, base_url="http://localhost:8000")
    resp = client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
        headers={"Origin": "http://localhost:8000"},
    )
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": client.cookies.get("csrf_token", ""), "Origin": "http://localhost:8000"}


def test_01_admin_rbac_blocks_non_owner_roles_on_all_4_endpoints(admin_env):
    for email in ("sales@team.nura.io", "advisor@team.nura.io", "ops@team.nura.io"):
        client, hdr = _login(email)
        assert client.post(
            "/api/auth/register",
            json={"email": f"new_{email}", "password": "StrongPass123!", "full_name": "Blocked", "role": "SALES_AGENT"},
            headers=hdr,
        ).status_code == 403
        assert client.get("/api/admin/users").status_code == 403
        assert client.patch(
            f"/api/admin/users/{admin_env['sales_id']}",
            json={"role": "CREDIT_ADVISOR"},
            headers=hdr,
        ).status_code == 403
        assert client.get("/api/admin/audit-logs").status_code == 403


def test_02_admin_register_users_and_validation_rules(admin_env):
    c_owner, h_owner = _login("owner1@team.nura.io")

    # 1. Valid creation by OWNER_ADMIN
    r_ok = c_owner.post(
        "/api/auth/register",
        json={"email": "newagent@team.nura.io", "password": "StrongPass123!", "full_name": "New Agent", "role": "CREDIT_ADVISOR"},
        headers=h_owner,
    )
    assert r_ok.status_code == 200, r_ok.text
    created = r_ok.json()
    assert created["email"] == "newagent@team.nura.io"
    assert created["role"] == "CREDIT_ADVISOR"

    # 2. Invalid role -> 400
    r_bad_role = c_owner.post(
        "/api/auth/register",
        json={"email": "badrole@team.nura.io", "password": "StrongPass123!", "full_name": "Bad Role", "role": "SUPERADMIN"},
        headers=h_owner,
    )
    assert r_bad_role.status_code == 400

    # 3. Duplicate email -> 400
    r_dup = c_owner.post(
        "/api/auth/register",
        json={"email": "newagent@team.nura.io", "password": "StrongPass123!", "full_name": "Dup", "role": "SALES_AGENT"},
        headers=h_owner,
    )
    assert r_dup.status_code == 400

    # 4. Verify USER_CREATED and USER_CREATE_DUPLICATE audit events
    db = admin_env["SessionLocal"]()
    try:
        ev_types = [
            e.event_type
            for e in db.query(AuditLogModel)
            .filter(AuditLogModel.tenant_id == admin_env["tenant_a"])
            .all()
        ]
        assert "USER_CREATED" in ev_types
        assert "USER_CREATE_DUPLICATE" in ev_types
    finally:
        db.close()


def test_03_admin_owner_protection_session_revocation_and_cross_tenant_audit(admin_env):
    c_owner1, h_owner1 = _login("owner1@team.nura.io")
    owner1_id = admin_env["owner1_id"]

    # 1. Self-demotion & self-deactivation blocked with 400
    assert c_owner1.patch(f"/api/admin/users/{owner1_id}", json={"role": "SALES_AGENT"}, headers=h_owner1).status_code == 400
    assert c_owner1.patch(f"/api/admin/users/{owner1_id}", json={"is_active": False}, headers=h_owner1).status_code == 400

    # 2. Cross-tenant user update returns 404
    assert c_owner1.patch(f"/api/admin/users/{admin_env['b_owner_id']}", json={"is_active": False}, headers=h_owner1).status_code == 404

    # 3. Register a second active OWNER_ADMIN (owner2) and log them in
    r_o2 = c_owner1.post(
        "/api/auth/register",
        json={"email": "owner2@team.nura.io", "password": "StrongPass123!", "full_name": "Owner Two", "role": "OWNER_ADMIN"},
        headers=h_owner1,
    )
    assert r_o2.status_code == 200, r_o2.text
    owner2_id = r_o2.json()["id"]
    c_owner2, h_owner2 = _login("owner2@team.nura.io")
    assert c_owner2.get("/api/auth/me").status_code == 200

    # 4. With 2 active OWNER_ADMINs, owner1 CAN deactivate owner2 -> 200 & owner2's session revoked immediately
    r_deact = c_owner1.patch(
        f"/api/admin/users/{owner2_id}",
        json={"is_active": False},
        headers=h_owner1,
    )
    assert r_deact.status_code == 200, r_deact.text
    assert r_deact.json()["is_active"] is False
    assert c_owner2.get("/api/auth/me").status_code == 401

    # 5. Reactivate owner2, then demote owner2 to SALES_AGENT (allowed while owner1 is active)
    assert c_owner1.patch(f"/api/admin/users/{owner2_id}", json={"is_active": True}, headers=h_owner1).status_code == 200
    r_demote = c_owner1.patch(f"/api/admin/users/{owner2_id}", json={"role": "SALES_AGENT"}, headers=h_owner1)
    assert r_demote.status_code == 200 and r_demote.json()["role"] == "SALES_AGENT"

    # 6. Now owner1 is again the sole active OWNER_ADMIN: self-demote & last-owner check both reject 400
    # Also simulate an edge case where an active owner tries to demote the sole active owner:
    assert c_owner1.patch(f"/api/admin/users/{owner1_id}", json={"role": "CREDIT_ADVISOR"}, headers=h_owner1).status_code == 400

    # 7. GET /api/admin/users lists only Tenant A users
    users_list = c_owner1.get("/api/admin/users").json()
    emails = {u["email"] for u in users_list}
    assert "owner1@team.nura.io" in emails and "owner2@team.nura.io" in emails
    assert "owner@tenantb.nura.io" not in emails

    # 8. GET /api/admin/audit-logs returns ONLY Tenant A TENANT-scoped events (no PLATFORM, no Tenant B)
    r_logs = c_owner1.get("/api/admin/audit-logs?limit=50")
    assert r_logs.status_code == 200
    log_types = {l["event_type"] for l in r_logs.json()}
    assert "USER_UPDATED" in log_types
    assert "PLATFORM_SECRET_EVT" not in log_types
    assert "TENANT_B_SECRET_EVT" not in log_types


def test_04_a2_admin_assisted_password_reset_rbac_isolation_token_lifecycle(admin_env):
    """A2: OWNER_ADMIN assisted reset link (RBAC, multi-tenant isolation, single-use token, session revocation)."""
    from urllib.parse import parse_qs, urlparse
    from models import PasswordResetTokenModel

    # 1. Public recovery mode hint endpoint responds cleanly without exposing secrets
    anon = TestClient(main.app, base_url="http://localhost:8000")
    r_mode = anon.get("/api/auth/recovery-mode")
    assert r_mode.status_code == 200
    assert r_mode.json()["admin_assisted_reset"] is True
    assert r_mode.json()["email_delivery_enabled"] is False

    # 2. Non-owner roles receive 403 on admin password reset endpoint
    for email in ("sales@team.nura.io", "advisor@team.nura.io", "ops@team.nura.io"):
        client, hdr = _login(email)
        assert client.post(
            f"/api/admin/users/{admin_env['sales_id']}/reset-password",
            headers=hdr,
        ).status_code == 403

    c_owner, h_owner = _login("owner1@team.nura.io")

    # 3. Cross-tenant isolation: cannot reset a user from Tenant B -> 404
    r_cross = c_owner.post(
        f"/api/admin/users/{admin_env['b_owner_id']}/reset-password",
        headers=h_owner,
    )
    assert r_cross.status_code == 404

    # 4. Target sales user logs in (active session to verify immediate revocation)
    c_sales, _ = _login("sales@team.nura.io")
    assert c_sales.get("/api/auth/me").status_code == 200

    # 5. OWNER_ADMIN issues reset link #1 -> revokes sales session & returns single-use link
    r_reset1 = c_owner.post(
        f"/api/admin/users/{admin_env['sales_id']}/reset-password",
        headers=h_owner,
    )
    assert r_reset1.status_code == 200, r_reset1.text
    p1 = r_reset1.json()
    assert p1["expires_in_minutes"] == 30
    assert "/?reset_token=" in p1["reset_url"]
    assert p1["sessions_revoked"] >= 1
    token1 = parse_qs(urlparse(p1["reset_url"]).query)["reset_token"][0]
    assert len(token1) > 20

    # Target user's prior session was revoked immediately
    assert c_sales.get("/api/auth/me").status_code == 401

    # 6. Issuing reset link #2 invalidates token #1
    r_reset2 = c_owner.post(
        f"/api/admin/users/{admin_env['sales_id']}/reset-password",
        headers=h_owner,
    )
    assert r_reset2.status_code == 200, r_reset2.text
    token2 = parse_qs(urlparse(r_reset2.json()["reset_url"]).query)["reset_token"][0]
    assert token2 != token1

    # Token #1 is rejected (400), token #2 succeeds (200), replay of token #2 is rejected (400)
    assert anon.post(
        "/api/auth/password-reset/confirm",
        json={"token": token1, "new_password": "NewPilotPass2026!"},
    ).status_code == 400

    r_confirm = anon.post(
        "/api/auth/password-reset/confirm",
        json={"token": token2, "new_password": "NewPilotPass2026!"},
    )
    assert r_confirm.status_code == 200, r_confirm.text

    assert anon.post(
        "/api/auth/password-reset/confirm",
        json={"token": token2, "new_password": "AnotherPass2026!"},
    ).status_code == 400

    # Old password fails, new password works (clear IP login rate-limit bucket used by prior test logins)
    from models import RateLimitModel

    db_rl = admin_env["SessionLocal"]()
    try:
        db_rl.query(RateLimitModel).filter(RateLimitModel.bucket_key.like("LOGIN_IP:%")).delete(
            synchronize_session=False
        )
        db_rl.commit()
    finally:
        db_rl.close()

    c_check = TestClient(main.app, base_url="http://localhost:8000")
    assert c_check.post(
        "/api/auth/login",
        json={"email": "sales@team.nura.io", "password": "StrongPass123!"},
        headers={"Origin": "http://localhost:8000"},
    ).status_code == 401
    assert c_check.post(
        "/api/auth/login",
        json={"email": "sales@team.nura.io", "password": "NewPilotPass2026!"},
        headers={"Origin": "http://localhost:8000"},
    ).status_code == 200

    # 7. Inactive user cannot receive reset link (400)
    assert c_owner.patch(
        f"/api/admin/users/{admin_env['sales_id']}",
        json={"is_active": False},
        headers=h_owner,
    ).status_code == 200
    assert c_owner.post(
        f"/api/admin/users/{admin_env['sales_id']}/reset-password",
        headers=h_owner,
    ).status_code == 400

    # 8. Audit trail recorded ADMIN_PASSWORD_RESET_ISSUED without leaking raw token
    db = admin_env["SessionLocal"]()
    try:
        audits = (
            db.query(AuditLogModel)
            .filter(
                AuditLogModel.tenant_id == admin_env["tenant_a"],
                AuditLogModel.event_type == "ADMIN_PASSWORD_RESET_ISSUED",
            )
            .all()
        )
        assert len(audits) == 2
        for a in audits:
            assert token1 not in (a.details_json or "")
            assert token2 not in (a.details_json or "")
        tokens_db = (
            db.query(PasswordResetTokenModel)
            .filter(PasswordResetTokenModel.user_id == admin_env["sales_id"])
            .all()
        )
        assert len(tokens_db) == 2
        assert all(t.used_at is not None for t in tokens_db)
    finally:
        db.close()


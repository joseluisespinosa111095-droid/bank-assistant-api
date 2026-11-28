"""R2A Safety Net Tests: Auth & Account Flows (`routers/auth.py`).

100% isolated on ephemeral SQLite databases in tmp_path / tmp_path_factory.
Covers:
- POST /api/auth/password-reset/request: generic anti-enumeration message for nonexistent & inactive users,
  token issuance + invalidation of previous token, and rate limit 429 with Retry-After.
- POST /api/auth/password-reset/confirm: single-use consumption -> login with new password, old password fails,
  all prior active sessions revoked; 400 on invalid/expired/reused token; 422 on password < 8 chars; 429 rate limit.
- POST /api/auth/me/password: keeps current session active while revoking other device sessions;
  400 on wrong current_password; 422 on same password or < 8 chars; 429 rate limit; PASSWORD_CHANGED_SELF audit.
- PATCH /api/auth/me/language: es/en persisted and reflected in GET /api/auth/me + USER_LANGUAGE_UPDATED audit; 422 invalid.
"""
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import shutil
import subprocess
import sys
from unittest.mock import patch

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
from models import AuditLogModel, PasswordResetTokenModel, TenantModel, UserModel
from services.external import EmailDeliveryService, GENERIC_PASSWORD_RESET_MESSAGE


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
def auth_template_db(tmp_path_factory) -> Path:
    tmpl_dir = tmp_path_factory.mktemp("r2a_auth_template")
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
def auth_env(auth_template_db: Path, tmp_path: Path):
    db_file = tmp_path / "auth_case.db"
    shutil.copy2(auth_template_db, db_file)

    eng = _make_sqlite_engine(db_file)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=eng)

    db = SessionLocal()
    try:
        pw_hash = main.pwd_context.hash("InitialPass123!")
        t_a = db.query(TenantModel).filter(TenantModel.slug == "default-org").one()
        u_active = UserModel(
            tenant_id=t_a.id,
            email="active@auth.nura.io",
            full_name="Active User",
            password_hash=pw_hash,
            role="OWNER_ADMIN",
            is_superadmin=False,
            is_active=True,
        )
        u_inactive = UserModel(
            tenant_id=t_a.id,
            email="inactive@auth.nura.io",
            full_name="Inactive User",
            password_hash=pw_hash,
            role="SALES_AGENT",
            is_superadmin=False,
            is_active=False,
        )
        db.add_all([u_active, u_inactive])
        db.commit()
        ids = {"tenant_a": t_a.id, "active_id": u_active.id, "inactive_id": u_inactive.id}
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


def _login(email: str, password: str = "InitialPass123!") -> tuple[TestClient, dict]:
    client = TestClient(main.app, base_url="http://localhost:8000")
    resp = client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
        headers={"Origin": "http://localhost:8000"},
    )
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": client.cookies.get("csrf_token", ""), "Origin": "http://localhost:8000"}


def test_01_password_reset_request_anti_enumeration_invalidation_and_rate_limit(auth_env):
    anon = TestClient(main.app, base_url="http://localhost:8000")
    sent_tokens: list[str] = []

    def _capture_email(recipient_email: str, raw_token: str, fallback_base_url: str = "") -> bool:
        sent_tokens.append(raw_token)
        return True

    with patch.object(EmailDeliveryService, "send_password_reset_email", side_effect=_capture_email):
        # 1. Nonexistent email -> generic anti-enumeration response, zero tokens issued
        r_missing = anon.post("/api/auth/password-reset/request", json={"email": "nobody@auth.nura.io"})
        assert r_missing.status_code == 200
        assert r_missing.json() == {"message": GENERIC_PASSWORD_RESET_MESSAGE}
        assert len(sent_tokens) == 0

        # 2. Inactive user -> same generic anti-enumeration response, zero tokens issued
        r_inactive = anon.post("/api/auth/password-reset/request", json={"email": "inactive@auth.nura.io"})
        assert r_inactive.status_code == 200
        assert r_inactive.json() == {"message": GENERIC_PASSWORD_RESET_MESSAGE}
        assert len(sent_tokens) == 0

        # 3. Active user -> issues token #1, then second request invalidates token #1 and issues token #2
        r_req1 = anon.post("/api/auth/password-reset/request", json={"email": "active@auth.nura.io"})
        assert r_req1.status_code == 200
        assert r_req1.json() == {"message": GENERIC_PASSWORD_RESET_MESSAGE}
        assert len(sent_tokens) == 1

        r_req2 = anon.post("/api/auth/password-reset/request", json={"email": "active@auth.nura.io"})
        assert r_req2.status_code == 200
        assert len(sent_tokens) == 2

        db = auth_env["SessionLocal"]()
        try:
            rows = (
                db.query(PasswordResetTokenModel)
                .filter(PasswordResetTokenModel.user_id == auth_env["active_id"])
                .order_by(PasswordResetTokenModel.id.asc())
                .all()
            )
            assert len(rows) == 2
            assert rows[0].used_at is not None  # prior token invalidated
            assert rows[1].used_at is None      # latest token active
        finally:
            db.close()

        # 4. Third request for same email hits IP/email window; 4th request exceeds email limit (3/900s) -> 429 + Retry-After
        r_req3 = anon.post("/api/auth/password-reset/request", json={"email": "active@auth.nura.io"})
        assert r_req3.status_code == 200
        r_req4 = anon.post("/api/auth/password-reset/request", json={"email": "active@auth.nura.io"})
        assert r_req4.status_code == 429
        assert "retry-after" in {k.lower() for k in r_req4.headers.keys()}


def test_02_password_reset_confirm_lifecycle_session_revocation_and_guards(auth_env):
    # Create 2 active sessions on separate devices BEFORE reset
    dev1, _ = _login("active@auth.nura.io")
    dev2, _ = _login("active@auth.nura.io")
    assert dev1.get("/api/auth/me").status_code == 200
    assert dev2.get("/api/auth/me").status_code == 200

    anon = TestClient(main.app, base_url="http://localhost:8000")
    issued: list[str] = []

    with patch.object(
        EmailDeliveryService,
        "send_password_reset_email",
        side_effect=lambda recipient_email, raw_token, fallback_base_url="": (issued.append(raw_token) or True),
    ):
        assert anon.post("/api/auth/password-reset/request", json={"email": "active@auth.nura.io"}).status_code == 200
    assert len(issued) == 1
    valid_token = issued[0]

    # 1. Short password (<8 chars) -> 422
    r_short = anon.post("/api/auth/password-reset/confirm", json={"token": valid_token, "new_password": "short"})
    assert r_short.status_code == 422

    # 2. Invalid token -> 400
    r_bad = anon.post("/api/auth/password-reset/confirm", json={"token": "nonexistent-token-xyz-1234567890", "new_password": "NewStrongPass999!"})
    assert r_bad.status_code == 400

    # 3. Valid token consumption -> 200, revokes ALL prior active sessions, new password works, old fails
    r_ok = anon.post("/api/auth/password-reset/confirm", json={"token": valid_token, "new_password": "NewStrongPass999!"})
    assert r_ok.status_code == 200, r_ok.text

    # Prior sessions revoked immediately
    assert dev1.get("/api/auth/me").status_code == 401
    assert dev2.get("/api/auth/me").status_code == 401

    # Old password fails, new password succeeds
    c_test = TestClient(main.app, base_url="http://localhost:8000")
    assert c_test.post("/api/auth/login", json={"email": "active@auth.nura.io", "password": "InitialPass123!"}, headers={"Origin": "http://localhost:8000"}).status_code == 401
    assert c_test.post("/api/auth/login", json={"email": "active@auth.nura.io", "password": "NewStrongPass999!"}, headers={"Origin": "http://localhost:8000"}).status_code == 200

    # 4. Reusing already-consumed token -> 400
    r_reuse = anon.post("/api/auth/password-reset/confirm", json={"token": valid_token, "new_password": "AnotherPass888!"})
    assert r_reuse.status_code == 400


def test_03_password_reset_confirm_expired_token_and_rate_limit(auth_env):
    anon = TestClient(main.app, base_url="http://localhost:8000")
    issued: list[str] = []

    with patch.object(
        EmailDeliveryService,
        "send_password_reset_email",
        side_effect=lambda recipient_email, raw_token, fallback_base_url="": (issued.append(raw_token) or True),
    ):
        assert anon.post("/api/auth/password-reset/request", json={"email": "active@auth.nura.io"}).status_code == 200
    expired_token = issued[0]

    # Force token expiration in SQLite (preserving CHECK expires_at > created_at) to verify `expires_at > :now_utc`
    db = auth_env["SessionLocal"]()
    try:
        tok = db.query(PasswordResetTokenModel).filter(PasswordResetTokenModel.user_id == auth_env["active_id"]).one()
        now_utc = datetime.now(timezone.utc)
        tok.created_at = now_utc - timedelta(minutes=35)
        tok.expires_at = now_utc - timedelta(seconds=10)
        db.commit()
    finally:
        db.close()

    r_exp = anon.post("/api/auth/password-reset/confirm", json={"token": expired_token, "new_password": "ValidNewPass123!"})
    assert r_exp.status_code == 400, r_exp.text

    # Confirm rate limit (5 attempts allowed per IP / 300s -> 6th attempt returns 429 + Retry-After)
    # Attempt 1 was r_exp above; consume attempts 2..5
    for i in range(4):
        r_try = anon.post("/api/auth/password-reset/confirm", json={"token": f"bad-token-attempt-{i}-123456", "new_password": "ValidNewPass123!"})
        assert r_try.status_code == 400
    r_rl = anon.post("/api/auth/password-reset/confirm", json={"token": "bad-token-attempt-6-123456", "new_password": "ValidNewPass123!"})
    assert r_rl.status_code == 429
    assert "retry-after" in {k.lower() for k in r_rl.headers.keys()}


def test_04_change_my_password_keeps_current_session_revokes_others_and_rate_limits(auth_env):
    dev1, hdr1 = _login("active@auth.nura.io")
    dev2, _ = _login("active@auth.nura.io")
    assert dev1.get("/api/auth/me").status_code == 200
    assert dev2.get("/api/auth/me").status_code == 200

    # 1. Wrong current password -> 400
    r_wrong = dev1.post(
        "/api/auth/me/password",
        json={"current_password": "WrongPassword!", "new_password": "BrandNewPass123!"},
        headers=hdr1,
    )
    assert r_wrong.status_code == 400

    # 2. Same password as current -> 422
    r_same = dev1.post(
        "/api/auth/me/password",
        json={"current_password": "InitialPass123!", "new_password": "InitialPass123!"},
        headers=hdr1,
    )
    assert r_same.status_code == 422

    # 3. Password < 8 chars -> 422
    r_short = dev1.post(
        "/api/auth/me/password",
        json={"current_password": "InitialPass123!", "new_password": "1234567"},
        headers=hdr1,
    )
    assert r_short.status_code == 422

    # 4. Successful password change -> keeps dev1 session, revokes dev2 session, audits PASSWORD_CHANGED_SELF
    r_ok = dev1.post(
        "/api/auth/me/password",
        json={"current_password": "InitialPass123!", "new_password": "UpdatedSelfPass789!"},
        headers=hdr1,
    )
    assert r_ok.status_code == 200, r_ok.text
    assert dev1.get("/api/auth/me").status_code == 200  # current session preserved
    assert dev2.get("/api/auth/me").status_code == 401  # other device session revoked

    db = auth_env["SessionLocal"]()
    try:
        events = [
            e.event_type
            for e in db.query(AuditLogModel)
            .filter(AuditLogModel.actor_user_id == auth_env["active_id"])
            .all()
        ]
        assert "PASSWORD_CHANGED_SELF" in events
        assert "PASSWORD_CHANGE_FAILED_CURRENT_MISMATCH" in events
    finally:
        db.close()

    # 5. Rate limit on POST /api/auth/me/password (5 attempts -> 6th returns 429)
    for _ in range(5):
        r_fail = dev1.post(
            "/api/auth/me/password",
            json={"current_password": "WrongAgain!", "new_password": "AnotherPass999!"},
            headers=hdr1,
        )
        assert r_fail.status_code == 400
    r_429 = dev1.post(
        "/api/auth/me/password",
        json={"current_password": "WrongAgain!", "new_password": "AnotherPass999!"},
        headers=hdr1,
    )
    assert r_429.status_code == 429
    assert "retry-after" in {k.lower() for k in r_429.headers.keys()}


def test_05_update_my_language_persistence_audit_and_validation(auth_env):
    client, hdr = _login("active@auth.nura.io")

    # Invalid language -> 422
    r_bad = client.patch("/api/auth/me/language", json={"preferred_language": "fr"}, headers=hdr)
    assert r_bad.status_code == 422

    # Switch to Spanish -> 200 & reflected in /api/auth/me
    r_es = client.patch("/api/auth/me/language", json={"preferred_language": "es"}, headers=hdr)
    assert r_es.status_code == 200, r_es.text
    assert r_es.json()["preferred_language"] == "es"
    assert client.get("/api/auth/me").json()["preferred_language"] == "es"

    # Switch back to English -> 200 & reflected in /api/auth/me
    r_en = client.patch("/api/auth/me/language", json={"preferred_language": "en"}, headers=hdr)
    assert r_en.status_code == 200
    assert client.get("/api/auth/me").json()["preferred_language"] == "en"

    # Verify USER_LANGUAGE_UPDATED audit events
    db = auth_env["SessionLocal"]()
    try:
        lang_audits = (
            db.query(AuditLogModel)
            .filter(
                AuditLogModel.actor_user_id == auth_env["active_id"],
                AuditLogModel.event_type == "USER_LANGUAGE_UPDATED",
            )
            .all()
        )
        assert len(lang_audits) == 2
    finally:
        db.close()

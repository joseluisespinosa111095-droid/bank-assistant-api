"""R2A Safety Net Tests: Assistant HTTP Lifecycle & Multi-User/Multi-Tenant Isolation (`routers/assistant.py`).

100% isolated on ephemeral SQLite databases in tmp_path / tmp_path_factory.
Mocks `google.genai.Client` so zero external API calls occur.
Covers:
- Full E2E: POST /api/conversations -> POST /chat-ejecutivo (user+executive persistence + AI_CHAT_REQUEST audit)
  -> GET /api/conversations/{id}/messages (chronological) -> DELETE /api/conversations/{id} (cascade delete + 404).
- Implicit conversation creation when POST /chat-ejecutivo omits conversation_id.
- Cross-user same-tenant isolation (User B in Tenant A: not listed, 404 on GET/DELETE, 403 on POST /chat-ejecutivo).
- Cross-tenant isolation (Tenant B on Tenant A conversation: 404 on GET/DELETE, 403 on POST /chat-ejecutivo).
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
from unittest.mock import MagicMock, patch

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
from models import AuditLogModel, ChatMessageModel, TenantModel, TenantModuleModel, UserModel
from services.external import clear_gemini_client_cache
from services.external import gemini as gemini_mod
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
def assistant_template_db(tmp_path_factory) -> Path:
    tmpl_dir = tmp_path_factory.mktemp("r2a_assistant_template")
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
def assistant_env(assistant_template_db: Path, tmp_path: Path):
    db_file = tmp_path / "assistant_case.db"
    shutil.copy2(assistant_template_db, db_file)

    eng = _make_sqlite_engine(db_file)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=eng)

    db = SessionLocal()
    try:
        pw_hash = main.pwd_context.hash("StrongPass123!")
        t_a = db.query(TenantModel).filter(TenantModel.slug == "default-org").one()
        t_b = TenantModel(name="Tenant B Chat", slug="tenant-b-chat", is_active=True)
        db.add(t_b)
        db.flush()
        db.add(TenantModuleModel(tenant_id=t_b.id, module_code="CORE", is_enabled=True))
        ensure_tenant_sequences_for_modules(db, t_b.id, ["CORE"])

        u_a1 = UserModel(tenant_id=t_a.id, email="user1@a.nura.io", full_name="User A1", password_hash=pw_hash, role="OWNER_ADMIN", is_superadmin=False, is_active=True)
        u_a2 = UserModel(tenant_id=t_a.id, email="user2@a.nura.io", full_name="User A2", password_hash=pw_hash, role="SALES_AGENT", is_superadmin=False, is_active=True)
        u_b1 = UserModel(tenant_id=t_b.id, email="user1@b.nura.io", full_name="User B1", password_hash=pw_hash, role="OWNER_ADMIN", is_superadmin=False, is_active=True)
        db.add_all([u_a1, u_a2, u_b1])
        db.commit()
        ids = {"tenant_a": t_a.id, "tenant_b": t_b.id}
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
    resp = client.post(
        "/api/auth/login",
        json={"email": email, "password": "StrongPass123!"},
        headers={"Origin": "http://localhost:8000"},
    )
    assert resp.status_code == 200, resp.text
    return client, {"X-CSRF-Token": client.cookies.get("csrf_token", ""), "Origin": "http://localhost:8000"}


def test_01_assistant_full_e2e_lifecycle_and_implicit_conversation(assistant_env):
    c_a1, h_a1 = _login("user1@a.nura.io")

    turn_counter = [0]

    def _fake_generate(**kwargs):
        turn_counter[0] += 1
        resp = MagicMock()
        resp.text = f"Respuesta NURA #{turn_counter[0]}"
        return resp

    mock_client = MagicMock()
    mock_client.models.generate_content.side_effect = _fake_generate

    clear_gemini_client_cache()
    with patch.dict(
        os.environ,
        {"GEMINI_API_KEY": "test-r2a-assistant-key", "GEMINI_MODEL": "gemini-2.5-flash", "GEMINI_API_VERSION": "v1beta"},
        clear=False,
    ), patch.object(gemini_mod.genai, "Client", return_value=mock_client):
        # 1. Explicit conversation creation
        r_conv = c_a1.post("/api/conversations", json={"title": "Sesión Pipeline Q4"}, headers=h_a1)
        assert r_conv.status_code == 200, r_conv.text
        conv_id = r_conv.json()["id"]
        assert r_conv.json()["title"] == "Sesión Pipeline Q4"

        # 2. Send two turns via POST /chat-ejecutivo
        r_m1 = c_a1.post("/chat-ejecutivo", json={"mensaje": "Primer mensaje", "conversation_id": conv_id}, headers=h_a1)
        assert r_m1.status_code == 200, r_m1.text
        assert r_m1.json() == {"conversation_id": conv_id, "respuesta": "Respuesta NURA #1"}

        r_m2 = c_a1.post("/chat-ejecutivo", json={"mensaje": "Segundo mensaje", "conversation_id": conv_id}, headers=h_a1)
        assert r_m2.status_code == 200, r_m2.text
        assert r_m2.json() == {"conversation_id": conv_id, "respuesta": "Respuesta NURA #2"}

        # 3. GET messages returns chronological history (user -> executive -> user -> executive)
        r_hist = c_a1.get(f"/api/conversations/{conv_id}/messages")
        assert r_hist.status_code == 200
        msgs = r_hist.json()
        assert [(m["role"], m["content"]) for m in msgs] == [
            ("user", "Primer mensaje"),
            ("executive", "Respuesta NURA #1"),
            ("user", "Segundo mensaje"),
            ("executive", "Respuesta NURA #2"),
        ]

        # 4. Implicit conversation creation when conversation_id is omitted
        r_impl = c_a1.post("/chat-ejecutivo", json={"mensaje": "Consulta rápida sin id"}, headers=h_a1)
        assert r_impl.status_code == 200, r_impl.text
        impl_conv_id = r_impl.json()["conversation_id"]
        assert impl_conv_id != conv_id
        r_list = c_a1.get("/api/conversations")
        assert r_list.status_code == 200
        assert {c["id"] for c in r_list.json()} == {conv_id, impl_conv_id}

        # 5. Verify AI_CHAT_REQUEST audit events recorded
        db = assistant_env["SessionLocal"]()
        try:
            chat_audits = (
                db.query(AuditLogModel)
                .filter(
                    AuditLogModel.tenant_id == assistant_env["tenant_a"],
                    AuditLogModel.event_type == "AI_CHAT_REQUEST",
                )
                .all()
            )
            assert len(chat_audits) == 3
        finally:
            db.close()

        # 6. DELETE conversation cascades to ChatMessageModel and subsequent GET returns 404
        r_del = c_a1.delete(f"/api/conversations/{conv_id}", headers=h_a1)
        assert r_del.status_code == 200, r_del.text
        assert c_a1.get(f"/api/conversations/{conv_id}/messages").status_code == 404

        db = assistant_env["SessionLocal"]()
        try:
            remaining = db.query(ChatMessageModel).filter(ChatMessageModel.conversation_id == conv_id).count()
            assert remaining == 0
        finally:
            db.close()
    clear_gemini_client_cache()


def test_02_assistant_cross_user_same_tenant_and_cross_tenant_isolation(assistant_env):
    c_a1, h_a1 = _login("user1@a.nura.io")
    c_a2, h_a2 = _login("user2@a.nura.io")
    c_b1, h_b1 = _login("user1@b.nura.io")

    r_conv = c_a1.post("/api/conversations", json={"title": "Privada A1"}, headers=h_a1)
    assert r_conv.status_code == 200
    conv_a1_id = r_conv.json()["id"]

    # Cross-user within SAME tenant (User A2 -> User A1's conversation)
    assert c_a2.get("/api/conversations").json() == []
    assert c_a2.get(f"/api/conversations/{conv_a1_id}/messages").status_code == 404
    assert c_a2.delete(f"/api/conversations/{conv_a1_id}", headers=h_a2).status_code == 404
    assert (
        c_a2.post("/chat-ejecutivo", json={"mensaje": "Intrusión", "conversation_id": conv_a1_id}, headers=h_a2).status_code
        == 403
    )

    # Cross-tenant (Tenant B User B1 -> Tenant A User A1's conversation)
    assert c_b1.get("/api/conversations").json() == []
    assert c_b1.get(f"/api/conversations/{conv_a1_id}/messages").status_code == 404
    assert c_b1.delete(f"/api/conversations/{conv_a1_id}", headers=h_b1).status_code == 404
    assert (
        c_b1.post("/chat-ejecutivo", json={"mensaje": "Cross tenant", "conversation_id": conv_a1_id}, headers=h_b1).status_code
        == 403
    )

    # Verify User A1's conversation was untouched
    assert c_a1.get(f"/api/conversations/{conv_a1_id}/messages").status_code == 200

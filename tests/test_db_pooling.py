"""Unit tests for T1 PostgreSQL connection pooling, lifecycle disposal, and chat DB txn release."""
import os
from pathlib import Path
import sys
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import QueuePool

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

os.environ["ENVIRONMENT"] = "development"
os.environ["RENDER"] = "false"
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("RATE_LIMIT_HMAC_SECRET", "test-secret-key-at-least-32-chars-long-abc123")

import db_config
import main
from models import Base, PlatformModuleModel, TenantModel, TenantModuleModel, UserModel
from routers import assistant as assistant_router
from schemas.core_crm import ChatRequest

PG_SAMPLE_URL = "postgresql+psycopg://nura_user:secret@localhost:5432/nuradb"
POOL_ENV_KEYS = (
    "DB_POOL_SIZE",
    "DB_MAX_OVERFLOW",
    "DB_POOL_RECYCLE",
    "DB_POOL_TIMEOUT",
    "DB_CONNECT_TIMEOUT",
)


def _clear_pool_env(monkeypatch):
    for key in POOL_ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def test_postgres_pool_defaults_and_connect_args(monkeypatch):
    _clear_pool_env(monkeypatch)

    connect_args = db_config.get_engine_connect_args(PG_SAMPLE_URL)
    assert connect_args == {
        "connect_timeout": 10,
        "keepalives": 1,
        "keepalives_idle": 30,
        "keepalives_interval": 10,
        "keepalives_count": 5,
    }

    pool_kwargs = db_config.get_engine_pool_kwargs(PG_SAMPLE_URL)
    assert pool_kwargs == {
        "pool_size": 5,
        "max_overflow": 3,
        "pool_pre_ping": True,
        "pool_recycle": 300,
        "pool_timeout": 15,
        "pool_use_lifo": True,
    }

    eng = db_config.create_runtime_engine(PG_SAMPLE_URL)
    try:
        assert isinstance(eng.pool, QueuePool)
        assert eng.pool.size() == 5
        assert eng.pool._max_overflow == 3
        assert eng.pool._pre_ping is True
        assert eng.pool._recycle == 300
        assert eng.pool._timeout == 15
        assert eng.pool._pool.use_lifo is True
    finally:
        eng.dispose()


def test_postgres_pool_env_overrides(monkeypatch):
    _clear_pool_env(monkeypatch)
    monkeypatch.setenv("DB_POOL_SIZE", "4")
    monkeypatch.setenv("DB_MAX_OVERFLOW", "2")
    monkeypatch.setenv("DB_POOL_RECYCLE", "180")
    monkeypatch.setenv("DB_POOL_TIMEOUT", "10")
    monkeypatch.setenv("DB_CONNECT_TIMEOUT", "7")

    assert db_config.get_engine_connect_args(PG_SAMPLE_URL)["connect_timeout"] == 7

    eng = db_config.create_runtime_engine(PG_SAMPLE_URL)
    try:
        assert isinstance(eng.pool, QueuePool)
        assert eng.pool.size() == 4
        assert eng.pool._max_overflow == 2
        assert eng.pool._pre_ping is True
        assert eng.pool._recycle == 180
        assert eng.pool._timeout == 10
        assert eng.pool._pool.use_lifo is True
    finally:
        eng.dispose()


@pytest.mark.parametrize(
    ("env_name", "bad_val"),
    [
        ("DB_POOL_SIZE", "0"),
        ("DB_POOL_SIZE", "abc"),
        ("DB_MAX_OVERFLOW", "-1"),
        ("DB_POOL_RECYCLE", "0"),
        ("DB_POOL_TIMEOUT", "0"),
        ("DB_CONNECT_TIMEOUT", "-5"),
    ],
)
def test_postgres_pool_env_validation_rejects_invalid_values(monkeypatch, env_name, bad_val):
    _clear_pool_env(monkeypatch)
    monkeypatch.setenv(env_name, bad_val)

    with pytest.raises(ValueError, match=env_name):
        db_config.create_runtime_engine(PG_SAMPLE_URL)


def test_sqlite_remains_intact_without_postgres_pool_kwargs(monkeypatch):
    monkeypatch.setenv("DB_POOL_SIZE", "4")
    monkeypatch.setenv("DB_MAX_OVERFLOW", "2")

    assert db_config.get_engine_connect_args("sqlite:///./local_dev.db") == {
        "check_same_thread": False
    }
    assert db_config.get_engine_pool_kwargs("sqlite:///./local_dev.db") == {}
    assert db_config.get_engine_pool_kwargs("sqlite:///:memory:") == {}

    eng = db_config.create_runtime_engine("sqlite:///:memory:")
    try:
        with eng.connect() as conn:
            assert conn.exec_driver_sql("SELECT 1").scalar() == 1
    finally:
        eng.dispose()


def test_lifespan_disposes_engine_on_shutdown():
    with patch.object(main, "verify_database_schema_compatibility") as mock_verify, \
         patch.object(main.engine, "dispose") as mock_dispose:
        with TestClient(main.app):
            mock_verify.assert_called_once_with(main.engine)
            mock_dispose.assert_not_called()
        mock_dispose.assert_called_once()


def test_alembic_env_preserves_nullpool():
    env_source = (REPO_ROOT / "alembic" / "env.py").read_text(encoding="utf-8")
    assert "poolclass=pool.NullPool" in env_source


def test_chat_ejecutivo_releases_db_transaction_during_gemini_call(tmp_path):
    db_file = tmp_path / "chat_txn_test.db"
    eng = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(eng, "connect")
    def _fk(conn, _):
        cur = conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(bind=eng)
    TestSession = sessionmaker(autocommit=False, autoflush=False, bind=eng)

    db = TestSession()
    try:
        db.add(
            PlatformModuleModel(
                code="CORE",
                name="Core CRM",
                is_core_mandatory=True,
                is_assignable=False,
                is_active=True,
            )
        )
        tenant = TenantModel(name="Pool Test Org", slug="pool-test-org", is_active=True)
        db.add(tenant)
        db.flush()
        db.add(TenantModuleModel(tenant_id=tenant.id, module_code="CORE", is_enabled=True))
        user = UserModel(
            tenant_id=tenant.id,
            email="agent@pooltest.com",
            full_name="Pool Agent",
            password_hash=main.pwd_context.hash("StrongPass123!"),
            role="SALES_AGENT",
            is_superadmin=False,
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

        observed_in_txn = []

        def _fake_generate_reply(*, user_message, prior_messages, user_role, enabled_modules):
            observed_in_txn.append(db.in_transaction())
            assert user_role == "SALES_AGENT"
            assert "CORE" in enabled_modules
            return "Clean reply without open DB transaction."

        fake_request = MagicMock()
        fake_request.client.host = "127.0.0.1"
        fake_request.headers = {}

        with patch.object(assistant_router.AIService, "generate_reply", side_effect=_fake_generate_reply):
            result = assistant_router.chat_ejecutivo(
                req=ChatRequest(mensaje="Hola Nura"),
                request=fake_request,
                current_user=user,
                db=db,
            )

        assert observed_in_txn == [False]
        assert result["respuesta"] == "Clean reply without open DB transaction."
        assert result["conversation_id"] is not None
    finally:
        db.close()
        eng.dispose()

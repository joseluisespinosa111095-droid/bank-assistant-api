import os

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker


def is_production() -> bool:
    return (
        os.getenv("RENDER", "false").strip().lower() == "true"
        or os.getenv("ENVIRONMENT", "development").strip().lower() == "production"
    )


def is_sqlite_url(url: str) -> bool:
    if not isinstance(url, str):
        return False
    lowered = url.strip().lower()
    return lowered.startswith("sqlite://") or lowered.startswith("sqlite+pysqlite://")


def normalize_database_url(raw_url: str, *, allow_sqlite: bool = True) -> str:
    if not isinstance(raw_url, str) or not raw_url.strip():
        raise ValueError("Database URL must be a non-empty string.")

    url = raw_url.strip()

    if "#" in url:
        raise ValueError(
            "Database URL contains an unencoded '#' character; percent-encode it as '%23'."
        )

    lowered = url.lower()

    if lowered.startswith("postgresql+psycopg2://") or lowered.startswith("postgres+psycopg2://"):
        raise ValueError(
            "Driver 'psycopg2' is not supported; use 'postgresql+psycopg://' (psycopg v3)."
        )

    if lowered.startswith("postgresql+psycopg://"):
        return "postgresql+psycopg://" + url[len("postgresql+psycopg://"):]

    if lowered.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://"):]

    if lowered.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://"):]

    if is_sqlite_url(url):
        if not allow_sqlite:
            raise RuntimeError("SQLite database URLs are not allowed in production.")
        return url

    raise ValueError("Unsupported database URL scheme.")


def get_migration_database_url() -> str:
    raw_url = (os.getenv("MIGRATION_DATABASE_URL") or "").strip()
    if not raw_url:
        raw_url = (os.getenv("DATABASE_URL") or "").strip()
    if not raw_url:
        raise RuntimeError(
            "CRITICAL: MIGRATION_DATABASE_URL or DATABASE_URL must be set for migrations."
        )
    return normalize_database_url(raw_url, allow_sqlite=not is_production())


def get_runtime_database_url() -> str:
    raw_url = (os.getenv("DATABASE_URL") or "").strip()
    if not raw_url:
        raise RuntimeError("CRITICAL: DATABASE_URL must be set.")
    return normalize_database_url(raw_url, allow_sqlite=not is_production())


DEFAULT_DB_POOL_SIZE = 5
DEFAULT_DB_MAX_OVERFLOW = 3
DEFAULT_DB_POOL_RECYCLE = 300
DEFAULT_DB_POOL_TIMEOUT = 15
DEFAULT_DB_CONNECT_TIMEOUT = 10


def _parse_int_env(name: str, default: int, *, minimum: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError as exc:
        raise ValueError(f"{name} must be an integer >= {minimum}.") from exc
    if value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}.")
    return value


def get_engine_connect_args(url: str) -> dict:
    if is_sqlite_url(url):
        return {"check_same_thread": False}
    return {
        "connect_timeout": _parse_int_env("DB_CONNECT_TIMEOUT", DEFAULT_DB_CONNECT_TIMEOUT, minimum=1),
        "keepalives": 1,
        "keepalives_idle": 30,
        "keepalives_interval": 10,
        "keepalives_count": 5,
    }


def get_engine_pool_kwargs(url: str) -> dict:
    if is_sqlite_url(url):
        return {}
    return {
        "pool_size": _parse_int_env("DB_POOL_SIZE", DEFAULT_DB_POOL_SIZE, minimum=1),
        "max_overflow": _parse_int_env("DB_MAX_OVERFLOW", DEFAULT_DB_MAX_OVERFLOW, minimum=0),
        "pool_pre_ping": True,
        "pool_recycle": _parse_int_env("DB_POOL_RECYCLE", DEFAULT_DB_POOL_RECYCLE, minimum=1),
        "pool_timeout": _parse_int_env("DB_POOL_TIMEOUT", DEFAULT_DB_POOL_TIMEOUT, minimum=1),
        "pool_use_lifo": True,
    }


def create_runtime_engine(database_url: str):
    connect_args = get_engine_connect_args(database_url)
    pool_kwargs = get_engine_pool_kwargs(database_url)
    return create_engine(database_url, connect_args=connect_args, **pool_kwargs)


_RUNTIME_DB_ATTRS = frozenset({"DATABASE_URL", "connect_args", "engine", "SessionLocal"})


def _init_runtime_db() -> None:
    """Lazily initializes the singleton runtime SQLAlchemy engine & SessionLocal once.

    Using PEP 562 module __getattr__ keeps `db_config` as the single source of truth
    for runtime `engine` and `SessionLocal` without breaking tools that import URL
    helpers when only `MIGRATION_DATABASE_URL` is set (e.g. `alembic/env.py`).
    """
    if "engine" in globals() and "SessionLocal" in globals():
        return
    database_url = get_runtime_database_url()
    connect_args = get_engine_connect_args(database_url)
    pool_kwargs = get_engine_pool_kwargs(database_url)
    engine = create_engine(database_url, connect_args=connect_args, **pool_kwargs)
    session_local = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    globals()["DATABASE_URL"] = database_url
    globals()["connect_args"] = connect_args
    globals()["engine"] = engine
    globals()["SessionLocal"] = session_local


def __getattr__(name: str):
    if name in _RUNTIME_DB_ATTRS:
        _init_runtime_db()
        return globals()[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

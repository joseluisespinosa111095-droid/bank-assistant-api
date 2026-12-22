"""Read-only preflight from the Oregon service, before migrations or traffic."""
import os
import re
import sys

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.pool import NullPool

from core.config import EXPECTED_ALEMBIC_REVISION
from db_config import get_migration_database_url, get_runtime_database_url


def check_targets(expected_host, urls):
    # Compare to the short Internal Database URL host copied independently
    # from the intended Render instance. Reject libpq connection overrides.
    if not re.fullmatch(r"dpg-[a-z0-9-]+", expected_host):
        raise ValueError("Expected an internal Render database hostname")
    parsed = [make_url(url) for url in urls]
    for target in parsed:
        if (target.drivername != "postgresql+psycopg" or target.host != expected_host
                or target.port not in (None, 5432) or not target.database
                or target.database != parsed[0].database
                or set(target.query) - {"sslmode", "application_name"}):
            raise ValueError("Database target mismatch")


def probe(url):
    engine = create_engine(url, poolclass=NullPool, connect_args={"connect_timeout": 5})
    try:
        with engine.connect() as conn:
            conn.exec_driver_sql("SET TRANSACTION READ ONLY")
            conn.exec_driver_sql("SET LOCAL statement_timeout = '5s'")
            row = conn.execute(text(
                "SELECT current_database(), inet_server_addr(), version_num FROM alembic_version"
            )).one()
            if (row[0] != engine.url.database or not row[1]
                    or row[2] != EXPECTED_ALEMBIC_REVISION):
                raise ValueError("Unexpected server or revision")
            return tuple(row)
    finally:
        engine.dispose()


def main():
    try:
        urls = [get_runtime_database_url(), get_migration_database_url()]
        check_targets(os.getenv("NURA_EXPECTED_INTERNAL_HOST", ""), urls)
        if probe(urls[0]) != probe(urls[1]):
            raise ValueError("Runtime and migration servers differ")
    except Exception:
        print("Preflight failed. Check internal host, connection settings, access and schema.", file=sys.stderr)
        return 1
    print("Both read-only checks reached the expected database and revision.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

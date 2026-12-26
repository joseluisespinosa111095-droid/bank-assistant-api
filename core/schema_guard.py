from typing import Optional

from sqlalchemy import inspect, text
from sqlalchemy.orm import Session

import db_config
from core.config import EXPECTED_ALEMBIC_REVISION, IS_PRODUCTION, logger

# --- STARTUP SCHEMA GUARD (100% READ-ONLY) ---
_AUTH_SECURITY_SCHEMA_READY = False


def is_auth_security_schema_ready(db: Optional[Session] = None) -> bool:
    global _AUTH_SECURITY_SCHEMA_READY
    if _AUTH_SECURITY_SCHEMA_READY:
        return True
    target_bind = db.get_bind() if db is not None else db_config.engine
    try:
        tables = set(inspect(target_bind).get_table_names())
        if {"rate_limits", "password_reset_tokens"}.issubset(tables):
            _AUTH_SECURITY_SCHEMA_READY = True
            return True
    except Exception:
        pass
    return False


def verify_database_schema_compatibility(db_engine):
    global _AUTH_SECURITY_SCHEMA_READY
    if not IS_PRODUCTION and "sqlite" in str(db_engine.url):
        is_auth_security_schema_ready()
        return  # SQLite dev DB trusts test fixtures / alembic
    try:
        inspector = inspect(db_engine)
        tables = set(inspector.get_table_names())
        base_required_tables = {
            "wa_pilot_messages", "inbox_threads", "inbox_messages", "inbox_templates",
            "tenants", "tenant_sequences",
            "platform_modules", "platform_module_dependencies", "tenant_modules",
            "re_media",
            "re_opportunities",
            "re_referrals",
            "re_followups",
            "re_units", "re_developments",
            "broker_lenders", "broker_cases", "broker_submissions", "broker_commissions",
            "commerce_items", "commerce_quotes", "commerce_quote_items", "commerce_sales", "commerce_payments",
            "users", "sessions", "conversations", "chat_messages", "audit_logs",
            "customers", "customer_documents", "leads", "lead_stage_history",
            "interactions", "follow_up_logs", "loans", "loan_installments",
            "loan_payments", "loan_payment_allocations",
            "rate_limits", "password_reset_tokens"
        }
        if not base_required_tables.issubset(tables):
            missing = base_required_tables - tables
            raise RuntimeError(f"Database schema is missing required tables: {missing}")

        tenant_cols = {c["name"] for c in inspector.get_columns("tenants")}
        required_branding_cols = {"logo_data_url", "business_phone", "business_address"}
        if not required_branding_cols.issubset(tenant_cols):
            missing_cols = required_branding_cols - tenant_cols
            raise RuntimeError(f"Table 'tenants' is missing required branding columns: {missing_cols}")

        with db_engine.connect() as conn:
            res = conn.execute(text("SELECT version_num FROM alembic_version")).fetchone()
            if not res:
                raise RuntimeError("No alembic_version record found in database.")
            rev = res[0]
            if rev != EXPECTED_ALEMBIC_REVISION:
                raise RuntimeError(
                    f"Database schema is at revision '{rev}', expected '{EXPECTED_ALEMBIC_REVISION}'. Run 'alembic upgrade head'."
                )
            _AUTH_SECURITY_SCHEMA_READY = True
    except Exception as e:
        logger.error(f"Schema compatibility guard failed: {e}")
        raise

"""Isolated WhatsApp pilot transcript."""
from alembic import op
from sqlalchemy import Column, Integer, ForeignKey, Text, String, DateTime, UniqueConstraint

revision = "032"
down_revision = "031"
branch_labels = depends_on = None


def upgrade():
    op.create_table("wa_pilot_messages",
        Column("id", Integer, primary_key=True),
        Column("tenant_id", Integer, ForeignKey("tenants.id"), nullable=False),
        Column("binding", String(64), nullable=False),
        Column("provider_id", String(512)),
        Column("correlation", String(36), nullable=False, unique=True),
        Column("reply_to", Integer),
        Column("body", Text, nullable=False),
        Column("state", String(16), nullable=False),
        Column("created", DateTime(timezone=True), nullable=False),
        UniqueConstraint("tenant_id", "binding", "provider_id", name="uq_wa_provider"),
        UniqueConstraint("tenant_id", "binding", "reply_to", name="uq_wa_reply"),
    )
    op.create_index("ix_wa_history", "wa_pilot_messages", ["tenant_id", "binding", "created"])


def downgrade():
    op.drop_table("wa_pilot_messages")

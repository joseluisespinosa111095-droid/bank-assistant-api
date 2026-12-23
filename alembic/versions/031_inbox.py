"""Manual correspondence, tenant-scoped templates and message history."""
from alembic import op
from sqlalchemy import (
    Column, Integer, DateTime, Text, String, ForeignKey, ForeignKeyConstraint,
    UniqueConstraint, CheckConstraint
)

revision = '031'
down_revision = '030'
branch_labels = depends_on = None


def upgrade():
    op.create_table("inbox_threads",
        Column("id", Integer, primary_key=True),
        Column("tenant_id", Integer, ForeignKey("tenants.id"), nullable=False),
        Column("customer_id", Integer),
        Column("lead_id", Integer),
        Column("channel", String(16), nullable=False),
        Column("state", String(12), nullable=False),
        Column("updated", DateTime(timezone=True), nullable=False),
        UniqueConstraint("tenant_id", "id", name="uq_it_id"),
        UniqueConstraint("tenant_id", "customer_id", "channel", name="uq_it_customer"),
        UniqueConstraint("tenant_id", "lead_id", "channel", name="uq_it_lead"),
        CheckConstraint("(customer_id IS NULL) <> (lead_id IS NULL)", name="ck_it_person"),
        CheckConstraint("state in ('open','pending','resolved')", name="ck_it_state"),
        CheckConstraint("channel in ('whatsapp','email','instagram','messenger')", name="ck_it_channel"),
        ForeignKeyConstraint(["tenant_id","customer_id"], ["customers.tenant_id","customers.id"]),
        ForeignKeyConstraint(["tenant_id","lead_id"], ["leads.tenant_id","leads.id"]),
    )
    op.create_index("ix_it_time", "inbox_threads", ["tenant_id","updated"])
    op.create_table("inbox_messages",
        Column("id", Integer, primary_key=True),
        Column("tenant_id", Integer, nullable=False),
        Column("thread_id", Integer, nullable=False),
        Column("author_id", Integer, nullable=False),
        Column("request_key", String(36), nullable=False),
        Column("direction", String(12), nullable=False),
        Column("body", Text, nullable=False),
        Column("created", DateTime(timezone=True), nullable=False),
        UniqueConstraint("tenant_id","request_key", name="uq_im_key"),
        ForeignKeyConstraint(["tenant_id","thread_id"], ["inbox_threads.tenant_id","inbox_threads.id"]),
        ForeignKeyConstraint(["tenant_id","author_id"], ["users.tenant_id","users.id"]),
        CheckConstraint("direction in ('incoming','outgoing','note')", name="ck_im_direction"),
    )
    op.create_index("ix_im_history", "inbox_messages", ["tenant_id","thread_id","id"])
    op.create_table("inbox_templates",
        Column("id", Integer, primary_key=True),
        Column("tenant_id", Integer, ForeignKey("tenants.id"), nullable=False),
        Column("name", String(80), nullable=False),
        Column("channel", String(16), nullable=False),
        Column("body", Text, nullable=False),
        UniqueConstraint("tenant_id","channel","name", name="uq_ipt_name"),
        CheckConstraint("channel in ('whatsapp','email','both')", name="ck_ipt_channel"),
    )


def downgrade():
    op.drop_table("inbox_templates")
    op.drop_table("inbox_messages")
    op.drop_table("inbox_threads")

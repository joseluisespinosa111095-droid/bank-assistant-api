"""Commercial sales in MXN cents, receipts and stable calendar references."""
from alembic import op
import sqlalchemy as sa

revision = "021"
down_revision = "020"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "commerce_sales",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("quote_id", sa.Integer(), nullable=False),
        sa.Column("customer_id", sa.Integer(), nullable=False),
        sa.Column("number", sa.String(32), nullable=False),
        sa.Column("total", sa.BigInteger(), nullable=False),
        sa.Column("deposit", sa.BigInteger(), nullable=False),
        sa.Column("months", sa.Integer(), nullable=False),
        sa.Column("first_due", sa.Date()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "id"),
        sa.UniqueConstraint("tenant_id", "quote_id"),
        sa.UniqueConstraint("tenant_id", "number"),
        sa.ForeignKeyConstraint(["tenant_id", "quote_id"], ["commerce_quotes.tenant_id", "commerce_quotes.id"]),
        sa.ForeignKeyConstraint(["tenant_id", "customer_id"], ["customers.tenant_id", "customers.id"]),
        sa.CheckConstraint("total > 0 AND deposit >= 0 AND deposit <= total"),
        sa.CheckConstraint("(months = 0 AND deposit = total AND first_due IS NULL) OR "
                           "(months BETWEEN 1 AND 120 AND total - deposit >= months AND first_due IS NOT NULL)"),
    )
    op.create_index("ix_sale_customer", "commerce_sales", ["tenant_id", "customer_id"])
    op.create_table(
        "commerce_payments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), nullable=False),
        sa.Column("sale_id", sa.Integer(), nullable=False),
        sa.Column("actor_id", sa.Integer(), nullable=False),
        sa.Column("number", sa.String(32), nullable=False),
        sa.Column("request_key", sa.String(36), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("balance", sa.BigInteger(), nullable=False),
        sa.Column("method", sa.String(20), nullable=False),
        sa.Column("customer_name", sa.String(180), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("tenant_id", "request_key"),
        sa.UniqueConstraint("tenant_id", "number"),
        sa.UniqueConstraint("tenant_id", "sale_id", "balance"),
        sa.ForeignKeyConstraint(["tenant_id", "sale_id"], ["commerce_sales.tenant_id", "commerce_sales.id"]),
        sa.ForeignKeyConstraint(["tenant_id", "actor_id"], ["users.tenant_id", "users.id"]),
        sa.CheckConstraint("amount > 0 AND balance >= 0"),
        sa.CheckConstraint("method IN ('cash','card','transfer','other')"),
    )
    op.add_column("interactions", sa.Column("calendar_ref", sa.String(64)))
    op.create_index("ix_interaction_calendar_ref", "interactions", ["tenant_id", "calendar_ref"])


def downgrade():
    op.drop_index("ix_interaction_calendar_ref", table_name="interactions")
    op.drop_column("interactions", "calendar_ref")
    op.drop_table("commerce_payments")
    op.drop_table("commerce_sales")

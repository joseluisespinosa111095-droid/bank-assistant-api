"""Commercial daily reconciliations and explicit quote expiry."""
from alembic import op
import sqlalchemy as sa

revision = "033"
down_revision = "032"
branch_labels = depends_on = None


def upgrade():
    op.add_column("commerce_quotes", sa.Column("valid_until", sa.Date()))
    op.create_table(
        "commerce_cash_closes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("actor_id", sa.Integer(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("counted", sa.BigInteger(), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id", "actor_id"], ["users.tenant_id", "users.id"]),
        sa.UniqueConstraint("tenant_id", "day", "revision", name="uq_cash_day_revision"),
        sa.CheckConstraint("counted >= 0", name="ck_close_counted"),
    )


def downgrade():
    op.drop_table("commerce_cash_closes")
    op.drop_column("commerce_quotes", "valid_until")

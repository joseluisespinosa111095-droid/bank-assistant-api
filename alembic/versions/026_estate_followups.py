"""Private CRM · estate_followups."""

import sqlalchemy as sa
from alembic import op

revision = "026"
down_revision = "025"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "re_followups",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("opportunity_id", sa.Integer(), nullable=False),
        sa.Column("owner_user_id", sa.Integer(), nullable=False),
        sa.Column("action", sa.String(length=240), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("outcome", sa.String(length=16), nullable=True),
        sa.Column("result", sa.String(length=300), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("outcome IN ('DONE', 'REPLACED', 'CLOSED')"),
        sa.CheckConstraint("(outcome IS NULL) = (resolved_at IS NULL)"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "opportunity_id"],
            ["re_opportunities.tenant_id", "re_opportunities.id"],
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "owner_user_id"],
            ["users.tenant_id", "users.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_estate_due", "re_followups", ["tenant_id", "due_at"], unique=False
    )
    op.create_index(
        "uq_estate_pending",
        "re_followups",
        ["tenant_id", "opportunity_id"],
        unique=True,
        sqlite_where=sa.text("outcome IS NULL"),
        postgresql_where=sa.text("outcome IS NULL"),
    )


def downgrade():
    for table in ("re_followups",):
        if op.get_bind().execute(sa.text(f"SELECT 1 FROM {table} LIMIT 1")).first():
            raise RuntimeError("Cannot remove populated " + table)
    for table in ("re_followups",):
        op.drop_table(table)

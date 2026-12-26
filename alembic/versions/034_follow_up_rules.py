"""Optional commercial reminder preferences for each business."""
import sqlalchemy as sa
from alembic import op

revision = "034"
down_revision = "033"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "commercial_reminders",
        sa.Column("tenant_id", sa.Integer(), sa.ForeignKey("tenants.id"), primary_key=True),
        sa.Column("expiry_days", sa.Integer(), nullable=False),
        sa.Column("visit_days", sa.Integer(), nullable=False),
        sa.Column("return_days", sa.Integer(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
    )


def downgrade():
    op.drop_table("commercial_reminders")

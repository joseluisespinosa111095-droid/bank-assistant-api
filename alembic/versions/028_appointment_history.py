"""Keep the original slot on a resolved meeting, separate from its next reminder."""
from alembic import op
import sqlalchemy as sa

revision = "028"
down_revision = "027"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("interactions", sa.Column("appointment_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_interactions_appointment", "interactions", ["tenant_id", "appointment_at"])


def downgrade():
    op.drop_index("ix_interactions_appointment", table_name="interactions")
    op.drop_column("interactions", "appointment_at")

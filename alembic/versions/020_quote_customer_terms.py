"""Separate customer-facing terms from internal quote notes."""
from alembic import op
import sqlalchemy as sa

revision = "020"
down_revision = "019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Existing free text can contain internal follow-up instructions. Never backfill.
    op.add_column("commerce_quotes", sa.Column("customer_terms", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("commerce_quotes", "customer_terms")

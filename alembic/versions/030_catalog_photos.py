"""Optional private catalog thumbnails. Existing products need no backfill."""
from alembic import op
import sqlalchemy as sa

revision = '030'
down_revision = '029'
branch_labels = depends_on = None


def upgrade():
    op.add_column('commerce_items', sa.Column('photo', sa.LargeBinary(), nullable=True))


def downgrade():
    op.drop_column('commerce_items', 'photo')

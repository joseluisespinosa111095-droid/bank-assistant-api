"""tenant_branding_whitelabel

Revision ID: 019
Revises: 018
Create Date: 2026-12-06

Identidad de Empresa y PDFs Marca Blanca:
- Agrega 3 columnas nullable a `tenants`:
  - `logo_data_url` (Text, Data URL Base64 comprimida, compatible con Render/PostgreSQL)
  - `business_phone` (String(50))
  - `business_address` (String(255))
"""
from alembic import op
import sqlalchemy as sa


revision = "019"
down_revision = "018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("logo_data_url", sa.Text(), nullable=True))
    op.add_column("tenants", sa.Column("business_phone", sa.String(length=50), nullable=True))
    op.add_column("tenants", sa.Column("business_address", sa.String(length=255), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("tenants") as batch_op:
        batch_op.drop_column("business_address")
        batch_op.drop_column("business_phone")
        batch_op.drop_column("logo_data_url")

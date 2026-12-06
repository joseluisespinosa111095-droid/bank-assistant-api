"""commerce_quotes_mvp

Revision ID: 018
Revises: 017
Create Date: 2026-12-06

Modulo NURA COMMERCE — Entrega 1 (Catalogo Ligero + Cotizador WhatsApp):
- Crea `commerce_items`, `commerce_quotes` y `commerce_quote_items` aisladas por
  `tenant_id`, con FKs compuestas hacia `leads(tenant_id, id)` y `customers(tenant_id, id)`,
  cascade delete en `commerce_quote_items.quote_id` y constraints de integridad.
- Habilita `platform_modules.is_assignable = true` para `COMMERCE` (manteniendo
  `FINANCING` en `false`) sin backfill automatico sobre tenants existentes.
"""
from alembic import op
import sqlalchemy as sa


revision = "018"
down_revision = "017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1. Catalogo ligero de productos/servicios por tenant
    op.create_table(
        "commerce_items",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=180), nullable=False),
        sa.Column("item_type", sa.String(length=20), server_default="service", nullable=False),
        sa.Column("unit_price", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_commerce_items"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_commerce_items_tenant_id_id"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            ondelete="RESTRICT",
            name="fk_commerce_items_tenant_id",
        ),
        sa.CheckConstraint("length(trim(name)) >= 1", name="ck_commerce_items_name_non_empty"),
        sa.CheckConstraint("item_type IN ('service', 'product')", name="ck_commerce_items_type_valid"),
        sa.CheckConstraint("unit_price >= 0", name="ck_commerce_items_unit_price_non_negative"),
    )
    op.create_index("ix_commerce_items_id", "commerce_items", ["id"], unique=False)
    op.create_index("ix_commerce_items_tenant_id", "commerce_items", ["tenant_id"], unique=False)
    op.create_index("ix_commerce_items_is_active", "commerce_items", ["is_active"], unique=False)

    # 2. Cotizaciones multi-tenant asociadas a un Prospecto (lead_id) o Cliente (customer_id)
    op.create_table(
        "commerce_quotes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("quote_number", sa.String(length=24), nullable=False),
        sa.Column("lead_id", sa.Integer(), nullable=True),
        sa.Column("customer_id", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=20), server_default="quoted", nullable=False),
        sa.Column("total_amount", sa.Numeric(precision=12, scale=2), server_default="0.00", nullable=False),
        sa.Column("next_action_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("CURRENT_TIMESTAMP"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name="pk_commerce_quotes"),
        sa.UniqueConstraint("tenant_id", "id", name="uq_commerce_quotes_tenant_id_id"),
        sa.UniqueConstraint("tenant_id", "quote_number", name="uq_commerce_quotes_tenant_quote_number"),
        sa.ForeignKeyConstraint(
            ["tenant_id"],
            ["tenants.id"],
            ondelete="RESTRICT",
            name="fk_commerce_quotes_tenant_id",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "lead_id"],
            ["leads.tenant_id", "leads.id"],
            ondelete="RESTRICT",
            name="fk_commerce_quotes_tenant_lead",
        ),
        sa.ForeignKeyConstraint(
            ["tenant_id", "customer_id"],
            ["customers.tenant_id", "customers.id"],
            ondelete="RESTRICT",
            name="fk_commerce_quotes_tenant_customer",
        ),
        sa.CheckConstraint(
            "(lead_id IS NOT NULL AND customer_id IS NULL) OR (lead_id IS NULL AND customer_id IS NOT NULL)",
            name="ck_commerce_quotes_single_contact",
        ),
        sa.CheckConstraint(
            "status IN ('quoted', 'follow_up', 'closed_won', 'closed_lost')",
            name="ck_commerce_quotes_status_valid",
        ),
        sa.CheckConstraint("total_amount >= 0", name="ck_commerce_quotes_total_non_negative"),
        sa.CheckConstraint(
            "status NOT IN ('quoted', 'follow_up') OR next_action_at IS NOT NULL",
            name="ck_commerce_quotes_open_requires_next_action",
        ),
    )
    op.create_index("ix_commerce_quotes_id", "commerce_quotes", ["id"], unique=False)
    op.create_index("ix_commerce_quotes_tenant_id", "commerce_quotes", ["tenant_id"], unique=False)
    op.create_index("ix_commerce_quotes_quote_number", "commerce_quotes", ["quote_number"], unique=False)
    op.create_index("ix_commerce_quotes_lead_id", "commerce_quotes", ["lead_id"], unique=False)
    op.create_index("ix_commerce_quotes_customer_id", "commerce_quotes", ["customer_id"], unique=False)
    op.create_index("ix_commerce_quotes_status", "commerce_quotes", ["status"], unique=False)
    op.create_index("ix_commerce_quotes_next_action_at", "commerce_quotes", ["next_action_at"], unique=False)

    # 3. Partidas / conceptos de cada cotizacion (cascade delete con commerce_quotes)
    op.create_table(
        "commerce_quote_items",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("quote_id", sa.Integer(), nullable=False),
        sa.Column("item_id", sa.Integer(), nullable=True),
        sa.Column("description", sa.String(length=255), nullable=False),
        sa.Column("quantity", sa.Numeric(precision=12, scale=2), server_default="1", nullable=False),
        sa.Column("unit_price", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("subtotal", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_commerce_quote_items"),
        sa.ForeignKeyConstraint(
            ["quote_id"],
            ["commerce_quotes.id"],
            ondelete="CASCADE",
            name="fk_commerce_quote_items_quote_id",
        ),
        sa.ForeignKeyConstraint(
            ["item_id"],
            ["commerce_items.id"],
            ondelete="SET NULL",
            name="fk_commerce_quote_items_item_id",
        ),
        sa.CheckConstraint("length(trim(description)) >= 1", name="ck_commerce_quote_items_desc_non_empty"),
        sa.CheckConstraint("quantity > 0", name="ck_commerce_quote_items_qty_positive"),
        sa.CheckConstraint("unit_price >= 0", name="ck_commerce_quote_items_unit_price_non_negative"),
        sa.CheckConstraint("subtotal >= 0", name="ck_commerce_quote_items_subtotal_non_negative"),
    )
    op.create_index("ix_commerce_quote_items_id", "commerce_quote_items", ["id"], unique=False)
    op.create_index("ix_commerce_quote_items_quote_id", "commerce_quote_items", ["quote_id"], unique=False)
    op.create_index("ix_commerce_quote_items_item_id", "commerce_quote_items", ["item_id"], unique=False)

    # 4. Habilitar COMMERCE como modulo asignable (sin backfill automatico a tenants existentes)
    op.execute("UPDATE platform_modules SET is_assignable = true, is_active = true WHERE code = 'COMMERCE'")


def downgrade() -> None:
    op.execute("UPDATE platform_modules SET is_assignable = false WHERE code = 'COMMERCE'")

    op.drop_index("ix_commerce_quote_items_item_id", table_name="commerce_quote_items")
    op.drop_index("ix_commerce_quote_items_quote_id", table_name="commerce_quote_items")
    op.drop_index("ix_commerce_quote_items_id", table_name="commerce_quote_items")
    op.drop_table("commerce_quote_items")

    op.drop_index("ix_commerce_quotes_next_action_at", table_name="commerce_quotes")
    op.drop_index("ix_commerce_quotes_status", table_name="commerce_quotes")
    op.drop_index("ix_commerce_quotes_customer_id", table_name="commerce_quotes")
    op.drop_index("ix_commerce_quotes_lead_id", table_name="commerce_quotes")
    op.drop_index("ix_commerce_quotes_quote_number", table_name="commerce_quotes")
    op.drop_index("ix_commerce_quotes_tenant_id", table_name="commerce_quotes")
    op.drop_index("ix_commerce_quotes_id", table_name="commerce_quotes")
    op.drop_table("commerce_quotes")

    op.drop_index("ix_commerce_items_is_active", table_name="commerce_items")
    op.drop_index("ix_commerce_items_tenant_id", table_name="commerce_items")
    op.drop_index("ix_commerce_items_id", table_name="commerce_items")
    op.drop_table("commerce_items")

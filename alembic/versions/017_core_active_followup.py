"""core_active_followup

Revision ID: 017
Revises: 016
Create Date: 2026-12-05

Motor transversal "Tu Dia en NURA" (seguimiento activo en CORE):
- Agrega columnas aditivas en `leads`: `next_action_at`, `next_action_note`,
  `last_contact_at` y `cadence_step` (default 0) sin alterar columnas existentes.
- Crea la tabla transversal `follow_up_logs` aislada por `tenant_id` con FK
  compuesta hacia `users(tenant_id, id)` e indice compuesto
  `(tenant_id, entity_type, entity_id, created_at)`.
"""
from alembic import op
import sqlalchemy as sa


revision = "017"
down_revision = "016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("leads", sa.Column("next_action_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("leads", sa.Column("next_action_note", sa.Text(), nullable=True))
    op.add_column("leads", sa.Column("last_contact_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "leads",
        sa.Column("cadence_step", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index("ix_leads_next_action_at", "leads", ["next_action_at"], unique=False)

    op.create_table(
        "follow_up_logs",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("entity_type", sa.String(length=32), nullable=False),
        sa.Column("entity_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.Column("channel", sa.String(length=32), nullable=False, server_default="whatsapp"),
        sa.Column("message_summary", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("CURRENT_TIMESTAMP"),
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(
            ["tenant_id", "user_id"],
            ["users.tenant_id", "users.id"],
            name="fk_follow_up_logs_tenant_user",
            ondelete="RESTRICT",
        ),
        sa.CheckConstraint(
            "entity_type IN ('lead', 'loan', 'broker_case', 'deal')",
            name="ck_follow_up_logs_entity_type_valid",
        ),
        sa.CheckConstraint(
            "length(trim(channel)) >= 1",
            name="ck_follow_up_logs_channel_non_empty",
        ),
        sa.CheckConstraint(
            "length(trim(message_summary)) >= 1",
            name="ck_follow_up_logs_summary_non_empty",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_follow_up_logs_id", "follow_up_logs", ["id"], unique=False)
    op.create_index("ix_follow_up_logs_tenant_id", "follow_up_logs", ["tenant_id"], unique=False)
    op.create_index("ix_follow_up_logs_user_id", "follow_up_logs", ["user_id"], unique=False)
    op.create_index(
        "ix_follow_up_logs_tenant_entity_created",
        "follow_up_logs",
        ["tenant_id", "entity_type", "entity_id", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_follow_up_logs_tenant_entity_created", table_name="follow_up_logs")
    op.drop_index("ix_follow_up_logs_user_id", table_name="follow_up_logs")
    op.drop_index("ix_follow_up_logs_tenant_id", table_name="follow_up_logs")
    op.drop_index("ix_follow_up_logs_id", table_name="follow_up_logs")
    op.drop_table("follow_up_logs")

    op.drop_index("ix_leads_next_action_at", table_name="leads")
    with op.batch_alter_table("leads") as batch_op:
        batch_op.drop_column("cadence_step")
        batch_op.drop_column("last_contact_at")
        batch_op.drop_column("next_action_note")
        batch_op.drop_column("next_action_at")

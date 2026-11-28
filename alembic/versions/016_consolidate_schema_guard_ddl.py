"""consolidate_schema_guard_ddl

Revision ID: 016
Revises: 015
Create Date: 2026-11-28

Consolida en Alembic el DDL de PostgreSQL previamente ejecutado en el arranque
(`core/schema_guard.py`) para que el guard de startup sea 100% de solo lectura:
- Elimina de forma idempotente constraints CHECK heredados de `005` sobre `loans`.
- Actualiza `assert_loan_ledger_integrity(p_loan_id INTEGER)` a la version activa.
"""
from alembic import op

revision = "016"
down_revision = "015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return

    op.execute(
        """
        DO $$
        DECLARE
            r RECORD;
        BEGIN
            FOR r IN
                SELECT conname, pg_get_constraintdef(oid) AS def
                FROM pg_constraint
                WHERE conrelid = 'loans'::regclass AND contype = 'c'
            LOOP
                IF r.def ILIKE '%FLAT_ORIGINAL_PRINCIPAL%'
                   OR r.def ILIKE '%ORIGINAL_PRINCIPAL%'
                   OR r.def ILIKE '%FLOOR_REGULAR_EXACT_FINAL%'
                   OR r.def ILIKE '%monthly_interest_amount_cents%'
                   OR r.def ILIKE '%regular_installment_cents%'
                THEN
                    EXECUTE format('ALTER TABLE loans DROP CONSTRAINT IF EXISTS %I', r.conname);
                END IF;
            END LOOP;
        END $$;
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION assert_loan_ledger_integrity(p_loan_id INTEGER)
        RETURNS VOID LANGUAGE plpgsql AS $fn$
        DECLARE
            v_loan RECORD;
            v_posted_amount BIGINT;
            v_posted_interest BIGINT;
            v_posted_principal BIGINT;
            v_inst_amt_paid BIGINT;
            v_inst_int_paid BIGINT;
            v_inst_prin_paid BIGINT;
            v_inst_rem_total BIGINT;
        BEGIN
            SELECT * INTO v_loan FROM loans WHERE id = p_loan_id;
            IF NOT FOUND OR v_loan.status NOT IN ('ACTIVE', 'PAID_OFF') THEN
                RETURN;
            END IF;

            SELECT
                COALESCE(SUM(amount_cents), 0),
                COALESCE(SUM(interest_applied_cents), 0),
                COALESCE(SUM(principal_applied_cents), 0)
            INTO v_posted_amount, v_posted_interest, v_posted_principal
            FROM loan_payments
            WHERE loan_id = p_loan_id AND status = 'POSTED';

            SELECT
                COALESCE(SUM(amount_paid_cents), 0),
                COALESCE(SUM(interest_paid_cents), 0),
                COALESCE(SUM(principal_paid_cents), 0),
                COALESCE(SUM(remaining_amount_cents), 0)
            INTO v_inst_amt_paid, v_inst_int_paid, v_inst_prin_paid, v_inst_rem_total
            FROM loan_installments
            WHERE loan_id = p_loan_id;

            IF v_loan.amount_paid_cents != v_posted_amount OR v_loan.amount_paid_cents != v_inst_amt_paid THEN
                RAISE EXCEPTION 'Ledger integrity violation on loan %: amount_paid_cents mismatch', p_loan_id;
            END IF;

            IF (v_loan.total_interest_cents - v_loan.remaining_contractual_interest_cents) != v_posted_interest
               OR (v_loan.total_interest_cents - v_loan.remaining_contractual_interest_cents) != v_inst_int_paid THEN
                RAISE EXCEPTION 'Ledger integrity violation on loan %: interest paid mismatch', p_loan_id;
            END IF;

            IF (v_loan.principal_cents - v_loan.unpaid_principal_cents) != v_posted_principal
               OR (v_loan.principal_cents - v_loan.unpaid_principal_cents) != v_inst_prin_paid THEN
                RAISE EXCEPTION 'Ledger integrity violation on loan %: principal paid mismatch', p_loan_id;
            END IF;

            IF v_loan.remaining_contract_total_cents != v_inst_rem_total THEN
                RAISE EXCEPTION 'Ledger integrity violation on loan %: remaining_contract_total_cents mismatch', p_loan_id;
            END IF;

            IF (v_loan.unpaid_principal_cents + v_loan.remaining_contractual_interest_cents) != v_loan.remaining_contract_total_cents THEN
                RAISE EXCEPTION 'Ledger integrity violation on loan %: unpaid principal + remaining interest != remaining total', p_loan_id;
            END IF;

            IF (v_loan.amount_paid_cents + v_loan.remaining_contract_total_cents) != v_loan.total_repayment_cents THEN
                RAISE EXCEPTION 'Ledger integrity violation on loan %: amount_paid + remaining_total != total_repayment', p_loan_id;
            END IF;
        END;
        $fn$;
        """
    )


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return

    # Restaura la definicion previa (migracion 006) de assert_loan_ledger_integrity sin recrear constraints obsoletos.
    op.execute(
        """
        CREATE OR REPLACE FUNCTION assert_loan_ledger_integrity(p_loan_id INTEGER)
        RETURNS VOID AS $$
        DECLARE
            v_loan RECORD;
            v_posted_count INTEGER;
            v_posted_amount BIGINT;
            v_posted_int BIGINT;
            v_posted_prin BIGINT;
            v_inst_paid BIGINT;
            v_inst_int_paid BIGINT;
            v_inst_prin_paid BIGINT;
            v_inst_rem BIGINT;
        BEGIN
            SELECT * INTO v_loan FROM loans WHERE id = p_loan_id;
            IF NOT FOUND THEN
                RETURN;
            END IF;

            SELECT COUNT(*),
                   COALESCE(SUM(amount_cents), 0),
                   COALESCE(SUM(interest_applied_cents), 0),
                   COALESCE(SUM(principal_applied_cents), 0)
              INTO v_posted_count, v_posted_amount, v_posted_int, v_posted_prin
              FROM loan_payments
             WHERE loan_id = p_loan_id AND status = 'POSTED';

            SELECT COALESCE(SUM(amount_paid_cents), 0),
                   COALESCE(SUM(interest_paid_cents), 0),
                   COALESCE(SUM(principal_paid_cents), 0),
                   COALESCE(SUM(remaining_amount_cents), 0)
              INTO v_inst_paid, v_inst_int_paid, v_inst_prin_paid, v_inst_rem
              FROM loan_installments
             WHERE loan_id = p_loan_id;

            IF v_loan.status IN ('DRAFT', 'APPROVED', 'CANCELLED') THEN
                IF v_posted_count != 0 OR v_inst_paid != 0 OR v_inst_int_paid != 0 OR v_inst_prin_paid != 0 THEN
                    RAISE EXCEPTION 'Ledger integrity violation: non-active loan % in status % cannot have posted payments or paid installments.', p_loan_id, v_loan.status;
                END IF;
            ELSIF v_loan.status IN ('ACTIVE', 'PAID_OFF', 'DEFAULTED') THEN
                IF v_loan.amount_paid_cents != v_posted_amount OR v_loan.amount_paid_cents != v_inst_paid THEN
                    RAISE EXCEPTION 'Ledger integrity violation on loan %: loan.amount_paid_cents (%) != posted_payments (%) or installments_paid (%).',
                        p_loan_id, v_loan.amount_paid_cents, v_posted_amount, v_inst_paid;
                END IF;

                IF (v_loan.principal_cents - v_loan.unpaid_principal_cents) != v_posted_prin
                   OR (v_loan.principal_cents - v_loan.unpaid_principal_cents) != v_inst_prin_paid THEN
                    RAISE EXCEPTION 'Ledger integrity violation on loan %: principal paid mismatch across loan, payments, and installments.', p_loan_id;
                END IF;

                IF (v_loan.total_interest_cents - v_loan.remaining_contractual_interest_cents) != v_posted_int
                   OR (v_loan.total_interest_cents - v_loan.remaining_contractual_interest_cents) != v_inst_int_paid THEN
                    RAISE EXCEPTION 'Ledger integrity violation on loan %: interest paid mismatch across loan, payments, and installments.', p_loan_id;
                END IF;

                IF v_loan.remaining_contract_total_cents != v_inst_rem THEN
                    RAISE EXCEPTION 'Ledger integrity violation on loan %: loan.remaining_contract_total_cents (%) != installments remaining (%).',
                        p_loan_id, v_loan.remaining_contract_total_cents, v_inst_rem;
                END IF;
            END IF;
        END;
        $$ LANGUAGE plpgsql;
        """
    )

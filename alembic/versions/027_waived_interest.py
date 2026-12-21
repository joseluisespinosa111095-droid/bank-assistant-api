"""Account for early payoff without mutating the contractual schedule."""
import sqlalchemy as sa
from alembic import op

revision = "027"
down_revision = "026"
branch_labels = depends_on = None

# Preserve the existing trigger definitions and their immutability checks.
# Refuse to proceed on a different function body rather than silently skipping a guard.
_PATCHES = {
    "enforce_loans_immutability()": [
        ("NEW.amount_paid_cents != OLD.total_repayment_cents",
         "NEW.amount_paid_cents + NEW.waived_interest_cents != OLD.total_repayment_cents"),
    ],
    "enforce_loan_installments_immutability()": [
        ("NEW.amount_paid_cents + NEW.remaining_amount_cents != OLD.scheduled_payment_cents",
         "NEW.amount_paid_cents + NEW.waived_interest_cents + NEW.remaining_amount_cents != OLD.scheduled_payment_cents"),
    ],
    "enforce_loan_payments_immutability()": [
        ("OR NEW.payment_number IS DISTINCT FROM OLD.payment_number",
         "OR NEW.rebate_detail_json IS DISTINCT FROM OLD.rebate_detail_json OR NEW.payment_number IS DISTINCT FROM OLD.payment_number"),
    ],
    "assert_loan_ledger_integrity(integer)": [
        ("v_loan.total_interest_cents - v_loan.remaining_contractual_interest_cents",
         "v_loan.total_interest_cents - v_loan.waived_interest_cents - v_loan.remaining_contractual_interest_cents"),
        ("v_loan.amount_paid_cents + v_loan.remaining_contract_total_cents",
         "v_loan.amount_paid_cents + v_loan.waived_interest_cents + v_loan.remaining_contract_total_cents"),
        ("IF v_loan.amount_paid_cents != v_posted_amount", """IF v_loan.waived_interest_cents != (
                SELECT COALESCE(SUM(waived_interest_cents),0) FROM loan_installments
                WHERE loan_id = p_loan_id AND tenant_id = v_loan.tenant_id
            ) THEN
                RAISE EXCEPTION 'Waived interest mismatch';
            END IF;
            IF v_loan.waived_interest_cents > 0 AND NOT EXISTS (
                SELECT 1 FROM loan_payments p
                WHERE p.loan_id = p_loan_id AND p.tenant_id = v_loan.tenant_id
                  AND p.status = 'POSTED'
                  AND p.rebate_detail_json::jsonb = jsonb_build_object('v', 1,
                      'rebated_installments', (
                          SELECT jsonb_object_agg(i.id, i.waived_interest_cents)
                          FROM loan_installments i WHERE i.loan_id = p_loan_id
                          AND i.tenant_id = v_loan.tenant_id AND i.waived_interest_cents > 0
                      ))
            ) THEN
                RAISE EXCEPTION 'Missing matching early payoff detail';
            END IF;
            IF v_loan.amount_paid_cents != v_posted_amount"""),
    ],
}


def _postgres(up):
    db = op.get_bind()
    for signature, patches in _PATCHES.items():
        ddl = db.scalar(sa.text("SELECT pg_get_functiondef(CAST(:fn AS regprocedure))"), {"fn": signature})
        for old, new in patches:
            source, target = (old, new) if up else (new, old)
            if source not in ddl:
                raise RuntimeError(f"Unexpected trigger definition: {signature}")
            ddl = ddl.replace(source, target)
        db.exec_driver_sql(ddl, execution_options={"no_parameters": True})


def _balances(up):
    waiver = " + waived_interest_cents" if up else ""
    with op.batch_alter_table("loans") as batch:
        batch.drop_constraint("ck_loans_stage_balance_invariants", type_="check")
        batch.create_check_constraint("ck_loans_stage_balance_invariants", f"""
            (status IN ('DRAFT','APPROVED','CANCELLED') AND unpaid_principal_cents = 0
              AND remaining_contractual_interest_cents = 0 AND remaining_contract_total_cents = 0
              AND amount_paid_cents = 0)
            OR (status = 'ACTIVE' AND unpaid_principal_cents BETWEEN 0 AND principal_cents
              AND remaining_contractual_interest_cents BETWEEN 0 AND total_interest_cents
              AND remaining_contract_total_cents > 0 AND remaining_contract_total_cents <= total_repayment_cents
              AND amount_paid_cents >= 0 AND amount_paid_cents < total_repayment_cents
              AND amount_paid_cents + remaining_contract_total_cents = total_repayment_cents)
            OR (status = 'PAID_OFF' AND unpaid_principal_cents = 0
              AND remaining_contractual_interest_cents = 0 AND remaining_contract_total_cents = 0
              AND amount_paid_cents{waiver} = total_repayment_cents)
            OR (status = 'DEFAULTED' AND remaining_contract_total_cents > 0
              AND amount_paid_cents + remaining_contract_total_cents = total_repayment_cents)
        """)
        if up:
            batch.create_check_constraint("ck_loan_waiver",
                "waived_interest_cents BETWEEN 0 AND total_interest_cents AND (waived_interest_cents = 0 OR status = 'PAID_OFF')")
        else:
            batch.drop_constraint("ck_loan_waiver", type_="check")
            batch.drop_column("waived_interest_cents")
    with op.batch_alter_table("loan_installments") as batch:
        batch.drop_constraint("ck_inst_remaining_balance", type_="check")
        batch.create_check_constraint("ck_inst_remaining_balance",
            f"amount_paid_cents{waiver} + remaining_amount_cents = scheduled_payment_cents")
        if up:
            batch.create_check_constraint("ck_inst_waiver",
                "waived_interest_cents BETWEEN 0 AND interest_due_cents - interest_paid_cents "
                "AND (waived_interest_cents = 0 OR remaining_amount_cents = 0)")
        else:
            batch.drop_constraint("ck_inst_waiver", type_="check")
            batch.drop_column("waived_interest_cents")


def upgrade():
    db = op.get_bind()
    if db.scalar(sa.text("SELECT 1 FROM loan_payments WHERE status='POSTED' AND rebate_detail_json IS NOT NULL LIMIT 1")):
        raise RuntimeError("Reconcile legacy posted rebates before upgrading. No contract rewrite is automatic.")
    for table in ("loans", "loan_installments"):
        op.add_column(table, sa.Column("waived_interest_cents", sa.BigInteger(), nullable=False, server_default="0"))
    _balances(True)
    if db.dialect.name == "postgresql":
        _postgres(True)


def downgrade():
    db = op.get_bind()
    if db.scalar(sa.text("SELECT 1 FROM loans WHERE waived_interest_cents <> 0 LIMIT 1")):
        raise RuntimeError("Cannot drop active waived interest.")
    if db.dialect.name == "postgresql":
        _postgres(False)
    _balances(False)

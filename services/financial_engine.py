import calendar
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from core.utils import generate_next_payment_number, parse_rebate_detail
from models import (
    LoanInstallmentModel,
    LoanModel,
    LoanPaymentAllocationModel,
    LoanPaymentModel,
)


# --- AUTHORITATIVE FINANCIAL ENGINE (FLAT & DECLINING BALANCE) ---
VALID_PAYMENT_FREQUENCIES = {"weekly", "biweekly", "monthly"}


class LoanFinancialEngine:
    @staticmethod
    def add_days_iso(iso_date_str: str, days_to_add: int) -> str:
        parts = [int(p) for p in iso_date_str.split("-")]
        dt = date(parts[0], parts[1], parts[2]) + timedelta(days=days_to_add)
        return dt.isoformat()

    @staticmethod
    def add_months_iso(iso_date_str: str, months_to_add: int) -> str:
        parts = [int(p) for p in iso_date_str.split("-")]
        year, month, day = parts[0], parts[1], parts[2]
        total_months = (year * 12 + (month - 1)) + int(months_to_add)
        target_year = total_months // 12
        target_month = (total_months % 12) + 1
        last_day = calendar.monthrange(target_year, target_month)[1]
        return date(target_year, target_month, min(day, last_day)).isoformat()

    @staticmethod
    def normalize_payment_frequency(payment_frequency: Optional[str]) -> str:
        freq = (payment_frequency or "weekly").strip().lower()
        if freq not in VALID_PAYMENT_FREQUENCIES:
            raise ValueError("Invalid payment_frequency. Allowed: weekly, biweekly, monthly.")
        return freq

    @staticmethod
    def months_to_installments(months: int, payment_frequency: str = "weekly") -> int:
        freq = LoanFinancialEngine.normalize_payment_frequency(payment_frequency)
        m = max(1, int(months))
        if freq == "monthly":
            return m
        if freq == "biweekly":
            return m * 2
        if m <= 4:
            return m * 4
        return min(104, round((m * 52) / 12))

    @staticmethod
    def default_first_payment_date_iso(start_date_iso: str, payment_frequency: str = "weekly") -> str:
        freq = LoanFinancialEngine.normalize_payment_frequency(payment_frequency)
        if freq == "monthly":
            return LoanFinancialEngine.add_months_iso(start_date_iso, 1)
        if freq == "biweekly":
            return LoanFinancialEngine.add_days_iso(start_date_iso, 15)
        return LoanFinancialEngine.add_days_iso(start_date_iso, 7)

    @staticmethod
    def calculate_flat_schedule(
        principal_pesos: float,
        monthly_rate_percent: float,
        assumed_interest_months: int,
        term_weeks: Optional[int] = None,
        first_payment_date_iso: Optional[str] = None,
        interest_calculation_method: str = "FLAT_ORIGINAL_PRINCIPAL",
        payment_frequency: str = "weekly",
    ) -> dict:
        import math
        freq = LoanFinancialEngine.normalize_payment_frequency(payment_frequency)
        principal_cents = max(0, int(round(Decimal(str(principal_pesos)) * Decimal("100"))))
        rate_bps = max(0, int(round(Decimal(str(monthly_rate_percent)) * Decimal("100"))))
        months_count = max(1, int(assumed_interest_months))
        installments_count = (
            max(1, int(term_weeks))
            if term_weeks is not None
            else LoanFinancialEngine.months_to_installments(months_count, freq)
        )
        if not first_payment_date_iso:
            first_payment_date_iso = LoanFinancialEngine.default_first_payment_date_iso(
                date.today().isoformat(), freq
            )
        method = (interest_calculation_method or "FLAT_ORIGINAL_PRINCIPAL").strip().upper()

        def _due_date_iso(step_idx: int) -> str:
            if freq == "monthly":
                return LoanFinancialEngine.add_months_iso(first_payment_date_iso, step_idx)
            if freq == "biweekly":
                return LoanFinancialEngine.add_days_iso(first_payment_date_iso, step_idx * 15)
            return LoanFinancialEngine.add_days_iso(first_payment_date_iso, step_idx * 7)

        monthly_interest_cents = int(
            ((Decimal(principal_cents) * Decimal(rate_bps)) / Decimal("10000")).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP
            )
        )

        schedule = []
        remaining_principal_cents = principal_cents
        accumulated_principal_cents = 0
        accumulated_interest_cents = 0

        if method == "DECLINING_BALANCE":
            if rate_bps == 0 or principal_cents == 0:
                periodic_rate = 0.0
                regular_payment_cents = principal_cents // installments_count
            else:
                if freq == "monthly":
                    periodic_rate = rate_bps / 10000.0
                elif freq == "biweekly":
                    periodic_rate = rate_bps / 20000.0
                else:
                    periodic_rate = (rate_bps * 12.0) / (10000.0 * 52.0)
                factor = (1.0 + periodic_rate) ** installments_count
                raw_pmt = principal_cents * (periodic_rate * factor) / (factor - 1.0)
                regular_payment_cents = int(math.floor(raw_pmt + 0.5))

            for i in range(1, installments_count + 1):
                is_final = (i == installments_count)
                due_date_str = _due_date_iso(i - 1)
                due_date_obj = date.fromisoformat(due_date_str)
                beginning_principal_cents = remaining_principal_cents

                interest_component_cents = (
                    int(math.floor(beginning_principal_cents * periodic_rate + 0.5))
                    if rate_bps > 0 and principal_cents > 0 else 0
                )
                if is_final:
                    principal_component_cents = remaining_principal_cents
                else:
                    principal_component_cents = max(
                        0,
                        min(remaining_principal_cents, regular_payment_cents - interest_component_cents)
                    )

                scheduled_payment_cents = principal_component_cents + interest_component_cents
                ending_principal_cents = beginning_principal_cents - principal_component_cents

                accumulated_principal_cents += principal_component_cents
                accumulated_interest_cents += interest_component_cents
                remaining_principal_cents = ending_principal_cents

                schedule.append({
                    "installment_number": i,
                    "due_date": due_date_obj,
                    "beginning_principal_cents": beginning_principal_cents,
                    "principal_due_cents": principal_component_cents,
                    "interest_due_cents": interest_component_cents,
                    "scheduled_payment_cents": scheduled_payment_cents,
                    "ending_principal_cents": ending_principal_cents
                })

            total_interest_cents = accumulated_interest_cents
            total_repayment_cents = principal_cents + total_interest_cents
            monthly_interest_cents = int(math.floor((total_interest_cents / months_count) + 0.5))
        else:
            total_interest_cents = monthly_interest_cents * months_count
            total_repayment_cents = principal_cents + total_interest_cents
            regular_principal_cents = principal_cents // installments_count
            regular_interest_cents = total_interest_cents // installments_count

            for i in range(1, installments_count + 1):
                is_final = (i == installments_count)
                due_date_str = _due_date_iso(i - 1)
                due_date_obj = date.fromisoformat(due_date_str)
                beginning_principal_cents = remaining_principal_cents

                principal_component_cents = (
                    (principal_cents - accumulated_principal_cents) if is_final else regular_principal_cents
                )
                interest_component_cents = (
                    (total_interest_cents - accumulated_interest_cents) if is_final else regular_interest_cents
                )
                scheduled_payment_cents = principal_component_cents + interest_component_cents
                ending_principal_cents = beginning_principal_cents - principal_component_cents

                accumulated_principal_cents += principal_component_cents
                accumulated_interest_cents += interest_component_cents
                remaining_principal_cents = ending_principal_cents

                schedule.append({
                    "installment_number": i,
                    "due_date": due_date_obj,
                    "beginning_principal_cents": beginning_principal_cents,
                    "principal_due_cents": principal_component_cents,
                    "interest_due_cents": interest_component_cents,
                    "scheduled_payment_cents": scheduled_payment_cents,
                    "ending_principal_cents": ending_principal_cents
                })

        return {
            "interest_calculation_method": method,
            "payment_frequency": freq,
            "principal_cents": principal_cents,
            "monthly_rate_percent": float(monthly_rate_percent),
            "monthly_interest_rate_bps": rate_bps,
            "monthly_interest_amount_cents": monthly_interest_cents,
            "months_count": months_count,
            "installments_count": installments_count,
            "total_interest_cents": total_interest_cents,
            "total_repayment_cents": total_repayment_cents,
            "regular_installment_cents": schedule[0]["scheduled_payment_cents"],
            "final_installment_cents": schedule[-1]["scheduled_payment_cents"],
            "first_payment_date": date.fromisoformat(first_payment_date_iso),
            "maturity_date": schedule[-1]["due_date"],
            "schedule": schedule
        }


class LoanPaymentEngine:
    @staticmethod
    def _verify_ledger_integrity_python(loan: LoanModel, db: Session):
        # Allocation only loads open rows. Reconcile against the entire schedule.
        installments = db.query(LoanInstallmentModel).filter(
            LoanInstallmentModel.tenant_id == loan.tenant_id,
            LoanInstallmentModel.loan_id == loan.id
        ).all()

        posted_payments = db.query(LoanPaymentModel).filter(
            LoanPaymentModel.tenant_id == loan.tenant_id,
            LoanPaymentModel.loan_id == loan.id,
            LoanPaymentModel.status == 'POSTED'
        ).all()

        posted_amt = sum(p.amount_cents for p in posted_payments)
        inst_amt = sum(i.amount_paid_cents for i in installments)
        if loan.amount_paid_cents != posted_amt or loan.amount_paid_cents != inst_amt:
            raise RuntimeError(f"Python Ledger Violation: amount_paid_cents mismatch. Loan={loan.amount_paid_cents}, Posted={posted_amt}, Inst={inst_amt}")

        posted_int = sum(p.interest_applied_cents for p in posted_payments)
        inst_int = sum(i.interest_paid_cents for i in installments)
        if (loan.total_interest_cents - loan.waived_interest_cents - loan.remaining_contractual_interest_cents) != posted_int or posted_int != inst_int:
            raise RuntimeError("Python Ledger Violation: interest_paid mismatch.")

        posted_prin = sum(p.principal_applied_cents for p in posted_payments)
        inst_prin = sum(i.principal_paid_cents for i in installments)
        if (loan.principal_cents - loan.unpaid_principal_cents) != posted_prin or posted_prin != inst_prin:
            raise RuntimeError("Python Ledger Violation: principal_paid mismatch.")

        if loan.waived_interest_cents != sum(i.waived_interest_cents for i in installments):
            raise RuntimeError("Waived interest mismatch.")
        rem_total = sum(i.remaining_amount_cents for i in installments)
        if loan.remaining_contract_total_cents != rem_total:
            raise RuntimeError("Python Ledger Violation: remaining_contract_total_cents mismatch.")

    @staticmethod
    def execute_waterfall_allocation(db: Session, loan: LoanModel, installments: List[LoanInstallmentModel], amount_cents: int, payment_method: str, payment_reference: str, paid_at_dt: datetime, notes: str, user_id: int, idempotency_key: str, payload_hash: str, rebate_detail_json: Optional[str] = None) -> dict:
        if amount_cents <= 0 or amount_cents > loan.remaining_contract_total_cents:
            raise ValueError("Payment amount must be > 0 and cannot exceed the remaining contract total.")

        payment_number = generate_next_payment_number(db, loan.tenant_id)
        max_seq = db.query(func.max(LoanPaymentModel.loan_payment_seq)).filter(
            LoanPaymentModel.tenant_id == loan.tenant_id,
            LoanPaymentModel.loan_id == loan.id
        ).scalar()
        next_seq = (max_seq or 0) + 1

        prev_loan_status = loan.status
        prev_unpaid_principal = int(loan.unpaid_principal_cents)
        prev_remaining_interest = int(loan.remaining_contractual_interest_cents)
        prev_remaining_total = int(loan.remaining_contract_total_cents)
        prev_amount_paid = int(loan.amount_paid_cents)

        waivers = parse_rebate_detail(rebate_detail_json)
        waived_total = sum(waivers.values())
        if waivers and amount_cents + waived_total != prev_remaining_total:
            raise ValueError("A rebate requires full settlement.")
        remaining_to_allocate = int(amount_cents)
        interest_applied = 0
        principal_applied = 0
        pending_allocations = []

        for inst in installments:
            if remaining_to_allocate <= 0:
                break
            if inst.remaining_amount_cents <= 0:
                continue

            prev_prin_paid = int(inst.principal_paid_cents)
            prev_int_paid = int(inst.interest_paid_cents)
            prev_amt_paid = int(inst.amount_paid_cents)
            prev_rem_amt = int(inst.remaining_amount_cents)
            prev_paid_at = inst.paid_at

            waived = waivers.get(inst.id, 0)
            int_pending = int(inst.interest_due_cents) - prev_int_paid - waived
            if int_pending < 0:
                raise ValueError("Rebate exceeds outstanding interest.")
            int_alloc = min(remaining_to_allocate, int_pending)
            if int_alloc > 0:
                inst.interest_paid_cents = prev_int_paid + int_alloc
                remaining_to_allocate -= int_alloc
                interest_applied += int_alloc

            prin_pending = max(0, int(inst.principal_due_cents) - prev_prin_paid)
            prin_alloc = min(remaining_to_allocate, prin_pending)
            if prin_alloc > 0:
                inst.principal_paid_cents = prev_prin_paid + prin_alloc
                remaining_to_allocate -= prin_alloc
                principal_applied += prin_alloc

            total_alloc = int_alloc + prin_alloc
            if total_alloc > 0:
                inst.amount_paid_cents = prev_amt_paid + total_alloc
                inst.waived_interest_cents = waived
                inst.remaining_amount_cents = int(inst.scheduled_payment_cents) - inst.amount_paid_cents - waived
                if inst.remaining_amount_cents == 0:
                    inst.paid_at = paid_at_dt

                pending_allocations.append({
                    "installment_id": inst.id,
                    "installment_number": inst.installment_number,
                    "interest_allocated_cents": int_alloc,
                    "principal_allocated_cents": prin_alloc,
                    "total_allocated_cents": total_alloc,
                    "prev_principal_paid_cents": prev_prin_paid,
                    "prev_interest_paid_cents": prev_int_paid,
                    "prev_amount_paid_cents": prev_amt_paid,
                    "prev_remaining_amount_cents": prev_rem_amt,
                    "prev_paid_at": prev_paid_at
                })

        if remaining_to_allocate != 0 or (interest_applied + principal_applied) != amount_cents:
            raise RuntimeError("Waterfall allocation mismatch: unable to allocate exact payment amount across installments.")

        payment = LoanPaymentModel(
            tenant_id=loan.tenant_id,
            payment_number=payment_number,
            loan_id=loan.id,
            customer_id=loan.customer_id,
            loan_payment_seq=next_seq,
            idempotency_key=idempotency_key,
            request_payload_hash=payload_hash,
            status="POSTED",
            currency="MXN",
            amount_cents=int(amount_cents),
            interest_applied_cents=int(interest_applied),
            principal_applied_cents=int(principal_applied),
            prev_loan_status=prev_loan_status,
            prev_unpaid_principal_cents=prev_unpaid_principal,
            prev_remaining_interest_cents=prev_remaining_interest,
            prev_remaining_total_cents=prev_remaining_total,
            prev_amount_paid_cents=prev_amount_paid,
            payment_method=payment_method,
            payment_reference=payment_reference,
            paid_at=paid_at_dt,
            notes=notes,
            rebate_detail_json=rebate_detail_json,
            recorded_by_user_id=user_id
        )
        db.add(payment)
        db.flush()

        for alloc_data in pending_allocations:
            db.add(LoanPaymentAllocationModel(
                tenant_id=loan.tenant_id,
                payment_id=payment.id,
                loan_id=loan.id,
                **alloc_data
            ))

        loan.unpaid_principal_cents = prev_unpaid_principal - principal_applied
        loan.waived_interest_cents = waived_total
        loan.remaining_contractual_interest_cents = prev_remaining_interest - interest_applied - waived_total
        loan.remaining_contract_total_cents = prev_remaining_total - int(amount_cents) - waived_total
        loan.amount_paid_cents = prev_amount_paid + int(amount_cents)

        if loan.remaining_contract_total_cents == 0:
            loan.status = "PAID_OFF"
        loan.updated_at = datetime.now(timezone.utc)

        db.flush()
        if db.bind and db.bind.dialect.name == "sqlite":
            LoanPaymentEngine._verify_ledger_integrity_python(loan, db)

        return {"payment": payment, "allocations_count": len(pending_allocations)}

    @staticmethod
    def execute_reversal_restoration(db: Session, loan: LoanModel, payment: LoanPaymentModel, reason: str, user_id: int):
        now_utc = datetime.now(timezone.utc)

        restored_waivers = {}
        for alloc in payment.allocations:
            inst = db.query(LoanInstallmentModel).filter(
                LoanInstallmentModel.tenant_id == loan.tenant_id,
                LoanInstallmentModel.loan_id == loan.id,
                LoanInstallmentModel.id == alloc.installment_id
            ).with_for_update().first()
            if not inst:
                raise ValueError(f"Data corruption: Installment {alloc.installment_id} not found.")

            if inst.waived_interest_cents:
                restored_waivers[inst.id] = inst.waived_interest_cents
                inst.waived_interest_cents = 0
            inst.principal_paid_cents = alloc.prev_principal_paid_cents
            inst.interest_paid_cents = alloc.prev_interest_paid_cents
            inst.amount_paid_cents = alloc.prev_amount_paid_cents
            inst.remaining_amount_cents = alloc.prev_remaining_amount_cents
            inst.paid_at = alloc.prev_paid_at

        if sum(restored_waivers.values()) != loan.waived_interest_cents:
            raise ValueError("Incomplete rebate restoration.")
        loan.waived_interest_cents = 0
        payment.status = "REVERSED"
        payment.reversed_by_user_id = user_id
        payment.reversed_at = now_utc
        payment.reversal_reason = reason

        loan.status = payment.prev_loan_status
        loan.unpaid_principal_cents = payment.prev_unpaid_principal_cents
        loan.remaining_contractual_interest_cents = payment.prev_remaining_interest_cents
        loan.remaining_contract_total_cents = payment.prev_remaining_total_cents
        loan.amount_paid_cents = payment.prev_amount_paid_cents

        db.flush()

        if db.bind and db.bind.dialect.name == "sqlite":
            LoanPaymentEngine._verify_ledger_integrity_python(loan, db)

        return restored_waivers

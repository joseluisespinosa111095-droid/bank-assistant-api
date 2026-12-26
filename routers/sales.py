from datetime import date, datetime, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, AwareDatetime
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from core.utils import get_crm_timezone
from dependencies.auth import require_module, require_roles, verify_csrf
from dependencies.db import get_db
from models import CommercePayment, CommerceSale, CommerceQuoteModel, CustomerModel, InteractionModel, UserModel
from routers.leads import _check_calendar_slot
from services.audit import record_audit_event
from services.modules import is_module_enabled
from services.commerce import _as_utc
from models import LoanModel, LoanPaymentModel, BrokerCaseModel
from services.commerce import get_commerce_quote, CommerceNotFoundError
from services.sales import SaleError, direct_sale, collect, get_record, history, list_sales, local_day, register_sale
from services.sales_pdf import quote_pdf, receipt_pdf

router = APIRouter(prefix="/api/commerce", dependencies=[Depends(require_module("COMMERCE"))])
read = require_roles("OWNER_ADMIN", "CREDIT_ADVISOR", "OPERATIONS_OFFICER", "SALES_AGENT")
cashier = require_roles("OWNER_ADMIN", "CREDIT_ADVISOR", "OPERATIONS_OFFICER")


class PaymentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: UUID
    amount: int = Field(ge=0, le=999999999999, strict=True)
    method: Literal["cash", "transfer", "card", "other"]


class SaleInput(PaymentInput):
    expected_total: int = Field(gt=0, strict=True)
    customer_id: int = Field(gt=0, strict=True)
    months: int = Field(ge=0, le=120, strict=True)
    first_due: date | None = None


class DirectLine(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    description: str = Field(min_length=1, max_length=255)
    item_id: int | None = Field(default=None, gt=0, strict=True)
    quantity100: int = Field(gt=0, le=999999999999, strict=True)
    price: int = Field(ge=0, le=999999999999, strict=True)
    discount: int = Field(default=0, ge=0, le=999999999999, strict=True)


class DirectSale(SaleInput):
    customer_id: int | None = Field(gt=0, strict=True)
    lines: list[DirectLine] = Field(min_length=1, max_length=100)


class Abono(PaymentInput):
    expected_balance: int = Field(gt=0, strict=True)


class Appointment(BaseModel):
    at: AwareDatetime


def write(db, user, operation, row_id, payload):
    try:
        sale_id = operation(db, user, row_id, payload)
        data = list_sales(db, user.tenant_id, sale_id=sale_id)[0]
        db.commit()
        return data
    except SaleError as exc:
        db.rollback()
        raise HTTPException(exc.status, str(exc)) from exc
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Operación en conflicto. Revisa la venta antes de repetir el cobro.") from exc


@router.post("/quotes/{quote_id}/sale", dependencies=[Depends(verify_csrf)])
def create(quote_id: int, payload: SaleInput, user: UserModel = Depends(cashier), db: Session = Depends(get_db)):
    return write(db, user, register_sale, quote_id, payload)


@router.post("/sales/{sale_id}/payments", dependencies=[Depends(verify_csrf)])
def pay(sale_id: int, payload: Abono, user: UserModel = Depends(cashier), db: Session = Depends(get_db)):
    return write(db, user, collect, sale_id, payload)


@router.post("/sales", dependencies=[Depends(verify_csrf)])
def direct(payload: DirectSale, user: UserModel = Depends(cashier), db: Session = Depends(get_db)):
    return write(db, user, direct_sale, None, payload)


@router.get("/sales")
def sales(user: UserModel = Depends(read), db: Session = Depends(get_db),
          customer_id: int | None = None, sale_id: int | None = None,
          period: Literal["today", "month"] | None = None, view: Literal["sales", "receipts"] = "sales"):
    if period:
        from services.sales import period_entries
        now = datetime.now(get_crm_timezone())
        return {"items": period_entries(db, user.tenant_id, period, view, now, customer_id, sale_id),
                "today": now.date()}
    if view == "receipts":
        raise HTTPException(422, "Selecciona un periodo.")
    return {"items": list_sales(db, user.tenant_id, customer_id=customer_id, sale_id=sale_id),
            "today": local_day()}


@router.get("/customers/{customer_id}/history")
def timeline(customer_id: int, user: UserModel = Depends(read), db: Session = Depends(get_db)):
    try:
        tenant = user.tenant_id
        data = history(db, tenant, customer_id)
        events = data['events']
        if is_module_enabled(db, tenant, "LENDING"):
            for loan in db.query(LoanModel).filter_by(tenant_id=tenant, customer_id=customer_id):
                events.append(dict(at=_as_utc(loan.created_at).isoformat(), title=loan.loan_number,
                                   detail=loan.product_name + " · " + loan.status, amount=loan.principal_cents))
            for payment in db.query(LoanPaymentModel).filter_by(tenant_id=tenant, customer_id=customer_id):
                events.append(dict(at=_as_utc(payment.paid_at).isoformat(), title=payment.payment_number,
                                   detail=payment.status, amount=payment.amount_cents))
                if payment.reversed_at:
                    events.append(dict(at=_as_utc(payment.reversed_at).isoformat(), title="Reversión",
                                       detail=payment.payment_number, amount=-payment.amount_cents))
        if is_module_enabled(db, tenant, "BROKER"):
            for case in db.query(BrokerCaseModel).filter_by(tenant_id=tenant, customer_id=customer_id):
                events.append(dict(at=_as_utc(case.created_at).isoformat(), title=case.case_number,
                                   detail=case.product_type + " · " + case.status))
        events.sort(key=lambda e: e["at"], reverse=True)
        return data
    except SaleError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


@router.post("/sales/{sale_id}/installments/{number}/appointment", dependencies=[Depends(verify_csrf)])
def appointment(sale_id: int, number: int, data: Appointment,
                user: UserModel = Depends(read), db: Session = Depends(get_db)):
    tenant = user.tenant_id
    try:
        sale = get_record(db, CommerceSale, tenant, sale_id, lock=True)
        customer = get_record(db, CustomerModel, tenant, sale.customer_id, lock=True)
    except SaleError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    if not 1 <= number <= sale.months or customer.status != "ACTIVE":
        raise HTTPException(409, "Revisa la mensualidad y el cliente.")
    row = list_sales(db, tenant, sale_id=sale.id)[0]['schedule'][number-1]
    if row['appointment']:
        raise HTTPException(409, "Ya tiene cita. Puedes reprogramarla desde Agenda.")
    if not row['pending']:
        raise HTTPException(409, "La mensualidad ya está cubierta.")
    when = data.at.astimezone(timezone.utc)
    if when <= datetime.now(timezone.utc):
        raise HTTPException(422, "Elige una fecha y hora futuras.")
    _check_calendar_slot(db, tenant, when, customer=customer, warn=True)
    ref = f"{sale.number}/{number}"
    event = InteractionModel(tenant_id=tenant, customer_id=customer.id, created_by_user_id=user.id,
        interaction_type="MEETING", direction="OUTBOUND", visibility="INTERNAL",
        outcome="FOLLOW_UP_REQUIRED", content=f"Mensualidad {number} · {sale.number}",
        next_follow_up_at=when, next_follow_up_type="MEETING", calendar_ref=ref)
    db.add(event)
    db.flush()
    record_audit_event(db, "CALENDAR_ACTIVITY_SCHEDULED", "customer", "SUCCESS", actor=user,
        resource_id=customer.customer_number, details={"reference":ref,"interaction_id":event.id,
        "scheduled_at":when.astimezone(get_crm_timezone()).isoformat()}, commit=False)
    data = list_sales(db, tenant, sale_id=sale.id)[0]
    db.commit()
    return data


def pdf_response(data, number):
    return Response(data, media_type="application/pdf", headers={
        "Content-Disposition": f'attachment; filename="{number}.pdf"', "Cache-Control":"private, no-store"})


@router.get("/quotes/{quote_id}/pdf")
def pdf_quote(quote_id: int, user: UserModel = Depends(read), db: Session = Depends(get_db)):
    try:
        quote = get_commerce_quote(db, user.tenant_id, quote_id)
    except CommerceNotFoundError as exc:
        raise HTTPException(404, "Cotización no encontrada.") from exc
    return pdf_response(quote_pdf(user.tenant, quote), quote["quote_number"])


@router.get("/payments/{payment_id}/pdf")
def pdf_payment(payment_id: int, user: UserModel = Depends(read), db: Session = Depends(get_db)):
    try:
        pay = get_record(db, CommercePayment, user.tenant_id, payment_id)
        sale = get_record(db, CommerceSale, user.tenant_id, pay.sale_id)
        quote = get_record(db, CommerceQuoteModel, user.tenant_id, sale.quote_id) if sale.quote_id else None
    except SaleError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    return pdf_response(receipt_pdf(user.tenant, sale, pay, quote.quote_number if quote else "Venta directa"), pay.number)


class CashCount(BaseModel):
    model_config = ConfigDict(extra="forbid")
    day: date
    revision: int = Field(ge=0, strict=True)
    counted: int = Field(ge=0, le=999999999999, strict=True)
    expected: dict[str, int]


@router.get("/cash-close")
def cash_today(response: Response, user: UserModel = Depends(cashier), db: Session = Depends(get_db)):
    from services.cash_close import snapshot, history
    response.headers['Cache-Control'] = 'no-store'
    day = local_day()
    prior = history(db, user.tenant_id, day=day)
    return dict(day=day, amounts=snapshot(db, user.tenant_id, day), previous=prior[0] if prior else None)


@router.get("/cash-close/history")
def cash_history(response: Response, before: int | None = None,
                 user: UserModel = Depends(cashier), db: Session = Depends(get_db)):
    from services.cash_close import history
    response.headers['Cache-Control'] = 'no-store'
    return history(db, user.tenant_id, before=before)


@router.post("/cash-close", dependencies=[Depends(verify_csrf)])
def close_register(payload: CashCount, user: UserModel = Depends(cashier), db: Session = Depends(get_db)):
    from services.cash_close import save_close
    try:
        result = save_close(db, user, payload)
        db.commit()
        return result
    except SaleError as exc:
        db.rollback()
        raise HTTPException(exc.status, str(exc)) from exc
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "Revisa el último corte antes de continuar.") from exc

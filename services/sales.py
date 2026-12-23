"""Commercial sales. Amounts are integer MXN cents. Receipts are append-only."""
from calendar import monthrange
from collections import defaultdict
from datetime import date, datetime, timezone

from core.utils import get_crm_timezone, next_tenant_sequence
from models import (CommerceItemModel, CommerceSale, CommercePayment, CustomerModel, LeadModel,
                    CommerceQuoteModel, InteractionModel, FollowUpLogModel)
from services.audit import record_audit_event
from models import LeadStageHistoryModel, CustomerDocumentModel
from services.commerce import _as_utc


class SaleError(Exception):
    def __init__(self, message, status=409):
        super().__init__(message)
        self.status = status


def get_record(db, model, tenant, row_id, *, lock=False):
    query = db.query(model).filter_by(tenant_id=tenant, id=row_id)
    row = (query.with_for_update() if lock else query).first()
    if not row:
        raise SaleError("Registro no encontrado.", 404)
    return row


def local_day():
    return datetime.now(get_crm_timezone()).date()


def installments(sale, paid, meetings):
    """Apply payments oldest-first. Anchor every month to the original day."""
    if not sale.months:
        return []
    base, extra = divmod(sale.total - sale.deposit, sale.months)
    available = paid - sale.deposit
    anchor = sale.first_due
    rows = []
    for i in range(sale.months):
        year, month = divmod(anchor.year * 12 + anchor.month - 1 + i, 12)
        due = date(year, month + 1, min(anchor.day, monthrange(year, month + 1)[1]))
        amount = base + int(i < extra)
        applied = min(available, amount)
        available -= applied
        meeting = meetings.get(f"{sale.number}/{i+1}")
        rows.append(dict(number=i+1, due=due.isoformat(), amount=amount, pending=amount-applied,
                         appointment=_as_utc(meeting).isoformat() if meeting else None))
    return rows


def list_sales(db, tenant, customer_id=None, sale_id=None):
    query = db.query(CommerceSale, CustomerModel.full_legal_name, CommerceQuoteModel.quote_number).outerjoin(
        CustomerModel, (CustomerModel.id == CommerceSale.customer_id) & (CustomerModel.tenant_id == tenant)
    ).outerjoin(CommerceQuoteModel, (CommerceQuoteModel.id == CommerceSale.quote_id) &
           (CommerceQuoteModel.tenant_id == tenant)).filter(CommerceSale.tenant_id == tenant)
    if customer_id is not None:
        query = query.filter(CommerceSale.customer_id == customer_id)
    if sale_id is not None:
        query = query.filter(CommerceSale.id == sale_id)
    rows = query.order_by(CommerceSale.id.desc()).all()
    if not rows:
        return []
    payments = defaultdict(list)
    for pay in db.query(CommercePayment).filter(
        CommercePayment.tenant_id == tenant,
        CommercePayment.sale_id.in_([s.id for s, _, _ in rows])
    ).order_by(CommercePayment.id):
        payments[pay.sale_id].append(dict(id=pay.id, number=pay.number, amount=pay.amount,
            balance=pay.balance, method=pay.method, at=_as_utc(pay.created_at).isoformat()))
    meetings = defaultdict(dict)
    for cid, ref, at in db.query(InteractionModel.customer_id, InteractionModel.calendar_ref,
                                 InteractionModel.next_follow_up_at).filter(
        InteractionModel.tenant_id == tenant, InteractionModel.calendar_ref.isnot(None),
        InteractionModel.customer_id.in_({s.customer_id for s, _, _ in rows}),
        InteractionModel.next_follow_up_at.isnot(None)):
        meetings[cid][ref] = at
    result = []
    for sale, name, quote in rows:
        receipts = payments[sale.id]
        paid = sum(p['amount'] for p in receipts)
        result.append(dict(id=sale.id, number=sale.number, customer_id=sale.customer_id,
            customer=name or "Público general", quote_id=sale.quote_id,
            quote=quote or "Venta directa", lines=sale.lines or [], total=sale.total, deposit=sale.deposit,
            balance=sale.total-paid, payments=receipts, at=_as_utc(sale.created_at).isoformat(),
            schedule=installments(sale, paid, meetings[sale.customer_id])))
    return result


def add_payment(db, actor, sale, customer, data, previous):
    tenant = actor.tenant_id
    number = f"REC-{next_tenant_sequence(db, tenant, 'commerce_payments'):06d}"
    payment = CommercePayment(tenant_id=tenant, sale_id=sale.id, actor_id=actor.id,
        number=number, request_key=str(data.key), amount=data.amount, balance=previous-data.amount,
        method=data.method, customer_name=customer.full_legal_name if customer else "Público general", created_at=datetime.now(timezone.utc))
    db.add(payment)
    db.flush()
    record_audit_event(db, "COMMERCE_PAYMENT_RECORDED", "commerce_payment", "SUCCESS",
        actor=actor, resource_id=number, details={"sale":sale.number, "amount_cents":data.amount,
        "balance_cents":payment.balance, "method":data.method}, commit=False)


def register_sale(db, actor, quote_id, data):
    tenant = actor.tenant_id
    quote = get_record(db, CommerceQuoteModel, tenant, quote_id, lock=True)
    existing = db.query(CommerceSale).filter_by(tenant_id=tenant, quote_id=quote.id).first()
    if existing:
        if (existing.deposit, existing.months, existing.first_due) == (data.amount, data.months, data.first_due):
            if not data.amount or db.query(CommercePayment.id).filter_by(tenant_id=tenant, sale_id=existing.id,
                    request_key=str(data.key), method=data.method, balance=existing.total-existing.deposit).first():
                return existing.id
        raise SaleError("La venta ya existe. Revisa los recibos antes de registrar otro pago.")
    if quote.status != "closed_won":
        raise SaleError("Confirma primero que el cliente aceptó la cotización.")
    cid = quote.customer_id
    if not cid and quote.lead_id:
        cid = get_record(db, LeadModel, tenant, quote.lead_id, lock=True).converted_customer_id
    if not cid:
        raise SaleError("Convierte primero el prospecto a cliente.")
    customer = get_record(db, CustomerModel, tenant, cid, lock=True)
    if customer.status != "ACTIVE":
        raise SaleError("El cliente ya no está activo.")
    total = int(quote.total_amount * 100)
    if total <= 0 or data.expected_total != total or data.customer_id != cid:
        raise SaleError("Revisa el cliente y el total de la cotización.")
    lines = [dict(description=x.description, quantity100=int(x.quantity*100),
                  price=int(x.unit_price*100), discount=0, subtotal=int(x.subtotal*100)) for x in quote.items]
    return save_sale(db, actor, customer, data, total, lines, quote)


def direct_sale(db, actor, _, data):
    tenant = actor.tenant_id
    lines = []
    for item in data.lines:
        subtotal = (item.quantity100 * item.price + 50) // 100 - item.discount
        if subtotal < 0:
            raise SaleError("El descuento supera el importe del concepto.", 422)
        lines.append(dict(**item.model_dump(), subtotal=subtotal))
    total = sum(x["subtotal"] for x in lines)
    if total != data.expected_total or not 0 < total <= 999999999999:
        raise SaleError("Revisa el total de la venta.", 422)
    if data.customer_id is None and data.months:
        raise SaleError("Selecciona un cliente para dejar saldo pendiente.", 422)
    prior = db.query(CommerceSale).filter_by(tenant_id=tenant, direct_key=str(data.key)).first()
    if prior:
        if (prior.customer_id, prior.lines, prior.deposit, prior.months, prior.first_due) == (
                data.customer_id, lines, data.amount, data.months, data.first_due):
            if not data.amount or db.query(CommercePayment.id).filter_by(tenant_id=tenant, sale_id=prior.id,
                    request_key=str(data.key), method=data.method).first():
                return prior.id
        raise SaleError("Esta clave ya corresponde a otra venta.")
    ids = {x.item_id for x in data.lines if x.item_id is not None}
    if ids and db.query(CommerceItemModel).filter(CommerceItemModel.tenant_id==tenant,
            CommerceItemModel.id.in_(ids), CommerceItemModel.is_active.is_(True)).count() != len(ids):
        raise SaleError("Hay un concepto de catálogo no disponible.", 422)
    customer = get_record(db, CustomerModel, tenant, data.customer_id, lock=True) if data.customer_id else None
    if customer and customer.status != "ACTIVE":
        raise SaleError("El cliente ya no está activo.")
    return save_sale(db, actor, customer, data, total, lines)


def save_sale(db, actor, customer, data, total, lines, quote=None):
    tenant = actor.tenant_id
    if data.months == 0:
        if data.amount != total or data.first_due is not None:
            raise SaleError("El pago de contado debe cubrir el total.", 422)
    elif total-data.amount < data.months or not data.first_due or not local_day() <= data.first_due <= date(9989, 12, 31):
        raise SaleError("Revisa el anticipo, el número de cuotas y la primera fecha de pago.", 422)
    sale = CommerceSale(tenant_id=tenant, quote_id=quote.id if quote else None,
        customer_id=customer.id if customer else None, lines=lines, direct_key=None if quote else str(data.key),
        number=f"VTA-{next_tenant_sequence(db, tenant, 'commerce_sales'):06d}",
        total=total, deposit=data.amount, months=data.months, first_due=data.first_due,
        created_at=datetime.now(timezone.utc))
    db.add(sale)
    db.flush()
    if data.amount:
        add_payment(db, actor, sale, customer, data, total)
    record_audit_event(db, "COMMERCE_SALE_REGISTERED", "commerce_sale", "SUCCESS", actor=actor,
        resource_id=sale.number, details={"quote":quote.quote_number if quote else None, "total_cents":total,
        "deposit_cents":sale.deposit, "months":sale.months}, commit=False)
    return sale.id


def collect(db, actor, sale_id, data):
    tenant = actor.tenant_id
    sale = get_record(db, CommerceSale, tenant, sale_id, lock=True)
    prior = db.query(CommercePayment).filter_by(tenant_id=tenant, request_key=str(data.key)).first()
    if prior:
        if (prior.sale_id, prior.amount, prior.method, prior.balance+prior.amount) == (
                sale.id, data.amount, data.method, data.expected_balance):
            return sale.id
        raise SaleError("La clave de pago ya se usó en otra operación.")
    customer = get_record(db, CustomerModel, tenant, sale.customer_id)
    balance = list_sales(db, tenant, sale_id=sale.id)[0]['balance']
    if balance != data.expected_balance or not 0 < data.amount <= balance:
        raise SaleError("Saldo distinto o abono excesivo. Actualiza la venta y revisa el importe.")
    add_payment(db, actor, sale, customer, data, balance)
    return sale.id


def history(db, tenant, cid):
    customer = get_record(db, CustomerModel, tenant, cid)
    events = []
    def push(at, title, detail="", **extra):
        events.append(dict(at=_as_utc(at).isoformat(), title=title, detail=detail, **extra))
    push(customer.created_at, "Alta de cliente", customer.customer_number)
    leads = db.query(LeadModel).filter_by(tenant_id=tenant, converted_customer_id=cid).all()
    ids = [l.id for l in leads]
    for lead in leads:
        push(lead.created_at, "Prospecto", lead.lead_number)
    for change in db.query(LeadStageHistoryModel).filter(
            LeadStageHistoryModel.tenant_id == tenant, LeadStageHistoryModel.lead_id.in_(ids)):
        push(change.changed_at, "Etapa · " + change.to_stage, change.reason_or_note or "")
    for doc in db.query(CustomerDocumentModel).filter_by(tenant_id=tenant, customer_id=cid):
        push(doc.created_at, "Documento · " + doc.document_type, doc.status)
    for item in db.query(InteractionModel).filter(InteractionModel.tenant_id == tenant,
            (InteractionModel.customer_id == cid) | InteractionModel.lead_id.in_(ids)):
        push(item.created_at, item.outcome or item.interaction_type, item.content, interaction_id=item.id)
        if item.next_follow_up_at:
            push(item.next_follow_up_at, "Cita" if item.next_follow_up_type == "MEETING" else "Llamada", item.content)
    quotes = db.query(CommerceQuoteModel).filter(CommerceQuoteModel.tenant_id == tenant,
            (CommerceQuoteModel.customer_id == cid) | CommerceQuoteModel.lead_id.in_(ids)).all()
    for q in quotes:
        push(q.created_at, q.quote_number, q.status, amount=int(q.total_amount*100), quote_id=q.id)
        if q.notes:
            push(q.updated_at, "Nota interna · " + q.quote_number, q.notes)
    for log in db.query(FollowUpLogModel).filter(FollowUpLogModel.tenant_id == tenant,
            ((FollowUpLogModel.entity_type == 'deal') & FollowUpLogModel.entity_id.in_([q.id for q in quotes])) |
            ((FollowUpLogModel.entity_type == 'lead') & FollowUpLogModel.entity_id.in_(ids))):
        push(log.created_at, log.channel, log.message_summary)
    sales = list_sales(db, tenant, customer_id=cid)
    for sale in sales:
        push(datetime.fromisoformat(sale['at']), sale['number'], sale['quote'], amount=sale['total'])
        for pay in sale['payments']:
            push(datetime.fromisoformat(pay['at']), pay['number'], sale['number'], amount=pay['amount'], payment_id=pay['id'])
    return dict(customer=customer.full_legal_name, sales=sales, events=sorted(events, key=lambda e:e["at"], reverse=True))


def sales_summary(db, tenant, now):
    """Commercial receipts only. The caller supplies a CRM-local clock."""
    from sqlalchemy import case, func

    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    day = start.astimezone(timezone.utc)
    month = start.replace(day=1).astimezone(timezone.utc)
    end = now.astimezone(timezone.utc)

    def period(model, field):
        timestamp = model.created_at
        today, count, monthly = db.query(
            func.sum(case((timestamp >= day, field), else_=0)),
            func.count(case((timestamp >= day, 1))),
            func.sum(field),
        ).filter(model.tenant_id == tenant, timestamp >= month, timestamp <= end).one()
        return int(today or 0), count, int(monthly or 0)

    received, count, received_month = period(CommercePayment, CommercePayment.amount)
    sold, _, sold_month = period(CommerceSale, CommerceSale.total)
    # Group before joining so a sale with multiple receipts is counted once.
    totals = db.query(
        CommercePayment.sale_id, func.sum(CommercePayment.amount).label('paid')
    ).filter_by(tenant_id=tenant).group_by(CommercePayment.sale_id).subquery()
    paid = func.coalesce(totals.c.paid, 0)
    outstanding = db.query(CommerceSale, paid).outerjoin(
        totals, CommerceSale.id == totals.c.sale_id
    ).filter(CommerceSale.tenant_id == tenant, CommerceSale.total > paid)
    customers, late_customers = set(), set()
    balance = late = late_count = 0
    today = now.date().isoformat()
    for sale, amount in outstanding:
        customers.add(sale.customer_id)
        balance += sale.total - int(amount)
        if sale.first_due and sale.first_due < now.date():
            for row in installments(sale, int(amount), {}):
                if row['due'] >= today:
                    break
                if row['pending']:
                    late += row['pending']
                    late_count += 1
                    late_customers.add(sale.customer_id)
    return dict(received_today=received, payments_today=count, received_month=received_month,
                sold_today=sold, sold_month=sold_month, balance=balance, customers=len(customers),
                overdue=late, overdue_customers=len(late_customers), overdue_installments=late_count)


def upcoming_collections(db, tenant, cutoff):
    from sqlalchemy import func
    totals = db.query(
        CommercePayment.sale_id, func.sum(CommercePayment.amount).label('paid')
    ).filter_by(tenant_id=tenant).group_by(CommercePayment.sale_id).subquery()
    paid = func.coalesce(totals.c.paid, 0)
    query = db.query(CommerceSale, paid, CustomerModel.full_legal_name).join(
        CustomerModel, (CustomerModel.id == CommerceSale.customer_id) & (CustomerModel.tenant_id == tenant)
    ).outerjoin(totals, totals.c.sale_id == CommerceSale.id).filter(
        CommerceSale.tenant_id == tenant, CommerceSale.total > paid,
        CommerceSale.months > 0, CommerceSale.first_due <= cutoff)
    for sale, amount, name in query:
        due = [r for r in installments(sale, int(amount), {})
               if r['pending'] > 0 and r['due'] <= cutoff.isoformat()]
        if due:
            yield dict(source_module='COMMERCE', entity_type='sale', entity_id=sale.id,
                       customer_id=sale.customer_id, client_name=name, reference_code=sale.number,
                       installment_count=len(due), first_installment_cents=due[0]['pending'],
                       due_date=due[0]['due'], amount_cents=sum(r['pending'] for r in due), currency='MXN')


def period_entries(db, tenant, period, view, now, customer_id=None, sale_id=None):
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if period == 'month':
        start = start.replace(day=1)
    model = CommercePayment if view == 'receipts' else CommerceSale
    query = db.query(model, CustomerModel.full_legal_name, CommerceSale.number).select_from(model)
    if model is CommercePayment:
        query = query.join(CommerceSale, CommerceSale.id == CommercePayment.sale_id)
    query = query.outerjoin(CustomerModel, (CustomerModel.id == CommerceSale.customer_id) &
                            (CustomerModel.tenant_id == tenant)).filter(
        model.tenant_id == tenant, CommerceSale.tenant_id == tenant,
        model.created_at >= start.astimezone(timezone.utc), model.created_at <= now.astimezone(timezone.utc))
    if customer_id is not None:
        query = query.filter(CommerceSale.customer_id == customer_id)
    if sale_id is not None:
        query = query.filter(CommerceSale.id == sale_id)
    return [dict(id=r.id, number=r.number, sale=number, customer=name or 'Público general',
                 sale_id=r.sale_id if view == 'receipts' else r.id,
                 amount=r.amount if view == 'receipts' else r.total,
                 at=_as_utc(r.created_at).astimezone(now.tzinfo).strftime('%d/%m/%Y %H:%M'))
            for r, name, number in query.order_by(model.created_at.desc(), model.id.desc())]

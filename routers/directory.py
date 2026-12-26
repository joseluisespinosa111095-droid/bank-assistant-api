"""Tenant-scoped, read-only projections. Only an explicit conversion joins identities."""
import re
from collections import Counter
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, literal, or_, select, union_all
from sqlalchemy.orm import Session

from dependencies.auth import request_module_codes, require_module, require_roles
from dependencies.db import get_db
from models import CommerceQuoteModel, CustomerModel, InteractionModel, LeadModel, UserModel
from services.sales import list_sales
from services.intelligence import next_action

router = APIRouter(prefix="/api/directory", dependencies=[Depends(require_module("CORE"))])
read = require_roles("OWNER_ADMIN", "SALES_AGENT", "CREDIT_ADVISOR", "OPERATIONS_OFFICER")


def matching(model, name, code, term):
    # Treat SQL wildcards as text and never use digits in a folio as a phone.
    fields = [name, code, model.trade_name, model.email]
    predicates = [field.icontains(term, autoescape=True) for field in fields]
    if re.fullmatch(r"[+0-9 ()-]+", term):
        digits = re.sub(r"\D", "", term)
        if re.fullmatch(r"521?\d{10}", digits):
            digits = digits[-10:]
        if digits:
            predicates.append(model.phone_primary_normalized.contains(digits))
            if model is CustomerModel:
                predicates.append(model.phone_secondary_normalized.contains(digits))
    return or_(*predicates)


@router.get("")
def directory(search: str = Query("", max_length=120), page: int = Query(1, ge=1),
              page_size: int = Query(20, ge=1, le=50),
              active_only: bool = False,
              user: UserModel = Depends(read), db: Session = Depends(get_db)):
    tenant = user.tenant_id
    c, l = CustomerModel, LeadModel
    customers = select(
        literal("customer").label("kind"), c.id, c.full_legal_name.label("name"),
        c.customer_number.label("code"), c.phone_primary.label("phone"), c.email,
        c.status.label("state"), c.created_at, c.phone_primary_normalized.label("digits"),
    ).where(c.tenant_id == tenant)
    leads = select(
        literal("lead"), l.id, l.full_name, l.lead_number, l.phone_primary, l.email,
        l.stage, l.created_at, l.phone_primary_normalized,
    ).where(l.tenant_id == tenant, l.converted_customer_id.is_(None))
    # Apply eligibility before counting and paging both kinds together.
    if active_only:
        customers = customers.where(c.status == "ACTIVE")
        leads = leads.where(l.stage.notin_(["CONVERTED", "LOST"]))
    if term := search.strip():
        lead_match = matching(l, l.full_name, l.lead_number, term)
        linked = select(l.converted_customer_id).where(
            l.tenant_id == tenant, l.converted_customer_id.is_not(None), lead_match)
        customers = customers.where(or_(matching(c, c.full_legal_name, c.customer_number, term),
                                        c.id.in_(linked)))
        leads = leads.where(lead_match)
    rows = union_all(customers, leads).subquery()
    total = db.scalar(select(func.count()).select_from(rows))
    stmt = select(rows).order_by(rows.c.created_at.desc(), rows.c.kind, rows.c.id.desc())
    items = [dict(row) for row in db.execute(
        stmt.offset((page - 1) * page_size).limit(page_size)).mappings()]
    if items:
        # Same number can mean a family, even if the search matched only one name.
        numbers = {item["digits"] for item in items}
        matches = union_all(
            select(c.phone_primary_normalized).where(
                c.tenant_id == tenant, c.phone_primary_normalized.in_(numbers)),
            select(l.phone_primary_normalized).where(
                l.tenant_id == tenant, l.converted_customer_id.is_(None),
                l.phone_primary_normalized.in_(numbers)),
        )
        counts = Counter(db.scalars(matches))
        for item in items:
            item["shared_phone"] = counts[item.pop("digits")] > 1
    return dict(total=total, items=items)


@router.get("/{kind}/{record_id}")
def profile(kind: Literal["customer", "lead"], record_id: int, user: UserModel = Depends(read),
            modules: list[str] = Depends(request_module_codes), db: Session = Depends(get_db)):
    tenant = user.tenant_id

    def load(model, key):
        row = db.query(model).filter_by(tenant_id=tenant, id=key).first()
        if not row:
            raise HTTPException(404, "Contact not found")
        return row

    lead = load(LeadModel, record_id) if kind == "lead" else None
    cid = lead.converted_customer_id if lead else record_id
    person = load(CustomerModel, cid) if cid else lead
    if cid:
        linked = select(LeadModel.id).where(LeadModel.tenant_id == tenant,
                                            LeadModel.converted_customer_id == cid)

    def related(model):
        if not cid:
            return model.lead_id == lead.id
        return or_(model.customer_id == cid, model.lead_id.in_(linked))

    i = InteractionModel
    activities = db.query(i, UserModel.full_name).outerjoin(
        UserModel, (UserModel.id == i.created_by_user_id) & (UserModel.tenant_id == tenant)
    ).filter(i.tenant_id == tenant, related(i)).order_by(i.created_at.desc(), i.id.desc())
    data = dict(
        kind="customer" if cid else "lead", id=person.id,
        name=person.full_legal_name if cid else person.full_name,
        code=person.customer_number if cid else person.lead_number,
        state=person.status if cid else person.stage, created_at=person.created_at,
        phone=person.phone_primary, secondary=person.phone_secondary if cid else None,
        email=person.email, address=person.address_full if cid else None,
        company=person.trade_name, next_action=None if cid else person.next_action_at,
        activity=[dict(interaction_id=item.id, lead_id=item.lead_id, customer_id=item.customer_id,
                       estate=(item.calendar_ref or "").startswith("re/"),
                       at=item.created_at, outcome=item.outcome, appointment_at=item.appointment_at, author=author, text=item.content, type=item.interaction_type,
                       follow=item.next_follow_up_at, follow_type=item.next_follow_up_type)
                  for item, author in activities],
    )
    if not cid and person.stage not in ("LOST", "CONVERTED") and person.next_follow_up_type == "MEETING":
        data["meeting"] = person.next_follow_up_at
    sales = []
    if "COMMERCE" in modules:
        q = CommerceQuoteModel
        quotes = db.query(q).filter(q.tenant_id == tenant, related(q)).order_by(q.created_at.desc())
        data["quotes"] = [dict(id=x.id, code=x.quote_number, status=x.status, at=x.created_at,
                               updated=x.updated_at or x.created_at, follow=x.next_action_at, valid_until=x.valid_until,
                               cents=int(x.total_amount * 100)) for x in quotes]
        if cid:
            sales = list_sales(db, tenant, customer_id=cid)
            data["sales"] = [{k: sale[k] for k in ("id", "number", "at", "total", "balance", "quote", "quote_id", "lines")}
                             for sale in sales]
    data["recommendation"] = next_action(db, tenant, data, sales)
    return data

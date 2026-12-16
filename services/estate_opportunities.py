"""Buyer interests, calendar references and internal sale outcomes."""

from datetime import datetime, timezone
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from models import (
    EstateOpportunity as Deal,
    RealEstateUnit as Unit,
    LeadModel,
    CustomerModel,
    InteractionModel,
)
from services import estate_followups
from services.audit import record_audit_event
from services.real_estate import get


def contact(db, tenant, entry):
    customer_id = entry.customer_id
    if entry.lead_id:
        lead = db.query(LeadModel).filter_by(tenant_id=tenant, id=entry.lead_id).first()
        if not lead:
            raise HTTPException(404, "NOT_FOUND")
        if not lead.converted_customer_id:
            return {
                "lead_id": lead.id,
                "contact_name": lead.full_name,
                "active": lead.stage not in ("CONVERTED", "LOST"),
            }
        customer_id = lead.converted_customer_id
    customer = (
        db.query(CustomerModel).filter_by(tenant_id=tenant, id=customer_id).first()
    )
    if not customer:
        raise HTTPException(404, "NOT_FOUND")
    return {
        "customer_id": customer.id,
        "contact_name": customer.full_legal_name,
        "active": customer.status == "ACTIVE",
    }


def visits(db, tenant, ids):
    return db.query(InteractionModel).filter(
        InteractionModel.tenant_id == tenant,
        InteractionModel.calendar_ref.in_([f"re/{key}" for key in ids]),
        InteractionModel.next_follow_up_at.isnot(None),
    )


def listing(db, user, key):
    get(db, user, Unit, key)
    deals = (
        db.query(Deal)
        .filter_by(tenant_id=user.tenant_id, unit_id=key)
        .order_by(Deal.id.desc())
        .all()
    )
    output = {}
    for row in deals:
        output[row.id] = {
            "id": row.id,
            "stage": row.stage,
            "version": row.version,
            "owner_user_id": row.owner_user_id,
            "can_follow": user.role == "OWNER_ADMIN" or row.owner_user_id == user.id,
            "visits": [],
            **contact(db, user.tenant_id, row),
        }
        if user.role == "OWNER_ADMIN":
            output[row.id].update(price_minor=row.price_minor, currency=row.currency)
    for event in visits(db, user.tenant_id, output).order_by(
        InteractionModel.next_follow_up_at
    ):
        stamp = event.next_follow_up_at
        if not stamp.tzinfo:
            stamp = stamp.replace(tzinfo=timezone.utc)
        output[int(event.calendar_ref.split("/")[1])]["visits"].append(stamp)
    estate_followups.describe(db, user, output)
    if output and user.role == "OWNER_ADMIN":
        from services import estate_referrals

        for item, deal, unit in estate_referrals.query(db, user).filter(
            Deal.unit_id == key
        ):
            if deal.id in output:
                output[deal.id]["referral"] = estate_referrals.describe(
                    item, deal, unit
                )
    return list(output.values())


def persist(db, user, deal):
    try:
        db.flush()
        record_audit_event(
            db,
            "RE_OPPORTUNITY_" + deal.stage,
            "re_opportunities",
            "SUCCESS",
            actor=user,
            resource_id=str(deal.id),
            details={"unit_id": deal.unit_id, "stage": deal.stage},
            commit=False,
        )
        result = {"id": deal.id, "version": deal.version, "stage": deal.stage}
        db.commit()
        return result
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "CONFLICT")


def add(db, user, key, data):
    unit = get(db, user, Unit, key, lock=True)
    person = contact(db, user.tenant_id, data)
    if unit.status == "SOLD" or not person["active"]:
        raise HTTPException(409, "INACTIVE")
    for old in db.query(Deal).filter_by(
        tenant_id=user.tenant_id, unit_id=key, closed_at=None
    ):
        previous = contact(db, user.tenant_id, old)
        if (previous.get("lead_id"), previous.get("customer_id")) == (
            person.get("lead_id"),
            person.get("customer_id"),
        ):
            raise HTTPException(409, "DUPLICATE_INTEREST")
    row = Deal(
        tenant_id=user.tenant_id,
        unit_id=key,
        owner_user_id=user.id,
        lead_id=person.get("lead_id"),
        customer_id=person.get("customer_id"),
    )
    db.add(row)
    return persist(db, user, row)


def advance(db, user, key, deal_id, data):
    unit = get(db, user, Unit, key, lock=True)
    deal = (
        db.query(Deal)
        .filter_by(tenant_id=user.tenant_id, unit_id=key, id=deal_id)
        .with_for_update()
        .first()
    )
    if not deal:
        raise HTTPException(404, "NOT_FOUND")
    if data.stage == "WON" and user.role != "OWNER_ADMIN":
        raise HTTPException(403, "OWNER_ONLY")
    if deal.closed_at or deal.version != data.version:
        if deal.stage == data.stage == "WON" and (deal.price_minor, deal.currency) == (
            data.price_minor,
            data.currency,
        ):
            return {"id": deal.id, "stage": deal.stage, "version": deal.version}
        raise HTTPException(409, "STALE")
    now = datetime.now(timezone.utc)
    if data.stage in ("WON", "LOST"):
        closing = [deal]
        if data.stage == "WON":
            if unit.status == "SOLD" or not contact(db, user.tenant_id, deal)["active"]:
                raise HTTPException(409, "INACTIVE")
            closing = (
                db.query(Deal)
                .filter_by(tenant_id=user.tenant_id, unit_id=key, closed_at=None)
                .with_for_update()
                .all()
            )
        if visits(db, user.tenant_id, [x.id for x in closing]).first():
            raise HTTPException(409, "OPEN_VISITS")
        estate_followups.close_tasks(db, user.tenant_id, [x.id for x in closing], now)
        for other in closing:
            if other.id != deal.id:
                other.closed_at = now
                other.stage = "LOST"
                other.version += 1
                record_audit_event(
                    db,
                    "RE_OPPORTUNITY_LOST",
                    "re_opportunities",
                    "SUCCESS",
                    actor=user,
                    resource_id=str(other.id),
                    details={"unit_id": key, "cause": "SOLD"},
                    commit=False,
                )
        if data.stage == "WON":
            unit.status = "SOLD"
            unit.updated_by = user.id
            unit.updated_at = now
            unit.version += 1
            deal.price_minor = data.price_minor
            deal.currency = data.currency
        deal.closed_at = now
    deal.stage = data.stage
    deal.version += 1
    return persist(db, user, deal)


def visit_target(db, user, payload):
    row = (
        db.query(Deal).filter_by(tenant_id=user.tenant_id, id=payload.estate_id).first()
    )
    if not row:
        raise HTTPException(404, "NOT_FOUND")
    unit = get(db, user, Unit, row.unit_id, lock=True)
    db.refresh(row)
    person = contact(db, user.tenant_id, row)
    if (
        row.closed_at
        or unit.status == "SOLD"
        or not person["active"]
        or (person.get("lead_id"), person.get("customer_id"))
        != (payload.lead_id, payload.customer_id)
    ):
        raise HTTPException(409, "STALE")
    return f"re/{row.id}", unit.folio

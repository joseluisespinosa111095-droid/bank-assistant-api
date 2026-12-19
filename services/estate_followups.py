"""One outstanding commitment per opportunity, independent from CORE appointments."""

from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from core.utils import crm_wall_time_utc
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError

from models import AuditLogModel as Audit
from models import CustomerModel as Customer
from models import EstateFollowup as Task
from models import EstateOpportunity as Deal
from models import InteractionModel as Event
from models import LeadModel as Lead
from models import RealEstateUnit as Unit
from models import UserModel as User
from services.audit import record_audit_event
from services.real_estate import get

ROLES = ("OWNER_ADMIN", "SALES_AGENT")


def utc(value):
    if value is None:
        return None
    return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)


def team(db, tenant):
    return db.query(User).filter(
        User.tenant_id == tenant, User.is_active.is_(True), User.role.in_(ROLES)
    )


def describe(db, user, output):
    if not output:
        return
    tenant = user.tenant_id
    owners = {u.id: u.full_name or f"#{u.id}" for u in team(db, tenant)}
    for item in output.values():
        item.update(
            owner_name=owners.get(item["owner_user_id"]),
            followup=None,
            last_result=None,
        )
    for task in (
        db.query(Task)
        .filter(
            Task.tenant_id == tenant,
            Task.opportunity_id.in_(output),
            or_(Task.outcome.is_(None), Task.outcome == "DONE"),
        )
        .order_by(Task.id.desc())
    ):
        item = output[task.opportunity_id]
        if not task.outcome:
            item["followup"] = {"action": task.action, "due_at": utc(task.due_at)}
        elif not item["last_result"]:
            item["last_result"] = {"result": task.result, "at": utc(task.resolved_at)}


def close_tasks(db, tenant, ids, now):
    db.query(Task).filter(
        Task.tenant_id == tenant, Task.opportunity_id.in_(ids), Task.outcome.is_(None)
    ).update({"outcome": "CLOSED", "resolved_at": now}, synchronize_session=False)


def change(db, user, key, deal_id, data):
    get(db, user, Unit, key, lock=True)
    tenant = user.tenant_id
    deal = (
        db.query(Deal)
        .filter_by(tenant_id=tenant, unit_id=key, id=deal_id)
        .with_for_update()
        .first()
    )
    if not deal:
        raise HTTPException(404, "NOT_FOUND")
    if deal.closed_at or data.version != deal.version:
        raise HTTPException(409, "STALE")
    if user.role != "OWNER_ADMIN" and (
        data.mode == "ASSIGN" or deal.owner_user_id != user.id
    ):
        raise HTTPException(403, "NOT_ASSIGNED")
    now = datetime.now(UTC)
    task = (
        db.query(Task)
        .filter_by(tenant_id=tenant, opportunity_id=deal.id, outcome=None)
        .first()
    )
    if data.mode == "ASSIGN":
        if not team(db, tenant).filter_by(id=data.owner_user_id).first():
            raise HTTPException(404, "NOT_FOUND")
        deal.owner_user_id = data.owner_user_id
        if task:
            task.owner_user_id = data.owner_user_id
    else:
        if data.mode == "DONE" and not task:
            raise HTTPException(409, "STALE")
        if data.action:
            try:
                due = datetime.fromisoformat(data.due_at)
                if data.crm_local:
                    due = crm_wall_time_utc(due)
                if not due.tzinfo:
                    raise ValueError
                due = utc(due)
            except (ValueError, OverflowError):
                raise HTTPException(422, "INVALID_DATE")
            if due <= now:
                raise HTTPException(422, "INVALID_DATE")
            if task and task.action == data.action and utc(task.due_at) == due:
                raise HTTPException(409, "STALE")
        if task:
            task.outcome = "DONE" if data.mode == "DONE" else "REPLACED"
            task.resolved_at = now
            task.result = data.result
            db.flush()
        if data.action:
            db.add(
                Task(
                    tenant_id=tenant,
                    opportunity_id=deal.id,
                    owner_user_id=deal.owner_user_id,
                    action=data.action,
                    due_at=due,
                    created_at=now,
                )
            )
    previous = data.version
    try:
        count = (
            db.query(Deal)
            .filter_by(tenant_id=tenant, id=deal_id, version=previous, closed_at=None)
            .update(
                {"version": previous + 1, "owner_user_id": deal.owner_user_id},
                synchronize_session=False,
            )
        )
        if not count:
            raise HTTPException(409, "STALE")
        record_audit_event(
            db,
            "RE_FOLLOWUP_" + data.mode,
            "re_opportunities",
            "SUCCESS",
            actor=user,
            resource_id=str(deal.id),
            details={
                "unit_id": key,
                "owner_user_id": deal.owner_user_id,
                "version": previous + 1,
            },
            commit=False,
        )
        db.commit()
        return {"version": previous + 1}
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "STALE")


def queue(db, user, now, end, cutoff):
    tenant = user.tenant_id
    # CORE already represents appointments. Keep explicit, distinct tasks on the same property.
    upcoming = {
        ref
        for (ref,) in db.query(Event.calendar_ref).filter(
            Event.tenant_id == tenant,
            Event.calendar_ref.like("re/%"),
            Event.next_follow_up_at.isnot(None),
        )
    }
    last = (
        db.query(
            Task.opportunity_id.label("op"), func.max(Task.resolved_at).label("at")
        )
        .filter(Task.tenant_id == tenant, Task.outcome == "DONE")
        .group_by(Task.opportunity_id)
        .subquery()
    )
    query = (
        db.query(
            Deal, Unit, User, Task, Lead.full_name, Customer.full_legal_name, last.c.at
        )
        .join(Unit, (Unit.tenant_id == Deal.tenant_id) & (Unit.id == Deal.unit_id))
        .join(
            User, (User.tenant_id == Deal.tenant_id) & (User.id == Deal.owner_user_id)
        )
        .outerjoin(
            Task,
            (Task.tenant_id == Deal.tenant_id)
            & (Task.opportunity_id == Deal.id)
            & Task.outcome.is_(None),
        )
        .outerjoin(Lead, (Lead.tenant_id == Deal.tenant_id) & (Lead.id == Deal.lead_id))
        .outerjoin(
            Customer,
            (Customer.tenant_id == Deal.tenant_id)
            & (
                Customer.id
                == func.coalesce(Deal.customer_id, Lead.converted_customer_id)
            ),
        )
        .outerjoin(last, last.c.op == Deal.id)
        .filter(
            Deal.tenant_id == tenant,
            Deal.closed_at.is_(None),
            Unit.archived_at.is_(None),
            Unit.status != "SOLD",
        )
    )
    if user.role != "OWNER_ADMIN":
        query = query.filter(Deal.owner_user_id == user.id)
    due, cooling = [], []
    for deal, unit, owner, task, lead, customer, done in query:
        inactive = not owner.is_active or owner.role not in ROLES
        item = {
            "source_module": "REAL_ESTATE",
            "entity_type": "estate",
            "entity_id": deal.id,
            "unit_id": unit.id,
            "reference_code": unit.folio,
            "title": unit.title,
            "client_name": customer or lead,
            "stage_or_status": deal.stage,
            "owner_name": owner.full_name or f"#{owner.id}",
            "inactive_owner": inactive,
            "last_note": task.action if task else None,
            "next_action_at": utc(task.due_at).isoformat() if task else None,
        }
        if task and (utc(task.due_at) <= end or inactive):
            due.append((utc(task.due_at), dict(item, overdue=utc(task.due_at) < now)))
        elif not task:
            last_touch = utc(done or deal.created_at)
            if inactive or f"re/{deal.id}" not in upcoming:
                if inactive or deal.stage in ("OFFER", "NEGOTIATION"):
                    due.append((now, item))
                elif last_touch <= cutoff:
                    cooling.append((last_touch, item))
    return due, cooling


def visit_conversion(db, tenant, start, end):
    """Use the first attended visit per opportunity and a fully observed 45-day window."""
    window = timedelta(days=45)
    first = func.min(Event.created_at)
    rows = (
        db.query(Event.calendar_ref, first)
        .filter(
            Event.tenant_id == tenant,
            Event.calendar_ref.like("re/%"),
            Event.outcome == "ATTENDED",
        )
        .group_by(Event.calendar_ref)
        .having(first.between(start - window, end - window))
    )
    cohort = {ref[3:]: utc(at) for ref, at in rows}
    converted = set()
    if cohort:
        offers = db.query(Audit.resource_id, Audit.created_at).filter(
            Audit.tenant_id == tenant,
            Audit.scope == "TENANT",
            Audit.outcome == "SUCCESS",
            Audit.event_type == "RE_OPPORTUNITY_OFFER",
            Audit.resource_type == "re_opportunities",
            Audit.created_at.between(start - window, end),
        )
        for key, at in offers:
            if key in cohort and cohort[key] <= utc(at) <= cohort[key] + window:
                converted.add(key)
    return {
        "start": start - window,
        "end": end - window,
        "visits": len(cohort),
        "offers": len(converted),
        "percent": round(len(converted) * 100 / len(cohort), 1) if cohort else None,
    }


def metrics(db, tenant, period):
    from services.activation import bounds

    start, end = bounds(period)
    deals = db.query(Deal).filter_by(tenant_id=tenant)
    tasks = (
        db.query(Task)
        .filter_by(tenant_id=tenant)
        .filter(
            Task.due_at.between(start, end),
            or_(
                Task.outcome.is_(None),
                Task.outcome != "CLOSED",
                Task.resolved_at >= Task.due_at,
            ),
        )
    )
    due = tasks.count()
    ontime = tasks.filter(
        Task.outcome == "DONE", Task.resolved_at <= Task.due_at
    ).count()
    won = deals.filter(Deal.stage == "WON", Deal.closed_at.between(start, end))
    visits = db.query(Event).filter(
        Event.tenant_id == tenant,
        Event.calendar_ref.like("re/%"),
        Event.created_at.between(start, end),
    )
    return {
        "period": period,
        "conversion": visit_conversion(db, tenant, start, end),
        "opened": deals.filter(Deal.created_at.between(start, end)).count(),
        "active": deals.filter_by(closed_at=None).count(),
        "sales": won.count(),
        "amounts": {
            currency: int(total)
            for currency, total in won.with_entities(
                Deal.currency, func.sum(Deal.price_minor)
            ).group_by(Deal.currency)
        },
        "scheduled": visits.filter_by(outcome="FOLLOW_UP_REQUIRED").count(),
        "attended": visits.filter_by(outcome="ATTENDED").count(),
        "due": due,
        "on_time": ontime,
        "percent": round(100 * ontime / due, 1) if due else None,
    }

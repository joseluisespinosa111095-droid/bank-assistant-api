"""Activation and commercial results from existing, tenant-scoped records."""
import json
from collections import defaultdict
from datetime import datetime, timedelta, timezone

from sqlalchemy import func

from core.config import PLATFORM_TENANT_SLUG
from core.utils import get_crm_timezone
from models import (EstateOpportunity, RealEstateUnit, EstateFollowup, AuditLogModel as Audit, CommerceItemModel as Item,
                    CommerceQuoteModel as Quote, CommerceSale as Sale,
                    FollowUpLogModel as Touch, TenantModel as Tenant)
from services.modules import get_tenants_modules_summary_bulk
from services.whatsapp_helper import WHATSAPP_EVENT_SEND_CONFIRMED

GUIDE = "ONBOARDING_QUEUE_REVIEWED"
BOOK = "CALENDAR_ACTIVITY_SCHEDULED"
RESULT = "DAILY_QUEUE_RESULT_LOGGED"
ACTIVITY = ("RE_FOLLOWUP_PLAN", "RE_FOLLOWUP_DONE", "RE_FOLLOWUP_ASSIGN",
            "RE_OPPORTUNITY_INTEREST", "RE_OPPORTUNITY_OFFER", "RE_OPPORTUNITY_NEGOTIATION",
            "RE_OPPORTUNITY_WON", "RE_OPPORTUNITY_LOST", "REAL_ESTATE_CREATED", "REAL_ESTATE_UPDATED",
            BOOK, RESULT, "CALENDAR_ACTIVITY_DISPOSITION", "COMMERCE_ITEM_CREATED",
            "COMMERCE_QUOTE_CREATED", "WHATSAPP_SEND_CONFIRMED", "COMMERCE_SALE_REGISTERED",
            "COMMERCE_PAYMENT_RECORDED", "LEAD_CREATED", "CUSTOMER_CREATED")


def bounds(period):
    now = datetime.now(get_crm_timezone())
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    start = midnight.replace(day=1) if period == "month" else midnight - timedelta(
        days={"today": 0, "7d": 6, "30d": 29}[period])
    return start.astimezone(timezone.utc), now.astimezone(timezone.utc)


def events(db, ids, kinds):
    return db.query(Audit).filter(Audit.tenant_id.in_(ids), Audit.scope == "TENANT",
                                  Audit.outcome == "SUCCESS", Audit.event_type.in_(kinds))


def meeting(details):
    # Older installment bookings have only a sale reference, without an activity type.
    info = json.loads(details or '{}')
    return info.get('activity_type') == 'MEETING' or str(info.get('reference', '')).startswith('VTA-')


def progress(db, tenants, commerce_ids, estate_ids=()):
    ids = [t.id for t in tenants]
    if not ids:
        return {}
    def present(query):
        return {row[0] for row in query.distinct()}

    catalog = present(db.query(Item.tenant_id).filter(Item.tenant_id.in_(commerce_ids), Item.is_active.is_(True)))
    quoted = present(db.query(Quote.tenant_id).filter(Quote.tenant_id.in_(commerce_ids)))
    reviewed = present(events(db, ids, [GUIDE]).with_entities(Audit.tenant_id))
    inventory, interests, planned = (
        [present(db.query(m.tenant_id).filter(m.tenant_id.in_(estate_ids))) for m in
         (RealEstateUnit, EstateOpportunity, EstateFollowup)] if estate_ids else (set(),set(),set())
    )
    toured = set()
    booked = set()
    for tid, details in events(db, ids, [BOOK]).with_entities(Audit.tenant_id, Audit.details_json):
        if json.loads(details or '{}').get("estate_id"):
            toured.add(tid)
            continue
        if tid not in booked and meeting(details):
            booked.add(tid)
    result = {}
    for t in tenants:
        steps = dict(business=bool(t.name.strip() and (t.business_phone or '').strip()))
        if t.id in commerce_ids:
            steps.update(catalog=t.id in catalog, quote=t.id in quoted)
        if t.id in estate_ids:
            steps.update(estate_unit=t.id in inventory, estate_buyer=t.id in interests,
                         estate_visit=t.id in toured, estate_plan=t.id in planned)
        if t.id not in estate_ids or t.id in commerce_ids:
            steps.update(appointment=t.id in booked)
        steps.update(queue=t.id in reviewed)
        result[t.id] = dict(steps=steps, percent=round(100 * sum(steps.values()) / len(steps)))
    return result


def results(db, tid, period):
    start, end = bounds(period)
    def within(model):
        return model.tenant_id == tid, model.created_at.between(start, end)

    quotes = db.query(Quote.id).filter(*within(Quote))
    created = quotes.count()
    sent = db.query(Touch.entity_id).filter(
        *within(Touch), Touch.entity_type == "deal",
        Touch.channel == WHATSAPP_EVENT_SEND_CONFIRMED).distinct().count()
    sales = db.query(Sale).filter(*within(Sale))
    sold = sales.filter(Sale.quote_id.in_(quotes)).count()
    booked, linked, visits, followed = 0, set(), 0, 0
    for kind, details in events(db, [tid], [BOOK, RESULT]).filter(
            Audit.created_at.between(start, end)).with_entities(Audit.event_type, Audit.details_json):
        if kind == RESULT:
            followed += 1
        elif meeting(details):
            info = json.loads(details)
            if info.get("estate_id"):
                continue
            booked += 1
            if str(info.get('reference', '')).startswith("VTA-"):
                visits += 1
            elif str(info.get('quote_id', '')).isdigit():
                linked.add(int(info['quote_id']))
    with_booking = quotes.filter(Quote.id.in_(linked)).count() if linked else 0
    def conversion(n):
        return {"count": n, "percent": round(n * 100 / created, 1) if created else None}
    return dict(period=period, start=start, end=end, quotes=created, confirmed=sent,
                follow_ups=followed, appointments=booked, installment_visits=visits,
                sales=sales.count(), to_sale=conversion(sold), to_appointment=conversion(with_booking))


def adoption(db):
    """Bulk read for the platform. Return counts only, never contact or message data."""
    tenants = db.query(Tenant).filter(Tenant.slug != PLATFORM_TENANT_SLUG).order_by(Tenant.id).all()
    modules = get_tenants_modules_summary_bulk(db)
    commerce = {t.id for t in tenants if 'COMMERCE' in modules.get(t.id, {}).get('enabled_modules', [])}
    estate = {t.id for t in tenants if "REAL_ESTATE" in modules.get(t.id, {}).get("enabled_modules", [])}
    steps = progress(db, tenants, commerce, estate)
    start, end = bounds('7d')
    actors, days, last = defaultdict(set), defaultdict(set), {}
    tz = get_crm_timezone()
    base = events(db, list(steps), ACTIVITY).filter(Audit.actor_user_id.isnot(None))
    for tid, stamp in base.with_entities(Audit.tenant_id, func.max(Audit.created_at)).group_by(Audit.tenant_id):
        last[tid] = stamp.replace(tzinfo=stamp.tzinfo or timezone.utc)
    for tid, uid, stamp in base.filter(Audit.created_at.between(start, end)).with_entities(
            Audit.tenant_id, Audit.actor_user_id, Audit.created_at):
        actors[tid].add(uid)
        days[tid].add(stamp.replace(tzinfo=stamp.tzinfo or timezone.utc).astimezone(tz).date())

    def counts(model):
        return dict(db.query(model.tenant_id, func.count(model.id)).filter(
            model.tenant_id.in_(commerce), model.created_at.between(start, end)
        ).group_by(model.tenant_id).all())
    quotes, sales = counts(Quote), counts(Sale)
    return [dict(id=t.id, name=t.name, percent=steps[t.id]['percent'], last=last.get(t.id),
                 users=len(actors[t.id]), days=len(days[t.id]),
                 quotes=quotes.get(t.id, 0) if t.id in commerce else None,
                 sales=sales.get(t.id, 0) if t.id in commerce else None) for t in tenants]

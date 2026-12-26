"""Read-only priorities. No prompts, external calls, state changes or money movement."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, or_

from core.utils import get_crm_timezone
from models import CommercePayment, CommercialReminder
from models import CommerceQuoteModel as Quote, CommerceSale as Sale, CustomerModel as Customer
from models import InteractionModel as Event, LeadModel as Lead

WEIGHTS = {'return': 35, 'after_visit': 74, 'expiry': 76}
WEIGHTS.update(meeting_soon=100, attended=95, overdue=90, payment_late=88,
               accepted=85, meeting=80, payment_today=78, follow_up=75,
               quote_idle=70, missed=65, idle=50, upcoming=40)


def utc(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)


def priority(reason, at=None, **fields):
    return dict(reason=reason, score=WEIGHTS[reason],
                at=utc(at).isoformat() if at else '', **fields)


def order(item):
    return -item['score'], item['at'], item.get('key', '')


def scheduled(at, meeting, now):
    when = utc(at)
    if meeting and now <= when <= now + timedelta(hours=1):
        return priority('meeting_soon', when)
    if when < now:
        return priority('overdue', when)
    return priority('meeting' if meeting else 'follow_up', when)


def payment(due, today):
    reason = 'payment_late' if due < today else 'payment_today' if due == today else 'upcoming'
    return priority(reason, due)


def accepted_quotes(db, tenant, now, contact=None):
    """Only a matching quote reference can attribute attendance to this sale."""
    cid = func.coalesce(Quote.customer_id, Lead.converted_customer_id)
    rows = db.query(Quote, Customer.full_legal_name, Lead.full_name, cid).select_from(Quote).outerjoin(
        Lead, (Lead.tenant_id == tenant) & (Lead.id == Quote.lead_id)
    ).outerjoin(Customer, (Customer.tenant_id == tenant) & (Customer.id == cid)
    ).outerjoin(Sale, (Sale.tenant_id == tenant) & (Sale.quote_id == Quote.id)
    ).filter(Quote.tenant_id == tenant, Quote.status == 'closed_won', Sale.id.is_(None),
             or_(Customer.status == 'ACTIVE', (cid.is_(None)) & Lead.stage.notin_(['LOST','CONVERTED'])))
    if contact:
        kind, key = contact
        rows = rows.filter(cid == key if kind == 'customer' else Quote.lead_id == key)
    rows = rows.all()
    if not rows:
        return []
    attended = set(db.query(Event.calendar_ref, Event.customer_id, Event.lead_id).filter(
        Event.tenant_id == tenant, Event.outcome == 'ATTENDED', Event.calendar_ref.like('quote/%'),
        Event.appointment_at >= now - timedelta(days=7), Event.appointment_at <= now).all())
    suggestions = []
    for q, customer, lead, customer_id in rows:
        ref = f'quote/{q.id}'
        visited = any((ref, c, l) in attended for c, l in
                      [(customer_id, q.lead_id), (customer_id, None), (None, q.lead_id)] if c or l)
        suggestions.append(dict(
            entity_type='accepted', entity_id=q.id, reference_code=q.quote_number,
            client_name=customer or lead, customer_id=customer_id, lead_id=q.lead_id,
            amount_cents=int(q.total_amount * 100), currency='MXN',
            **priority('attended' if visited else 'accepted', q.updated_at or q.created_at)))
    return suggestions


def missed_visits(db, tenant, now):
    """Suggest a rebooking only after the last interaction and without another appointment."""
    latest = db.query(Event.customer_id, func.max(Event.id).label('last_id')).filter(
        Event.tenant_id == tenant, Event.customer_id.isnot(None)).group_by(Event.customer_id).subquery()
    pending = db.query(Event.customer_id).filter(
        Event.tenant_id == tenant, Event.customer_id.isnot(None),
        Event.next_follow_up_at.isnot(None), Event.next_follow_up_type == 'MEETING')
    rows = db.query(Event, Customer).join(latest, Event.id == latest.c.last_id).join(
        Customer, (Customer.id == Event.customer_id) & (Customer.tenant_id == tenant)
    ).filter(Event.tenant_id == tenant, Customer.status == 'ACTIVE', Event.outcome == 'NO_SHOW',
             Event.appointment_at >= now-timedelta(days=7), Event.appointment_at <= now,
             Event.next_follow_up_at.is_(None), Event.customer_id.notin_(pending),
             or_(Event.calendar_ref.is_(None), ~Event.calendar_ref.like('re/%')))
    return [dict(entity_type='missed', entity_id=e.id, customer_id=c.id, client_name=c.full_legal_name,
                 **priority('missed', e.appointment_at)) for e, c in rows]


def reminder_rules(db, tenant):
    saved = db.get(CommercialReminder, tenant)
    if not saved:
        return dict(expiry_days=3, visit_days=14, return_days=90, revision=0)
    return dict(expiry_days=saved.expiry_days, visit_days=saved.visit_days,
                return_days=saved.return_days, revision=saved.revision)


def segment(reason):
    if reason in ('accepted', 'attended', 'expiry', 'quote_idle'):
        return 'quotes'
    if reason in ('missed', 'after_visit', 'return'):
        return 'recover'
    return None


def opportunities(db, tenant, now, today, data, extras, rules):
    """A single follow-up per customer or expiring quote. Match by IDs only."""
    inactive = now - timedelta(days=rules['return_days'])
    oldest = inactive - timedelta(days=90)
    busy = {x.get('customer_id') for group in ('due_today', 'collections_due', 'cooling_down')
            for x in data[group]}
    busy.update(x.get('customer_id') for x in extras)
    represented = {x['entity_id']: x for group in ('due_today', 'cooling_down')
                   for x in data[group] if x['entity_type'] == 'deal'}
    cid = func.coalesce(Quote.customer_id, Lead.converted_customer_id)
    open_quotes = db.query(Quote, cid, Customer.full_legal_name, Lead.full_name).select_from(Quote).outerjoin(
        Lead, (Lead.id == Quote.lead_id) & (Lead.tenant_id == tenant)
    ).outerjoin(Customer, (Customer.id == cid) & (Customer.tenant_id == tenant)).filter(
        Quote.tenant_id == tenant, Quote.status.in_(['quoted', 'follow_up']),
        or_(Customer.status == 'ACTIVE', (cid.is_(None)) & Lead.stage.notin_(['LOST','CONVERTED'])))
    scheduled_refs = {ref for ref, in db.query(Event.calendar_ref).filter(
        Event.tenant_id == tenant, Event.next_follow_up_at.isnot(None), Event.calendar_ref.like('quote/%'))}
    busy.update(key for key, in open_quotes.with_entities(cid).distinct())
    expiring = open_quotes.filter(Quote.valid_until.between(today, today+timedelta(days=rules['expiry_days'])))
    for q, customer, name, lead in expiring.order_by(Quote.valid_until, Quote.id):
        if q.id in represented:
            represented[q.id]['expires_soon'] = q.valid_until.isoformat()
            continue
        if f'quote/{q.id}' in scheduled_refs:
            continue
        extras.append(dict(entity_type='expiry', entity_id=q.id, customer_id=customer,
                           client_name=name or lead, lead_id=q.lead_id, reference_code=q.quote_number,
                           valid_until=q.valid_until.isoformat(), **priority('expiry', q.valid_until.isoformat())))

    # Ignore inactive contacts, future follow-ups and later activity, including converted leads.
    subject = func.coalesce(Event.customer_id, Lead.converted_customer_id)
    last = db.query(subject.label('cid'), func.max(Event.id).label('eid'),
                    func.max(Event.next_follow_up_at).label('pending')).outerjoin(
        Lead, (Lead.id == Event.lead_id) & (Lead.tenant_id == tenant)
    ).filter(Event.tenant_id == tenant, subject.isnot(None)).group_by(subject).subquery()
    purchases = db.query(Sale.customer_id.label('cid'), func.max(Sale.created_at).label('at')).filter(
        Sale.tenant_id == tenant, Sale.customer_id.isnot(None)).group_by(Sale.customer_id).subquery()
    recent_receipts = db.query(Sale.customer_id).join(
        CommercePayment, (CommercePayment.tenant_id == tenant) & (CommercePayment.sale_id == Sale.id)
    ).filter(Sale.tenant_id == tenant, Sale.customer_id.isnot(None),
             CommercePayment.created_at > inactive)
    rows = db.query(Customer, Event, purchases.c.at).outerjoin(last, last.c.cid == Customer.id).outerjoin(
        Event, (Event.id == last.c.eid) & (Event.tenant_id == tenant)).outerjoin(
        purchases, purchases.c.cid == Customer.id).filter(
        Customer.tenant_id == tenant, Customer.status == 'ACTIVE', last.c.pending.is_(None),
        or_(Event.outcome == 'ATTENDED', purchases.c.at.between(oldest, inactive)))
    recent = {key for key, in recent_receipts.distinct()}
    for customer, event, purchase in rows:
        if customer.id in busy or (event and (event.calendar_ref or '').startswith('re/')):
            continue
        visit = utc(event.appointment_at) if event and event.outcome == 'ATTENDED' and event.appointment_at else None
        if visit and now-timedelta(days=rules['visit_days']) <= visit <= now and (not purchase or utc(purchase) < visit):
            reason, at = 'after_visit', visit
        elif (customer.id not in recent and purchase and oldest <= utc(purchase) <= inactive
              and (not event or utc(event.created_at) <= utc(purchase))):
            reason, at = 'return', purchase
        else:
            continue
        extras.append(dict(entity_type='opportunity', entity_id=customer.id, customer_id=customer.id,
                           client_name=customer.full_legal_name, **priority(reason, at)))


def queue_priorities(db, tenant, data, now, today):
    extras = accepted_quotes(db, tenant, now) if 'COMMERCE' in data['enabled_modules'] else []
    extra_count = len(extras)
    accepted_cents = sum(x['amount_cents'] for x in extras)
    extras.extend(missed_visits(db,tenant,now))
    if 'COMMERCE' in data['enabled_modules']:
        data['reminders'] = reminder_rules(db, tenant)
        opportunities(db, tenant, now, today, data, extras, data['reminders'])
    ranking = []
    seen = set()
    for group in ('due_today', 'collections_due', 'cooling_down'):
        for item in data[group]:
            key = f"{item['entity_type']}:{item['entity_id']}"
            if key in seen:
                continue
            seen.add(key)
            if group == 'collections_due':
                rank = payment(item['due_date'], today.isoformat())
            elif group == 'cooling_down':
                rank = priority('quote_idle' if item['entity_type']=='deal' else 'idle', item.get('last_contact_at'))
            elif item.get('next_action_at'):
                rank = scheduled(item['next_action_at'], item.get('activity_type')=='MEETING', now)
            else:
                rank = priority('overdue' if item.get('overdue') else 'follow_up')
            if item.get('expires_soon') and rank['reason'] != 'overdue':
                rank = priority('expiry', item['expires_soon'])
            ranking.append(dict(key=key, expires_soon=item.get('expires_soon'), **rank))
    for item in extras:
        ranking.append(dict(key=f"{item['entity_type']}:{item['entity_id']}", reason=item['reason'],
                            score=item['score'], at=item['at']))
    ranking.sort(key=order)
    for item in ranking:
        item['segment'] = 'quotes' if item['key'].startswith('deal:') else segment(item['reason'])
    data['suggestions'] = extras
    data['priorities'] = ranking
    data['brief'] = dict(total=len(ranking), accepted=extra_count,
                         accepted_cents=accepted_cents,
                         overdue=sum(x['reason'] in ('overdue','payment_late') for x in ranking),
                         recover=sum(r['segment'] == 'recover' for r in ranking),
                         expiring=sum(r['reason'] == 'expiry' or bool(r.get('expires_soon')) for r in ranking),
                         first=ranking[0]['reason'] if ranking else None)
    return data


def next_action(db, tenant, profile, sales, now=None):
    """Score just this contact's records, without loading the organization's queue."""
    now = now or datetime.now(timezone.utc)
    local = now.astimezone(get_crm_timezone())
    today = local.date()
    lead = profile['kind']=='lead'
    if (lead and profile['state'] in ('LOST','CONVERTED')) or (not lead and profile['state']!='ACTIVE'):
        return None
    choices = []
    meetings = set()
    for a in profile['activity']:
        if a['follow'] and a['follow_type']=='MEETING':
            meetings.add(utc(a['follow']))
    if profile.get('meeting'):
        meetings.add(utc(profile['meeting']))
    for at in meetings:
        if at.astimezone(local.tzinfo).date() <= today:
            choices.append(dict(action='appointments', **scheduled(at, True, now)))
    if profile['activity'] and not meetings:
        last = profile['activity'][0]
        if (not last.get('estate') and last['outcome']=='NO_SHOW' and last['appointment_at'] and
                now-timedelta(days=7) <= utc(last['appointment_at']) <= now and not last['follow']):
            choices.append(dict(action='schedule', **priority('missed', last['appointment_at'])))
    if 'quotes' in profile:
        rules = reminder_rules(db, tenant)
        for q in accepted_quotes(db, tenant, now, (profile['kind'], profile['id'])):
            choices.append(dict(action='sale', id=q['entity_id'], code=q['reference_code'],
                                cents=q['amount_cents'], reason=q['reason'], score=q['score'], at=q['at']))
        for q in profile['quotes']:
            if q['status'] not in ('quoted','follow_up'):
                continue
            if q.get('valid_until') and today <= q['valid_until'] <= today+timedelta(days=rules['expiry_days']):
                choices.append(dict(action='quote', id=q['id'], code=q['code'],
                                    **priority('expiry', q['valid_until'].isoformat())))
                continue
            if q['follow']:
                at = utc(q['follow'])
                if at in meetings or at.astimezone(local.tzinfo).date() > today:
                    continue
                rank = scheduled(at, False, now)
            elif utc(q['updated']) <= now-timedelta(hours=72):
                rank = priority('quote_idle', q['updated'])
            else:
                continue
            choices.append(dict(action='quote', id=q['id'], code=q['code'], **rank))
        for sale in sales:
            if sale['balance'] <= 0:
                continue
            due = [r for r in sale['schedule'] if r['pending']>0 and
                   r['due'] <= (today+timedelta(days=2)).isoformat()]
            if due:
                choices.append(dict(action='payment', id=sale['id'], code=sale['number'],
                                    cents=sum(r['pending'] for r in due),
                                    **payment(due[0]['due'],today.isoformat())))
    calls = [utc(a['follow']) for a in profile['activity'] if a['follow'] and a['follow_type']=='CALL']
    if profile.get('next_action') and utc(profile['next_action']) not in meetings:
        calls.append(utc(profile['next_action']))
    if calls and min(calls).astimezone(local.tzinfo).date() <= today:
        choices.append(dict(action='call', **scheduled(min(calls), False, now)))
    return min(choices, key=order, default=None)

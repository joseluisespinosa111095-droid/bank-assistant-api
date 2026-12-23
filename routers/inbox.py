"""Team correspondence. No automatic delivery or provider receipts."""
import re
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import and_, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from dependencies.auth import require_module, require_roles, verify_csrf
from dependencies.db import get_db
from models import (CustomerModel as Customer, LeadModel as Lead, UserModel as User,
                    InboxThread as Thread, InboxMessage as Message, InboxTemplate as Template)
from services.audit import record_audit_event

router = APIRouter(prefix="/api/inbox", dependencies=[Depends(require_module("CORE")), Depends(verify_csrf)])
team = require_roles("OWNER_ADMIN", "CREDIT_ADVISOR", "SALES_AGENT", "OPERATIONS_OFFICER")
admin = require_roles("OWNER_ADMIN")
Channel = Literal["whatsapp", "email", "instagram", "messenger"]
State = Literal["pending", "open", "resolved"]
Kind = Literal["customer", "lead"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Content(Input):
    body: str = Field(min_length=1, max_length=3000)


class Entry(Content):
    kind: Kind
    contact_id: int = Field(gt=0)
    channel: Channel
    direction: Literal["incoming", "outgoing", "note"]
    request_key: UUID
    thread_id: int | None = Field(default=None, gt=0)


class Change(Input):
    state: State
    last_id: int = Field(gt=0)


class Pattern(Content):
    name: str = Field(min_length=1, max_length=80)
    channel: Literal["whatsapp", "email", "both"]

    @field_validator("body")
    @classmethod
    def known_fields(cls, value):
        rest = re.sub(r"{{(cliente|negocio|servicio|fecha|hora)}}", "", value)
        if "{" in rest or "}" in rest:
            raise ValueError("Unknown variable")
        return value


def find(db, user, model, key, lock=False):
    query = db.query(model).filter_by(id=key, tenant_id=user.tenant_id)
    item = (query.with_for_update() if lock else query).first()
    if not item:
        raise HTTPException(404, "Not found")
    return item


def save(db, user, action, item):
    try:
        db.flush()
        record_audit_event(db, action, item.__tablename__, "SUCCESS", actor=user,
                           resource_id=str(item.id), commit=False)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Conflict")


def contact(db, user, kind, key):
    if kind == "lead":
        lead = find(db, user, Lead, key)
        if not lead.converted_customer_id:
            return dict(kind=kind, id=key, name=lead.full_name, phone=lead.phone_primary,
                        email=lead.email, state=lead.stage)
        key = lead.converted_customer_id
    c = find(db, user, Customer, key)
    return dict(kind="customer", id=key, name=c.full_legal_name, phone=c.phone_primary,
                email=c.email, state=c.status)


def person(db, user, thread):
    return contact(db, user, "customer" if thread.customer_id else "lead",
                   thread.customer_id or thread.lead_id)


def stamp(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


@router.get("/threads")
def threads(search: str = Query("", max_length=120), state: State | None = None,
            channel: Channel | None = None, page: int = Query(1, ge=1, le=100000),
            user: User = Depends(team), db: Session = Depends(get_db)):
    t = user.tenant_id
    latest = select(func.max(Message.id)).where(
        Message.tenant_id == t, Message.thread_id == Thread.id).correlate(Thread).scalar_subquery()
    name = func.coalesce(Customer.full_legal_name, Lead.full_name)
    q = db.query(Thread, name, Message.body).outerjoin(
        Lead, and_(Lead.id == Thread.lead_id, Lead.tenant_id == t)).outerjoin(
        Customer, and_(Customer.id == func.coalesce(Thread.customer_id, Lead.converted_customer_id),
                       Customer.tenant_id == t)).join(
        Message, and_(Message.id == latest, Message.tenant_id == t)).filter(Thread.tenant_id == t)
    if state:
        q = q.filter(Thread.state == state)
    if channel:
        q = q.filter(Thread.channel == channel)
    if term := search.strip():
        q = q.filter(name.icontains(term, autoescape=True))
    rows = q.order_by(Thread.updated.desc(), Thread.id.desc()).offset((page-1)*30).limit(31).all()
    return dict(more=len(rows)>30, items=[
        dict(id=r.id, channel=r.channel, name=n, state=r.state, updated=stamp(r.updated), preview=b[:140])
        for r,n,b in rows[:30]])


@router.get("/contacts/{kind}/{key}")
def history(kind: Kind, key: int, user: User = Depends(team), db: Session = Depends(get_db)):
    p = contact(db, user, kind, key)
    match = Thread.lead_id == key
    if p["kind"] == "customer":
        linked = select(Lead.id).where(Lead.tenant_id == user.tenant_id, Lead.converted_customer_id == p["id"])
        match = (Thread.customer_id == p["id"]) | Thread.lead_id.in_(linked)
    rows = db.query(Thread).filter(Thread.tenant_id == user.tenant_id, match).order_by(Thread.updated.desc())
    return dict(person=p, threads=[dict(id=r.id, channel=r.channel, state=r.state,
                                      updated=stamp(r.updated)) for r in rows])


@router.get("/threads/{key}")
def detail(key: int, before: int | None = Query(None, gt=0),
           user: User = Depends(team), db: Session = Depends(get_db)):
    r = find(db, user, Thread, key)
    q = db.query(Message, User.full_name).join(
        User, and_(User.tenant_id == user.tenant_id, User.id == Message.author_id)
    ).filter(Message.tenant_id == user.tenant_id, Message.thread_id == key)
    if before:
        q = q.filter(Message.id < before)
    rows = q.order_by(Message.id.desc()).limit(51).all()
    return dict(id=r.id, person=person(db,user,r), channel=r.channel, state=r.state, more=len(rows)>50,
                messages=[dict(id=m.id, body=m.body, direction=m.direction, author=a, created=stamp(m.created))
                          for m,a in reversed(rows[:50])])


@router.post("/messages")
def append(data: Entry, user: User = Depends(team), db: Session = Depends(get_db)):
    p = contact(db, user, data.kind, data.contact_id)
    tenant = user.tenant_id
    if data.thread_id:
        r = find(db, user, Thread, data.thread_id, True)
        if r.channel != data.channel or person(db,user,r) != p:
            raise HTTPException(409, "Refresh contact")
    else:
        field = Thread.customer_id if p["kind"] == "customer" else Thread.lead_id
        r = db.query(Thread).filter(Thread.tenant_id == tenant, Thread.channel == data.channel,
                                    field == p["id"]).with_for_update().first()
    old = db.query(Message).filter_by(tenant_id=tenant, request_key=str(data.request_key)).first()
    if old:
        if (r and old.thread_id == r.id and old.author_id == user.id and
                old.direction == data.direction and old.body == data.body):
            return dict(id=r.id)
        raise HTTPException(409, "Different request")
    now = datetime.now(timezone.utc)
    if not r:
        r = Thread(tenant_id=tenant, channel=data.channel, state="open", **{p["kind"]+"_id":p["id"]})
        db.add(r)
    if data.direction != "note":
        r.state = "pending" if data.direction == "incoming" else "open"
    r.updated = now
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Reload conversation")
    key = r.id
    m = Message(tenant_id=tenant, thread_id=key, author_id=user.id, body=data.body,
                created=now, request_key=str(data.request_key), direction=data.direction)
    db.add(m)
    save(db,user,"INBOX_LOG",m)
    return dict(id=key)


@router.patch("/threads/{key}")
def change(key: int, data: Change, user: User = Depends(team), db: Session = Depends(get_db)):
    r = find(db, user, Thread, key, True)
    if db.query(func.max(Message.id)).filter_by(tenant_id=user.tenant_id, thread_id=key).scalar() != data.last_id:
        raise HTTPException(409, "New messages")
    r.state = data.state
    save(db,user,"INBOX_STATE",r)
    return dict(id=key)


@router.get("/templates")
def templates(user: User = Depends(team), db: Session = Depends(get_db)):
    rows = db.query(Template).filter_by(tenant_id=user.tenant_id).order_by(Template.name)
    return dict(business=user.tenant.name, items=[
        dict(id=r.id, name=r.name, channel=r.channel, body=r.body) for r in rows])


@router.post("/templates")
def create(data: Pattern, user: User = Depends(admin), db: Session = Depends(get_db)):
    item = Template(tenant_id=user.tenant_id, **data.model_dump())
    db.add(item)
    save(db,user,"INBOX_TEMPLATE_CREATE",item)
    return dict(id=item.id)


@router.put("/templates/{key}")
def update(key: int, data: Pattern, user: User = Depends(admin), db: Session = Depends(get_db)):
    item = find(db,user,Template,key,True)
    item.name, item.body, item.channel = data.name, data.body, data.channel
    save(db,user,"INBOX_TEMPLATE_UPDATE",item)
    return dict(id=key)


@router.delete("/templates/{key}")
def remove(key: int, user: User = Depends(admin), db: Session = Depends(get_db)):
    item = find(db,user,Template,key,True)
    db.delete(item)
    save(db,user,"INBOX_TEMPLATE_DELETE",item)
    return dict(id=key)


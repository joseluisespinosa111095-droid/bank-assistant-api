"""Allowlisted WhatsApp Cloud API test senders. No CRM contact matching."""
import hashlib
import hmac
import json
import os
import re
from datetime import datetime, timezone
from uuid import uuid4

import requests
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from dependencies.auth import require_module, require_roles, verify_csrf
from dependencies.db import get_db
from models import TenantModel, UserModel, WhatsAppPilotMessage as Message
from services.audit import record_audit_event
from services.modules import is_module_enabled

router = APIRouter(prefix="/api/wa-pilot")
owner = require_roles("OWNER_ADMIN")
core = Depends(require_module("CORE"))
rank = {"pending": 0, "unknown": 1, "accepted": 2, "sent": 3, "failed": 4,
        "delivered": 5, "read": 6}


def settings():
    """Server secret, one binding per tenant and Meta sender. Invalid config fails closed."""
    if os.getenv("WA_PILOT_ENABLED") != "true":
        return {}
    secret = os.getenv("WA_APP_SECRET", "")
    verify = os.getenv("WA_VERIFY_TOKEN", "")
    if min(len(secret), len(verify)) < 24 or secret == verify:
        return {}
    result = {}
    try:
        rows = json.loads(os.environ["WA_PILOT_BINDINGS"])
        if not isinstance(rows, list):
            return {}
        for row in rows:
            tid, phone, account, peer = (row[k] for k in ("tenant_id","phone_id","waba_id","peer"))
            if (type(tid) is not int or tid <= 0 or tid in result or
                    not re.fullmatch(r"[1-9][0-9]{7,14}",peer) or
                    not all(re.fullmatch(r"[0-9]{5,24}", x) for x in (phone,account)) or
                    any(x["phone_id"] == phone for x in result.values())):
                return {}
            binding = hashlib.sha256(f"{tid}:{phone}:{account}:{peer}".encode()).hexdigest()
            result[tid] = dict(row, binding=binding)
    except (KeyError, ValueError, TypeError):
        return {}
    return result


def can_send(cfg):
    return bool(os.getenv("WA_PILOT_SEND") == "true" and cfg.get("send") is True
                and isinstance(cfg.get("token"),str) and cfg["token"].strip()
                and re.fullmatch(r"v[0-9]{2}\.0", os.getenv("WA_GRAPH_VERSION","")))


def now():
    return datetime.now(timezone.utc)


def utc(dt):
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def scope(db, cfg):
    return db.query(Message).filter_by(tenant_id=cfg["tenant_id"], binding=cfg["binding"])


def latest(db,cfg):
    return scope(db,cfg).filter_by(state="received").order_by(Message.created.desc(), Message.id.desc()).first()


def eligible(db,cfg,m):
    return (m is not None and 0 <= (now()-utc(m.created)).total_seconds() < 86400
            and not scope(db,cfg).filter_by(reply_to=m.id).first())


@router.get("", dependencies=[core])
def status(response: Response, user: UserModel = Depends(owner), db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    cfg = settings().get(user.tenant_id)
    if not cfg:
        return dict(enabled=False)
    rows = scope(db,cfg).order_by(Message.created.desc(),Message.id.desc()).limit(50).all()
    m = latest(db,cfg)
    return dict(enabled=True, sending=can_send(cfg), peer=cfg["peer"][-4:],
                reply_to=m.id if can_send(cfg) and eligible(db,cfg,m) else None,
                items=[dict(id=x.id, state=x.state, body=x.body, created=utc(x.created))
                       for x in reversed(rows)])


@router.get("/webhook")
def handshake(request: Request):
    q = request.query_params
    # Meta includes the verification token in the URL. Omit it from server access logs.
    request.scope["query_string"] = b""
    challenge = q.get("hub.challenge","")
    if (not settings() or q.get("hub.mode") != "subscribe" or not challenge or len(challenge)>512
            or not hmac.compare_digest(q.get("hub.verify_token","").encode(),
                                       os.environ["WA_VERIFY_TOKEN"].encode())):
        raise HTTPException(403)
    return PlainTextResponse(challenge, headers={"Cache-Control":"no-store"})


async def signed_body(request: Request):
    if not settings():
        raise HTTPException(404)
    raw = bytearray()
    async for part in request.stream():
        if len(raw)+len(part)>1048576:
            raise HTTPException(413)
        raw.extend(part)
    signature = hmac.new(os.environ["WA_APP_SECRET"].encode(), raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(("sha256="+signature).encode(),
                               request.headers.get("x-hub-signature-256","").encode()):
        raise HTTPException(403)
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        raise HTTPException(400)
    if not isinstance(data,dict) or data.get("object") != "whatsapp_business_account":
        raise HTTPException(400)
    return data


def objects(d,key):
    values = d.get(key)
    return (v for v in values if isinstance(v,dict)) if isinstance(values,list) else ()


def valid_id(value):
    return isinstance(value,str) and 0<len(value)<=512 and "\x00" not in value


def receive(db,cfg,msg):
    if msg.get("from") != cfg["peer"] or msg.get("type") != "text" or not valid_id(msg.get("id")):
        return
    text = msg.get("text")
    body = text.get("body") if isinstance(text,dict) else None
    if not isinstance(body,str) or not body.strip() or len(body)>4096 or "\x00" in body:
        return
    try:
        created = datetime.fromtimestamp(int(msg["timestamp"]),timezone.utc)
    except (ValueError, TypeError, KeyError, OverflowError, OSError):
        return
    if (created-now()).total_seconds()>60:
        return
    try:
        with db.begin_nested():
            db.add(Message(tenant_id=cfg["tenant_id"],binding=cfg["binding"],
                           provider_id=msg["id"], correlation=str(uuid4()),
                           body=body,state="received",created=created))
    except IntegrityError:
        if not scope(db,cfg).filter_by(provider_id=msg["id"]).first():
            raise


def delivery(db,cfg,event):
    mid, state = event.get("id"), event.get("status")
    if (event.get("recipient_id") != cfg["peer"] or not valid_id(mid)
            or state not in ("sent","delivered","read","failed")):
        return
    q = scope(db,cfg).filter(Message.reply_to.isnot(None)).with_for_update()
    trace = event.get("biz_opaque_callback_data")
    item = q.filter_by(correlation=trace).first() if valid_id(trace) else q.filter_by(provider_id=mid).first()
    if item and item.provider_id in (None,mid) and rank[state]>rank[item.state]:
        item.provider_id, item.state = mid, state
        db.flush()


@router.post("/webhook")
def webhook(data: dict = Depends(signed_body), db: Session = Depends(get_db)):
    bindings = {c["phone_id"]: c for c in settings().values()}
    for entry in objects(data,"entry"):
        for change in objects(entry,"changes"):
            value = change.get("value")
            if change.get("field")!="messages" or not isinstance(value,dict) or value.get("messaging_product")!="whatsapp":
                continue
            meta = value.get("metadata")
            cfg = bindings.get(str(meta.get("phone_number_id"))) if isinstance(meta,dict) else None
            if not cfg or cfg["waba_id"]!=entry.get("id"):
                continue
            if not is_module_enabled(db, cfg["tenant_id"], "CORE"):
                continue
            if not db.query(TenantModel).filter_by(id=cfg["tenant_id"],is_active=True).first():
                continue
            for msg in objects(value,"messages"):
                receive(db,cfg,msg)
            for event in objects(value,"statuses"):
                delivery(db,cfg,event)
    db.commit()
    return {"ok":True}


class Reply(BaseModel):
    model_config = ConfigDict(extra="forbid",str_strip_whitespace=True)
    reply_to: int = Field(gt=0)
    body: str = Field(min_length=1,max_length=1000)
    confirm: bool


def submit(cfg,body,trace):
    try:
        version = os.environ["WA_GRAPH_VERSION"]
        res = requests.post(f"https://graph.facebook.com/{version}/{cfg['phone_id']}/messages",
            headers={"Authorization":"Bearer "+cfg["token"]},
            json={"messaging_product":"whatsapp","to":cfg["peer"],"type":"text",
                  "text":{"body":body,"preview_url":False},"biz_opaque_callback_data":trace},
            allow_redirects=False, timeout=(3,8))
        if 400 <= res.status_code < 500:
            return "failed",None
        if 200 <= res.status_code < 300:
            mid = res.json()["messages"][0]["id"]
            if valid_id(mid):
                return "accepted",mid
    except (requests.RequestException,ValueError,KeyError,IndexError,TypeError):
        pass
    return "unknown",None


@router.post("/reply", dependencies=[core, Depends(verify_csrf)])
def reply(data: Reply, user: UserModel = Depends(owner), db: Session = Depends(get_db)):
    cfg = settings().get(user.tenant_id)
    if not cfg or not can_send(cfg) or not data.confirm:
        raise HTTPException(403)
    m = latest(db,cfg)
    if not eligible(db,cfg,m) or m.id!=data.reply_to:
        raise HTTPException(409,"Refresh pilot")
    trace = str(uuid4())
    item = Message(tenant_id=user.tenant_id,binding=cfg["binding"],body=data.body,
                   correlation=trace,reply_to=m.id,created=now(),state="pending")
    db.add(item)
    try:
        db.flush()
        record_audit_event(db,"WA_PILOT_REPLY","wa_pilot_messages","SUCCESS",actor=user,
                           resource_id=str(item.id), details={"stage":"reserved"},commit=False)
        # Reserve once before network I/O. Never retry a possibly accepted message.
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409,"Refresh pilot")
    state,mid = submit(cfg,data.body,trace)
    item = scope(db,cfg).filter_by(correlation=trace).populate_existing().with_for_update().one()
    if item.state=="pending":
        item.state,item.provider_id=state,mid
    result = item.state
    db.commit()
    return dict(state=result)


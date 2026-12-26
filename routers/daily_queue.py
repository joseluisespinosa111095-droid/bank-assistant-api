from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from core.config import logger
from core.security import get_client_ip
from dependencies.auth import request_module_codes, require_commercial_tenant, require_module, require_roles, verify_csrf
from dependencies.db import get_db
from models import UserModel, TenantModel, CommercialReminder
from pydantic import BaseModel, ConfigDict, Field
from services.intelligence import reminder_rules
from schemas.daily_queue import DailyQueueResultRequest, DailyQueueWhatsAppEventRequest
from services.audit import record_audit_event
from services.daily_queue import (
    DailyQueueError,
    DailyQueueModuleForbiddenError,
    execute_nudge,
    get_daily_queue,
    record_follow_up_result,
    record_whatsapp_event,
)
from services.whatsapp_helper import (
    WHATSAPP_EVENT_OPEN_REQUESTED,
    WHATSAPP_EVENT_PREPARED,
    WHATSAPP_EVENT_SEND_CONFIRMED,
)

router = APIRouter()
require_core_module = require_module("CORE")


def _raise_queue_http_error(
    db: Session,
    exc: DailyQueueError,
    *,
    current_user: UserModel,
    ip: str,
    entity_type: str,
    entity_id: int,
):
    db.rollback()
    if isinstance(exc, DailyQueueModuleForbiddenError):
        record_audit_event(
            db,
            "MODULE_ACCESS_DENIED",
            "module",
            "DENIED",
            actor=current_user,
            resource_id=exc.module_code,
            ip_address=ip,
            details={"entity_type": entity_type, "entity_id": entity_id},
            commit=True,
        )
    raise HTTPException(status_code=exc.status_code, detail=exc.message)


class ReminderInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    expiry_days: int = Field(ge=0, le=30)
    visit_days: int = Field(ge=1, le=30)
    return_days: int = Field(ge=30, le=365)
    revision: int = Field(ge=0)


@router.post("/api/daily-queue/reminders", dependencies=[
    Depends(verify_csrf), Depends(require_core_module), Depends(require_module("COMMERCE"))])
def set_reminders(payload: ReminderInput, db: Session = Depends(get_db),
                  user: UserModel = Depends(require_roles("OWNER_ADMIN"))):
    tenant = user.tenant_id
    db.query(TenantModel).filter_by(id=tenant).with_for_update().one()
    before = reminder_rules(db, tenant)
    if before["revision"] != payload.revision:
        raise HTTPException(409, "Actualiza Tu Día antes de guardar los cambios.")
    changes = payload.model_dump()
    changes["revision"] += 1
    db.merge(CommercialReminder(tenant_id=tenant, **changes))
    record_audit_event(db, "COMMERCIAL_REMINDERS_UPDATED", "tenant", "SUCCESS", actor=user,
                       resource_id=str(tenant), details={"before": before, "after": changes}, commit=False)
    db.commit()
    return changes


@router.get("/api/daily-queue", dependencies=[Depends(require_core_module)])
def fetch_daily_queue(
    brief: bool = False,
    current_user: UserModel = Depends(require_commercial_tenant),
    db: Session = Depends(get_db),
    enabled: list[str] = Depends(request_module_codes),
):
    data = get_daily_queue(db, tenant_id=current_user.tenant_id, viewer=current_user,
                           enabled_modules=enabled)
    return data["brief"] if brief else data


@router.post(
    "/api/daily-queue/{entity_type}/{entity_id}/nudge",
    dependencies=[Depends(verify_csrf), Depends(require_core_module)],
)
def post_daily_queue_nudge(
    entity_type: str,
    entity_id: int,
    request: Request,
    current_user: UserModel = Depends(
        require_roles("OWNER_ADMIN", "SALES_AGENT", "CREDIT_ADVISOR", "OPERATIONS_OFFICER")
    ),
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    if entity_type.strip().lower() in ("lead", "broker_case", "deal", "commerce_quote") and current_user.role == "OPERATIONS_OFFICER":
        raise HTTPException(
            status_code=403,
            detail="OPERATIONS_OFFICER cannot send sales nudges for leads, quotes, or broker cases.",
        )

    try:
        payload = execute_nudge(
            db,
            tenant_id=current_user.tenant_id,
            user=current_user,
            entity_type=entity_type,
            entity_id=entity_id,
            ip_address=ip,
        )
        record_audit_event(
            db,
            "DAILY_QUEUE_NUDGE_LOGGED",
            payload["entity_type"],
            "SUCCESS",
            actor=current_user,
            resource_id=str(entity_id),
            ip_address=ip,
            details={
                "event": payload.get("event", WHATSAPP_EVENT_OPEN_REQUESTED),
                "cadence_step": payload["cadence_step"],
                "has_whatsapp_url": bool(payload["whatsapp_url"]),
            },
            commit=False,
        )
        db.commit()
        return payload
    except DailyQueueError as exc:
        _raise_queue_http_error(
            db, exc, current_user=current_user, ip=ip, entity_type=entity_type, entity_id=entity_id
        )
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        logger.exception("Failed to generate daily-queue nudge")
        raise HTTPException(status_code=500, detail="Could not generate follow-up nudge.")


@router.post(
    "/api/daily-queue/{entity_type}/{entity_id}/whatsapp-event",
    dependencies=[Depends(verify_csrf), Depends(require_core_module)],
)
def post_daily_queue_whatsapp_event(
    entity_type: str,
    entity_id: int,
    body: DailyQueueWhatsAppEventRequest,
    request: Request,
    current_user: UserModel = Depends(
        require_roles("OWNER_ADMIN", "SALES_AGENT", "CREDIT_ADVISOR", "OPERATIONS_OFFICER")
    ),
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    if entity_type.strip().lower() in ("lead", "broker_case", "deal", "commerce_quote") and current_user.role == "OPERATIONS_OFFICER":
        raise HTTPException(
            status_code=403,
            detail="OPERATIONS_OFFICER cannot record sales WhatsApp events for leads, quotes, or broker cases.",
        )

    audit_event_map = {
        WHATSAPP_EVENT_PREPARED: "WHATSAPP_PREPARED",
        WHATSAPP_EVENT_OPEN_REQUESTED: "WHATSAPP_OPEN_REQUESTED",
        WHATSAPP_EVENT_SEND_CONFIRMED: "WHATSAPP_SEND_CONFIRMED",
    }

    try:
        payload = record_whatsapp_event(
            db,
            tenant_id=current_user.tenant_id,
            user=current_user,
            entity_type=entity_type,
            entity_id=entity_id,
            event_type=body.event,
            message_text=body.message,
            ip_address=ip,
        )
        # Deal events already record WHATSAPP_* audit inside services.commerce.mark_quote_whatsapp_event
        if payload["entity_type"] != "deal":
            record_audit_event(
                db,
                audit_event_map.get(payload["event"], "WHATSAPP_EVENT"),
                payload["entity_type"],
                "SUCCESS",
                actor=current_user,
                resource_id=str(entity_id),
                ip_address=ip,
                details={
                    "event": payload["event"],
                    "cadence_step": payload["cadence_step"],
                    "has_whatsapp_url": bool(payload["whatsapp_url"]),
                },
                commit=False,
            )
        db.commit()
        return payload
    except DailyQueueError as exc:
        _raise_queue_http_error(
            db, exc, current_user=current_user, ip=ip, entity_type=entity_type, entity_id=entity_id
        )
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        logger.exception("Failed to record daily-queue WhatsApp event")
        raise HTTPException(status_code=500, detail="Could not record WhatsApp event.")


@router.post(
    "/api/daily-queue/{entity_type}/{entity_id}/result",
    dependencies=[Depends(verify_csrf), Depends(require_core_module)],
)
def post_daily_queue_result(
    entity_type: str,
    entity_id: int,
    payload: DailyQueueResultRequest,
    request: Request,
    current_user: UserModel = Depends(
        require_roles("OWNER_ADMIN", "SALES_AGENT", "CREDIT_ADVISOR", "OPERATIONS_OFFICER")
    ),
    db: Session = Depends(get_db),
):
    ip = get_client_ip(request)
    if entity_type.strip().lower() in ("lead", "broker_case", "deal", "commerce_quote") and current_user.role == "OPERATIONS_OFFICER":
        raise HTTPException(
            status_code=403,
            detail="OPERATIONS_OFFICER cannot record follow-up results for leads, quotes, or broker cases.",
        )

    try:
        res = record_follow_up_result(
            db,
            tenant_id=current_user.tenant_id,
            user=current_user,
            entity_type=entity_type,
            entity_id=entity_id,
            note=payload.note,
            channel=payload.channel,
            next_action_at=payload.next_action_at,
            next_action_note=payload.next_action_note,
            stage=payload.stage,
            lost_reason=payload.lost_reason,
            interaction_id=payload.interaction_id,
            ip_address=ip,
        )
        record_audit_event(
            db,
            "DAILY_QUEUE_RESULT_LOGGED",
            res["entity_type"],
            "SUCCESS",
            actor=current_user,
            resource_id=str(entity_id),
            ip_address=ip,
            details={"channel": res["channel"], "stage": res["stage"] or "N/A"},
            commit=False,
        )
        db.commit()
        return res
    except DailyQueueError as exc:
        _raise_queue_http_error(
            db, exc, current_user=current_user, ip=ip, entity_type=entity_type, entity_id=entity_id
        )
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        logger.exception("Failed to record daily-queue follow-up result")
        raise HTTPException(status_code=500, detail="Could not record follow-up result.")

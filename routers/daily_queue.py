from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from core.config import logger
from core.security import get_client_ip
from dependencies.auth import require_commercial_tenant, require_module, require_roles, verify_csrf
from dependencies.db import get_db
from models import UserModel
from schemas.daily_queue import DailyQueueResultRequest
from services.audit import record_audit_event
from services.daily_queue import (
    DailyQueueError,
    DailyQueueModuleForbiddenError,
    execute_nudge,
    get_daily_queue,
    record_follow_up_result,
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


@router.get("/api/daily-queue", dependencies=[Depends(require_core_module)])
def fetch_daily_queue(
    current_user: UserModel = Depends(require_commercial_tenant),
    db: Session = Depends(get_db),
):
    return get_daily_queue(db, tenant_id=current_user.tenant_id)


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
        )
        record_audit_event(
            db,
            "DAILY_QUEUE_NUDGE_LOGGED",
            payload["entity_type"],
            "SUCCESS",
            actor=current_user,
            resource_id=str(entity_id),
            ip_address=ip,
            details={"cadence_step": payload["cadence_step"], "has_whatsapp_url": bool(payload["whatsapp_url"])},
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

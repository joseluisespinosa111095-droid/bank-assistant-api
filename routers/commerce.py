from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy.orm import Session

from core.config import logger
from core.security import get_client_ip
from dependencies.auth import require_module, require_roles, verify_csrf
from dependencies.db import get_db
from models import UserModel, CommerceItemModel
from schemas.commerce import (
    CommerceItemCreateRequest,
    CommerceItemUpdateRequest,
    CommerceQuoteCreateRequest,
    CommerceQuoteUpdateRequest,
    CommerceQuoteWhatsAppEventRequest,
)
from services.commerce import (
    CommerceNotFoundError,
    CommerceServiceError,
    CommerceValidationError,
    create_commerce_item,
    create_commerce_quote,
    deactivate_commerce_item,
    get_commerce_quote,
    get_commerce_summary,
    list_commerce_items,
    list_commerce_quotes,
    mark_quote_whatsapp_event,
    update_commerce_item,
    update_commerce_quote,
)

router = APIRouter()
require_commerce_module = require_module("COMMERCE")


def _raise_http_for_commerce_error(exc: CommerceServiceError) -> None:
    if isinstance(exc, CommerceNotFoundError):
        raise HTTPException(status_code=404, detail=exc.message)
    if isinstance(exc, CommerceValidationError):
        raise HTTPException(status_code=422, detail=exc.message)
    raise HTTPException(status_code=400, detail=exc.message)


# =========================================================================
# RESUMEN EJECUTIVO (/api/commerce/summary)
# =========================================================================
@router.get("/api/commerce/summary", dependencies=[Depends(require_commerce_module)])
def api_get_commerce_summary(
    recent_limit: int = Query(default=5, ge=1, le=20),
    current_user: UserModel = Depends(
        require_roles("OWNER_ADMIN", "SALES_AGENT", "CREDIT_ADVISOR", "OPERATIONS_OFFICER")
    ),
    db: Session = Depends(get_db),
):
    try:
        return get_commerce_summary(db, current_user.tenant_id, recent_limit=recent_limit)
    except CommerceServiceError as exc:
        _raise_http_for_commerce_error(exc)


# =========================================================================
# CATALOGO LIGERO (/api/commerce/items)
# =========================================================================
@router.get("/api/commerce/items/{item_id}/photo", dependencies=[Depends(require_commerce_module)])
def catalog_photo(item_id: int, db: Session = Depends(get_db),
                  current_user: UserModel = Depends(require_roles(
                      "OWNER_ADMIN", "SALES_AGENT", "CREDIT_ADVISOR", "OPERATIONS_OFFICER"))):
    data = db.query(CommerceItemModel.photo).filter_by(
        tenant_id=current_user.tenant_id, id=item_id, is_active=True).scalar()
    if not data:
        raise HTTPException(status_code=404, detail="Foto no disponible.")
    return Response(content=bytes(data), media_type="image/jpeg", headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.get("/api/commerce/items", dependencies=[Depends(require_commerce_module)])
def api_list_commerce_items(
    include_inactive: bool = Query(default=False),
    item_type: Optional[str] = Query(default=None, max_length=20),
    search: Optional[str] = Query(default=None, max_length=120),
    current_user: UserModel = Depends(
        require_roles("OWNER_ADMIN", "SALES_AGENT", "CREDIT_ADVISOR", "OPERATIONS_OFFICER")
    ),
    db: Session = Depends(get_db),
):
    try:
        return list_commerce_items(
            db,
            current_user.tenant_id,
            include_inactive=include_inactive,
            item_type=item_type,
            search=search,
        )
    except CommerceServiceError as exc:
        _raise_http_for_commerce_error(exc)


@router.post(
    "/api/commerce/items",
    status_code=201,
    dependencies=[Depends(verify_csrf), Depends(require_commerce_module)],
)
def api_create_commerce_item(
    payload: CommerceItemCreateRequest,
    request: Request,
    current_user: UserModel = Depends(require_roles("OWNER_ADMIN", "SALES_AGENT", "CREDIT_ADVISOR")),
    db: Session = Depends(get_db),
):
    try:
        return create_commerce_item(
            db,
            current_user.tenant_id,
            current_user,
            name=payload.name,
            item_type=payload.item_type,
            unit_price=payload.unit_price,
            description=payload.description,
            photo_base64=payload.photo_base64,
            ip_address=get_client_ip(request),
        )
    except CommerceServiceError as exc:
        db.rollback()
        _raise_http_for_commerce_error(exc)
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        logger.exception("Failed to create commerce catalog item")
        raise HTTPException(status_code=500, detail="Could not create catalog item.")


@router.patch(
    "/api/commerce/items/{item_id}",
    dependencies=[Depends(verify_csrf), Depends(require_commerce_module)],
)
def api_update_commerce_item(
    item_id: int,
    payload: CommerceItemUpdateRequest,
    request: Request,
    current_user: UserModel = Depends(require_roles("OWNER_ADMIN", "SALES_AGENT", "CREDIT_ADVISOR")),
    db: Session = Depends(get_db),
):
    try:
        return update_commerce_item(
            db,
            current_user.tenant_id,
            current_user,
            item_id,
            name=payload.name,
            item_type=payload.item_type,
            unit_price=payload.unit_price,
            description=payload.description,
            photo_base64=payload.photo_base64,
            is_active=payload.is_active,
            fields_set=payload.model_fields_set,
            ip_address=get_client_ip(request),
        )
    except CommerceServiceError as exc:
        db.rollback()
        _raise_http_for_commerce_error(exc)
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        logger.exception("Failed to update commerce catalog item")
        raise HTTPException(status_code=500, detail="Could not update catalog item.")


@router.delete(
    "/api/commerce/items/{item_id}",
    dependencies=[Depends(verify_csrf), Depends(require_commerce_module)],
)
def api_delete_commerce_item(
    item_id: int,
    request: Request,
    current_user: UserModel = Depends(require_roles("OWNER_ADMIN", "SALES_AGENT", "CREDIT_ADVISOR")),
    db: Session = Depends(get_db),
):
    try:
        return deactivate_commerce_item(
            db,
            current_user.tenant_id,
            current_user,
            item_id,
            ip_address=get_client_ip(request),
        )
    except CommerceServiceError as exc:
        db.rollback()
        _raise_http_for_commerce_error(exc)
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        logger.exception("Failed to deactivate commerce catalog item")
        raise HTTPException(status_code=500, detail="Could not deactivate catalog item.")


# =========================================================================
# COTIZACIONES (/api/commerce/quotes)
# =========================================================================
@router.get("/api/commerce/quotes", dependencies=[Depends(require_commerce_module)])
def api_list_commerce_quotes(
    status: Optional[str] = Query(default=None, max_length=20),
    search: Optional[str] = Query(default=None, max_length=120),
    current_user: UserModel = Depends(
        require_roles("OWNER_ADMIN", "SALES_AGENT", "CREDIT_ADVISOR", "OPERATIONS_OFFICER")
    ),
    db: Session = Depends(get_db),
):
    try:
        return list_commerce_quotes(
            db,
            current_user.tenant_id,
            status=status,
            search=search,
        )
    except CommerceServiceError as exc:
        _raise_http_for_commerce_error(exc)


@router.post(
    "/api/commerce/quotes",
    status_code=201,
    dependencies=[Depends(verify_csrf), Depends(require_commerce_module)],
)
def api_create_commerce_quote(
    payload: CommerceQuoteCreateRequest,
    request: Request,
    current_user: UserModel = Depends(require_roles("OWNER_ADMIN", "SALES_AGENT", "CREDIT_ADVISOR")),
    db: Session = Depends(get_db),
):
    try:
        return create_commerce_quote(
            db,
            current_user.tenant_id,
            current_user,
            lead_id=payload.lead_id,
            customer_id=payload.customer_id,
            status=payload.status,
            next_action_at=payload.next_action_at,
            next_action_explicitly_set=("next_action_at" in payload.model_fields_set),
            notes=payload.notes,
            customer_terms=payload.customer_terms,
            valid_until=payload.valid_until,
            items=[line.model_dump() for line in payload.items],
            ip_address=get_client_ip(request),
        )
    except CommerceServiceError as exc:
        db.rollback()
        _raise_http_for_commerce_error(exc)
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        logger.exception("Failed to create commerce quote")
        raise HTTPException(status_code=500, detail="Could not create quote.")


@router.patch(
    "/api/commerce/quotes/{quote_id}",
    dependencies=[Depends(verify_csrf), Depends(require_commerce_module)],
)
def api_update_commerce_quote(
    quote_id: int,
    payload: CommerceQuoteUpdateRequest,
    request: Request,
    current_user: UserModel = Depends(require_roles("OWNER_ADMIN", "SALES_AGENT", "CREDIT_ADVISOR")),
    db: Session = Depends(get_db),
):
    try:
        return update_commerce_quote(
            db,
            current_user.tenant_id,
            current_user,
            quote_id,
            status=payload.status,
            next_action_at=payload.next_action_at,
            notes=payload.notes,
            customer_terms=payload.customer_terms,
            valid_until=payload.valid_until,
            fields_set=payload.model_fields_set,
            ip_address=get_client_ip(request),
        )
    except CommerceServiceError as exc:
        db.rollback()
        _raise_http_for_commerce_error(exc)
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        logger.exception("Failed to update commerce quote")
        raise HTTPException(status_code=500, detail="Could not update quote.")


@router.get("/api/commerce/quotes/{quote_id}", dependencies=[Depends(require_commerce_module)])
def api_get_commerce_quote(
    quote_id: int,
    current_user: UserModel = Depends(
        require_roles("OWNER_ADMIN", "SALES_AGENT", "CREDIT_ADVISOR", "OPERATIONS_OFFICER")
    ),
    db: Session = Depends(get_db),
):
    try:
        return get_commerce_quote(db, current_user.tenant_id, quote_id)
    except CommerceServiceError as exc:
        _raise_http_for_commerce_error(exc)


@router.post(
    "/api/commerce/quotes/{quote_id}/whatsapp-events",
    dependencies=[Depends(verify_csrf), Depends(require_commerce_module)],
)
def api_record_commerce_quote_whatsapp_event(
    quote_id: int,
    payload: CommerceQuoteWhatsAppEventRequest,
    request: Request,
    current_user: UserModel = Depends(require_roles("OWNER_ADMIN", "SALES_AGENT", "CREDIT_ADVISOR")),
    db: Session = Depends(get_db),
):
    try:
        return mark_quote_whatsapp_event(
            db,
            current_user.tenant_id,
            current_user,
            quote_id,
            event_type=payload.event,
            message_text=payload.message,
            template_mode=payload.template_mode or "share",
            ip_address=get_client_ip(request),
            commit=True,
        )
    except CommerceServiceError as exc:
        db.rollback()
        _raise_http_for_commerce_error(exc)
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        logger.exception("Failed to record commerce quote WhatsApp event")
        raise HTTPException(status_code=500, detail="Could not record WhatsApp event.")

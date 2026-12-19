from typing import Literal
from services import estate_followups as followups
from services import estate_referrals as referrals
from services import estate_opportunities as deals
from fastapi import Request, Response
from starlette.concurrency import run_in_threadpool
from services import estate_media as media
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import or_
from dependencies.auth import require_module, require_roles, verify_csrf
from dependencies.db import get_db
from models import RealEstateDevelopment as Development, RealEstateUnit as Unit
from schemas import real_estate as s
from services import real_estate as inventory

router = APIRouter(
    prefix="/api/real-estate", dependencies=[Depends(require_module("REAL_ESTATE"))]
)
reader = Depends(require_roles("OWNER_ADMIN", "SALES_AGENT"))
owner = Depends(require_roles("OWNER_ADMIN"))
write = [Depends(verify_csrf)]
session = Depends(get_db)


@router.get("/units")
def units(
    q: str = Query("", max_length=160),
    city: str = Query("", max_length=100),
    status: s.Status | None = None,
    development_id: int | None = Query(None, gt=0),
    currency: s.Currency | None = None,
    min_price: int | None = Query(None, ge=0, le=99999999999999),
    max_price: int | None = Query(None, ge=0, le=99999999999999),
    limit: int = Query(24, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user=reader,
    db=session,
):
    query = inventory.scoped(db, user, Unit)
    if q.strip():
        query = query.filter(
            or_(
                *(
                    c.icontains(q.strip(), autoescape=True)
                    for c in (Unit.title, Unit.folio, Unit.unit_code, Unit.city)
                )
            )
        )
    if city:
        query = query.filter(Unit.city.icontains(city, autoescape=True))
    for field, value in (
        (Unit.status, status),
        (Unit.development_id, development_id),
        (Unit.currency, currency),
    ):
        if value is not None:
            query = query.filter(field == value)
    if min_price is not None or max_price is not None:
        if not currency or (
            min_price is not None and max_price is not None and min_price > max_price
        ):
            raise HTTPException(422, "PRICE_RANGE")
        if min_price is not None:
            query = query.filter(Unit.price_minor >= min_price)
        if max_price is not None:
            query = query.filter(Unit.price_minor <= max_price)
    return media.covers(db, user, inventory.page(query, Unit, offset, limit))


@router.get("/developments")
def developments(
    limit: int = Query(100, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user=reader,
    db=session,
):
    return inventory.page(
        inventory.scoped(db, user, Development), Development, offset, limit
    )


@router.get("/units/{key}")
def get_unit(key: int, user=reader, db=session):
    return inventory.view(inventory.get(db, user, Unit, key))


@router.post("/units", status_code=201, dependencies=write)
def create_unit(data: s.Unit, user=owner, db=session):
    return inventory.save(db, user, Unit, data)


@router.patch("/units/{key}", dependencies=write)
def edit_unit(key: int, data: s.UnitPatch, user=owner, db=session):
    return inventory.save(db, user, Unit, data, key)


@router.get("/developments/{key}")
def get_development(key: int, user=reader, db=session):
    return inventory.view(inventory.get(db, user, Development, key))


@router.post("/developments", status_code=201, dependencies=write)
def create_development(data: s.Development, user=owner, db=session):
    return inventory.save(db, user, Development, data)


@router.patch("/developments/{key}", dependencies=write)
def edit_development(key: int, data: s.DevelopmentPatch, user=owner, db=session):
    return inventory.save(db, user, Development, data, key)


@router.get("/units/{key}/photos")
def list_photos(key: int, user=reader, db=session):
    return media.gallery(db, user, key)


@router.post("/units/{key}/photos", status_code=201, dependencies=write)
async def add_photo(
    key: int, request: Request, usage_confirmed: bool = False, user=owner, db=session
):
    if not usage_confirmed:
        raise HTTPException(422, "PHOTO_RIGHTS")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > media.MAX_BYTES:
            raise HTTPException(413, "PHOTO_SIZE")
        data.extend(chunk)
    return await run_in_threadpool(media.upload, db, user, key, data)


@router.get("/units/{key}/photos/{photo_id}")
def read_photo(key: int, photo_id: int, thumb: bool = False, user=reader, db=session):
    inventory.get(db, user, Unit, key)
    row = media.photos(db, user, key).filter_by(id=photo_id).first()
    if not row:
        raise HTTPException(404, "NOT_FOUND")
    return Response(
        row.thumbnail if thumb else row.image,
        media_type="image/jpeg",
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
            "Cross-Origin-Resource-Policy": "same-origin",
        },
    )


@router.patch("/units/{key}/photos/{photo_id}/cover", dependencies=write)
def cover_photo(key: int, photo_id: int, user=owner, db=session):
    return media.change(db, user, key, photo_id)


@router.delete("/units/{key}/photos/{photo_id}", dependencies=write)
def remove_photo(key: int, photo_id: int, user=owner, db=session):
    return media.change(db, user, key, photo_id, remove=True)


@router.get("/units/{key}/interests")
def interests(key: int, user=reader, db=session):
    return deals.listing(db, user, key)


@router.post("/units/{key}/interests", status_code=201, dependencies=write)
def create_interest(key: int, data: s.Interest, request: Request, user=reader, db=session):
    if data.new_lead:
        from routers.leads import _create_lead, LEAD_CREATE_ROLES, require_core_module
        from schemas.core_crm import LeadCreateRequest

        require_core_module(request=request, user=user, db=db)
        require_roles(*LEAD_CREATE_ROLES)(request=request, user=user, db=db)
        # Keep the lead, its audit record and the interest in one transaction.
        try:
            lead = _create_lead(
                LeadCreateRequest(**data.new_lead.model_dump()),
                request, user, db, for_calendar=True,
            )
            return deals.add(db, user, key, s.Interest(lead_id=lead.id))
        except Exception:
            db.rollback()
            raise
    return deals.add(db, user, key, data)


@router.patch("/units/{key}/interests/{deal_id}", dependencies=write)
def update_interest(key: int, deal_id: int, data: s.Progress, user=reader, db=session):
    return deals.advance(db, user, key, deal_id, data)


@router.get("/referrals")
def referral_list(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    user=owner,
    db=session,
):
    return referrals.entries(db, user, offset, limit)


@router.put("/interests/{deal_id}/referral", dependencies=write)
def set_referral(deal_id: int, data: s.Referral, user=owner, db=session):
    return referrals.save(db, user, deal_id, data)


@router.post("/interests/{deal_id}/receipt", dependencies=write)
def record_receipt(deal_id: int, data: s.Receipt, user=owner, db=session):
    return referrals.save(db, user, deal_id, data, receipt=True)


@router.post("/units/{key}/interests/{deal_id}/followup", dependencies=write)
def followup(key: int, deal_id: int, data: s.Followup, user=reader, db=session):
    return followups.change(db, user, key, deal_id, data)


@router.get("/assignees")
def assignees(user=owner, db=session):
    return [
        {"id": u.id, "name": u.full_name or f"#{u.id}"}
        for u in followups.team(db, user.tenant_id).order_by(followups.User.id)
    ]


@router.get("/results")
def estate_results(
    response: Response,
    period: Literal["today", "7d", "30d", "month"] = "7d",
    user=owner,
    db=session,
):
    response.headers["Cache-Control"] = "private, no-store"
    return followups.metrics(db, user.tenant_id, period)

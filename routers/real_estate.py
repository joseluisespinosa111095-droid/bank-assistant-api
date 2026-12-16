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
    return inventory.page(query, Unit, offset, limit)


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

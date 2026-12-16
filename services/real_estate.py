from datetime import datetime, timezone
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from core.utils import next_tenant_sequence
from models import (
    EstateOpportunity,
    RealEstateDevelopment as Development,
    RealEstateUnit as Unit,
)
from schemas import real_estate as schema
from services.audit import record_audit_event


def scoped(db, user, model):
    return db.query(model).filter_by(tenant_id=user.tenant_id, archived_at=None)


def get(db, user, model, key, lock=False):
    query = scoped(db, user, model).filter_by(id=key)
    item = (query.with_for_update() if lock else query).first()
    if not item:
        raise HTTPException(404, "NOT_FOUND")
    return item


def view(item):
    data = {
        col.name: getattr(item, col.name)
        for col in item.__table__.columns
        if col.name not in ("tenant_id", "updated_by")
    }
    for key in ("created_at", "updated_at", "archived_at"):
        if data[key] and not data[key].tzinfo:
            data[key] = data[key].replace(tzinfo=timezone.utc)
    return data


def page(query, model, offset, limit):
    return {
        "total": query.count(),
        "items": [
            view(x) for x in query.order_by(model.id.desc()).offset(offset).limit(limit)
        ],
    }


def save(db, user, model, payload, key=None):
    now = datetime.now(timezone.utc)
    record = get(db, user, model, key, lock=True) if key is not None else None
    if record and record.version != payload.version:
        raise HTTPException(409, "STALE")
    dto = schema.Unit if model is Unit else schema.Development
    old = (
        {field: getattr(record, field) for field in dto.model_fields} if record else {}
    )
    changes = payload.model_dump(exclude_unset=True, include=set(dto.model_fields))
    archive = bool(record and payload.archived)
    if record and not changes and not archive:
        raise HTTPException(422, "NO_CHANGES")
    try:
        data = dto.model_validate(old | changes).model_dump()
    except ValidationError:
        raise HTTPException(422, "INVALID_FIELDS")
    audit = {"fields": sorted(changes), "archived": archive}
    if model is Unit:
        if record and (archive or record.status != data["status"]):
            active = db.query(EstateOpportunity).filter_by(
                tenant_id=user.tenant_id, unit_id=key
            )
            if active.filter_by(closed_at=None).first() and (
                archive or data["status"] == "SOLD"
            ):
                raise HTTPException(409, "OPEN_INTEREST")
            if (
                record.status == "SOLD"
                and data["status"] != "SOLD"
                and active.filter_by(stage="WON").first()
            ):
                raise HTTPException(409, "CLOSED_SALE")
        if data["development_id"]:
            parent = get(db, user, Development, data["development_id"], lock=True)
            if (parent.city, parent.state) != (data["city"], data["state"]):
                raise HTTPException(422, "LOCATION")
        if record and record.status == "SOLD" and data["status"] != "SOLD":
            if not payload.reason:
                raise HTTPException(422, "REASON")
            audit["reason"] = payload.reason
        if record:
            audit.update(
                previous_status=record.status,
                previous_price=record.price_minor,
                previous_currency=record.currency,
            )
        audit.update(
            status=data["status"], price=data["price_minor"], currency=data["currency"]
        )
    elif record and (
        archive or record.city != data["city"] or record.state != data["state"]
    ):
        if scoped(db, user, Unit).filter_by(development_id=key).first():
            raise HTTPException(409, "HAS_UNITS")

    data.update(updated_by=user.id, updated_at=now)
    if archive:
        data["archived_at"] = now
    try:
        if record:
            data["version"] = payload.version + 1
            count = (
                scoped(db, user, model)
                .filter_by(id=key, version=payload.version)
                .update(data, synchronize_session=False)
            )
            if not count:
                raise HTTPException(409, "STALE")
            db.refresh(record)
        else:
            if model is Unit:
                data["folio"] = (
                    f"RE-{next_tenant_sequence(db, user.tenant_id, 're_units'):05d}"
                )
            record = model(tenant_id=user.tenant_id, **data)
            db.add(record)
            db.flush()
        result = view(record)
        action = (
            "ARCHIVED" if archive else ("UPDATED" if key is not None else "CREATED")
        )
        record_audit_event(
            db,
            "REAL_ESTATE_" + action,
            model.__tablename__,
            "SUCCESS",
            actor=user,
            resource_id=str(record.id),
            details=audit,
            commit=False,
        )
        db.commit()
        return result
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "CONFLICT")

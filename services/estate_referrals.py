"""Owner-only attribution. No external referral, invoice or money movement."""

from datetime import datetime, timezone
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from models import (
    EstateOpportunity as Deal,
    EstateReferral as Referral,
    RealEstateUnit as Unit,
)
from services.audit import record_audit_event


def describe(row, deal, unit):
    # Apply both basis-point percentages before rounding to the nearest cent.
    basis = deal.price_minor if deal.stage == "WON" else unit.price_minor
    currency = deal.currency if deal.stage == "WON" else unit.currency
    expected = (
        0
        if deal.stage == "LOST"
        else (basis * row.rate_bps * row.share_bps + 50_000_000) // 100_000_000
    )
    status = (
        "RECEIVED"
        if row.received_at
        else "CANCELLED"
        if deal.stage == "LOST"
        else "PENDING"
        if deal.stage == "WON"
        else "ESTIMATE"
    )
    return dict(
        opportunity_id=deal.id,
        folio=unit.folio,
        reference=row.reference,
        partner=row.partner,
        rate_bps=row.rate_bps,
        share_bps=row.share_bps,
        version=row.version,
        basis_minor=basis,
        currency=currency,
        expected_minor=expected,
        status=status,
        received_minor=row.received_minor,
        receipt=row.receipt,
        received_at=row.received_at,
    )


def query(db, user):
    return (
        db.query(Referral, Deal, Unit)
        .join(
            Deal,
            (Deal.id == Referral.opportunity_id)
            & (Deal.tenant_id == Referral.tenant_id),
        )
        .join(Unit, (Unit.id == Deal.unit_id) & (Unit.tenant_id == Deal.tenant_id))
        .filter(Referral.tenant_id == user.tenant_id)
    )


def entries(db, user, offset, limit):
    rows = query(db, user).order_by(Referral.id.desc())
    return {
        "total": rows.count(),
        "items": [describe(*r) for r in rows.offset(offset).limit(limit)],
    }


def save(db, user, key, data, receipt=False):
    deal = (
        db.query(Deal)
        .filter_by(tenant_id=user.tenant_id, id=key)
        .with_for_update()
        .first()
    )
    if not deal:
        raise HTTPException(404, "NOT_FOUND")
    unit = db.query(Unit).filter_by(tenant_id=user.tenant_id, id=deal.unit_id).first()
    row = (
        db.query(Referral)
        .filter_by(tenant_id=user.tenant_id, opportunity_id=key)
        .with_for_update()
        .first()
    )
    if (
        deal.stage == "LOST"
        or (row and row.received_at)
        or data.version != (row.version if row else 0)
    ):
        raise HTTPException(409, "STALE")
    if receipt:
        if not row or deal.stage != "WON" or data.currency != deal.currency:
            raise HTTPException(409, "NOT_WON")
        row.received_minor = data.received_minor
        row.receipt = data.receipt
        row.received_at = datetime.now(timezone.utc)
        row.version += 1
    else:
        if not row:
            row = Referral(
                tenant_id=user.tenant_id,
                opportunity_id=key,
                recorded_by=user.id,
                version=0,
            )
            db.add(row)
        row.partner = data.partner
        row.reference = data.reference
        row.rate_bps = data.rate_bps
        row.share_bps = data.share_bps
        row.version += 1
    try:
        db.flush()
        result = describe(row, deal, unit)
        record_audit_event(
            db,
            "RE_RECEIPT_RECORDED" if receipt else "RE_REFERRAL_SAVED",
            "re_referrals",
            "SUCCESS",
            actor=user,
            resource_id=str(row.id),
            details={"opportunity_id": key, "version": row.version},
            commit=False,
        )
        db.commit()
        return result
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "REFERENCE_IN_USE")

"""NURA COMMERCE domain service — Entrega 1 (Catalogo Ligero + Cotizador WhatsApp).

Strictly decoupled from LENDING and BROKER (zero cross-vertical imports) and
HTTP/FastAPI-agnostic. Enforces tenant isolation (`tenant_id`), server-side
Decimal arithmetic, soft deletion on catalog items, and mandatory `next_action_at`
on open quotes (`quoted`, `follow_up`).
"""
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Iterable, Optional

from sqlalchemy import desc
from sqlalchemy.orm import Session

from core.config import (
    OPEN_COMMERCE_QUOTE_STATUSES,
    VALID_COMMERCE_ITEM_TYPES,
    VALID_COMMERCE_QUOTE_STATUSES,
)
from core.utils import generate_next_quote_number, get_crm_timezone
from models import (
    CommerceItemModel,
    CommerceQuoteItemModel,
    CommerceQuoteModel,
    CommerceSale,
    CustomerModel,
    FollowUpLogModel,
    LeadModel,
    TenantModel,
    UserModel,
)
from services.audit import record_audit_event
from services.whatsapp_helper import (
    VALID_WHATSAPP_EVENTS,
    WHATSAPP_EVENT_OPEN_REQUESTED,
    WHATSAPP_EVENT_PREPARED,
    WHATSAPP_EVENT_SEND_CONFIRMED,
    build_commerce_quote_followup_message,
    build_commerce_quote_share_message,
    build_whatsapp_url,
    short_client_name,
)

TWO_PLACES = Decimal("0.01")


class CommerceServiceError(Exception):
    def __init__(self, message: str, *, error_code: str = "COMMERCE_ERROR"):
        super().__init__(message)
        self.message = message
        self.error_code = error_code


class CommerceNotFoundError(CommerceServiceError):
    def __init__(self, message: str):
        super().__init__(message, error_code="COMMERCE_NOT_FOUND")


class CommerceValidationError(CommerceServiceError):
    def __init__(self, message: str):
        super().__init__(message, error_code="COMMERCE_VALIDATION_ERROR")


def _q2(value: Decimal | int | float | str) -> Decimal:
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise CommerceValidationError(f"Invalid numeric value: {value}") from exc
    if not dec.is_finite():
        raise CommerceValidationError(f"Non-finite numeric value: {value}")
    return dec.quantize(TWO_PLACES, rounding=ROUND_HALF_UP)


def _as_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _parse_iso_datetime_utc(raw_value: Optional[str]) -> Optional[datetime]:
    if raw_value is None or not str(raw_value).strip():
        return None
    s = str(raw_value).strip()
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=get_crm_timezone())
        return dt.astimezone(timezone.utc)
    except Exception as exc:
        raise CommerceValidationError(f"Invalid datetime format for next_action_at: {raw_value}") from exc


def _catalog_photo(encoded):
    if encoded is None:
        return None
    import base64
    from io import BytesIO
    from PIL import Image, ImageOps
    try:
        raw = base64.b64decode(encoded, validate=True)
        with Image.open(BytesIO(raw), formats=["JPEG", "PNG", "WEBP"]) as source:
            if source.width * source.height > 6_000_000 or getattr(source, "is_animated", False):
                raise ValueError()
            image = ImageOps.exif_transpose(source)
            image.thumbnail((760, 760), Image.Resampling.LANCZOS)
            clean = Image.new("RGB", image.size, "white")
            rgba = image.convert("RGBA")
            clean.paste(rgba, mask=rgba.getchannel("A"))
            output = BytesIO()
            clean.save(output, format="JPEG", quality=83, optimize=True)
            return output.getvalue()
    except (ValueError, OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise CommerceValidationError("Selecciona una foto válida en JPG, PNG o WebP.") from exc


def serialize_commerce_item(item: CommerceItemModel) -> dict:
    price = _q2(item.unit_price)
    return {
        "id": item.id,
        "tenant_id": item.tenant_id,
        "name": item.name,
        "has_photo": bool(item.has_photo),
        "item_type": item.item_type,
        "unit_price": float(price),
        "unit_price_decimal": str(price),
        "description": item.description,
        "is_active": bool(item.is_active),
        "created_at": _as_utc(item.created_at).isoformat() if item.created_at else None,
        "updated_at": _as_utc(item.updated_at).isoformat() if item.updated_at else None,
    }


def serialize_commerce_quote_line(line: CommerceQuoteItemModel) -> dict:
    qty = _q2(line.quantity)
    price = _q2(line.unit_price)
    sub = _q2(line.subtotal)
    return {
        "id": line.id,
        "quote_id": line.quote_id,
        "item_id": line.item_id,
        "description": line.description,
        "quantity": float(qty),
        "unit_price": float(price),
        "subtotal": float(sub),
    }


def serialize_commerce_quote(
    quote: CommerceQuoteModel,
    *,
    lines: list[CommerceQuoteItemModel],
    lead: Optional[LeadModel] = None,
    customer: Optional[CustomerModel] = None,
) -> dict:
    total = _q2(quote.total_amount)
    if quote.customer_id is not None:
        contact_type = "customer"
        contact_name = customer.full_legal_name if customer else f"Cliente #{quote.customer_id}"
        contact_phone = customer.phone_primary if customer else None
        contact_code = customer.customer_number if customer else None
    else:
        contact_type = "lead"
        contact_name = lead.full_name if lead else f"Prospecto #{quote.lead_id}"
        contact_phone = lead.phone_primary if lead else None
        contact_code = lead.lead_number if lead else None

    return {
        "id": quote.id,
        "tenant_id": quote.tenant_id,
        "quote_number": quote.quote_number,
        "lead_id": quote.lead_id,
        "lead_stage": lead.stage if lead else None,
        "converted_customer_id": lead.converted_customer_id if lead else None,
        "customer_id": quote.customer_id,
        "contact_type": contact_type,
        "contact_name": contact_name,
        "contact_phone": contact_phone,
        "contact_code": contact_code,
        "status": quote.status,
        "total_amount": float(total),
        "total_amount_decimal": str(total),
        "currency": "MXN",
        "next_action_at": _as_utc(quote.next_action_at).isoformat() if quote.next_action_at else None,
        "notes": quote.notes,
        "customer_terms": quote.customer_terms,
        "valid_until": quote.valid_until.isoformat() if quote.valid_until else None,
        "items": [serialize_commerce_quote_line(ln) for ln in lines],
        "created_at": _as_utc(quote.created_at).isoformat() if quote.created_at else None,
        "updated_at": _as_utc(quote.updated_at).isoformat() if quote.updated_at else None,
    }


# =========================================================================
# CATALOG ITEMS
# =========================================================================
def list_commerce_items(
    db: Session,
    tenant_id: int,
    *,
    include_inactive: bool = False,
    item_type: Optional[str] = None,
    search: Optional[str] = None,
) -> dict:
    q = db.query(CommerceItemModel).filter(CommerceItemModel.tenant_id == tenant_id)
    if not include_inactive:
        q = q.filter(CommerceItemModel.is_active.is_(True))
    if item_type and item_type.strip():
        clean_type = item_type.strip().lower()
        if clean_type not in VALID_COMMERCE_ITEM_TYPES:
            raise CommerceValidationError("Invalid item_type. Allowed: service, product.")
        q = q.filter(CommerceItemModel.item_type == clean_type)
    if search and search.strip():
        term = f"%{search.strip()}%"
        q = q.filter(CommerceItemModel.name.ilike(term))

    rows = q.order_by(desc(CommerceItemModel.is_active), CommerceItemModel.name.asc(), CommerceItemModel.id.asc()).all()
    items = [serialize_commerce_item(r) for r in rows]
    return {"items": items, "total": len(items)}


def create_commerce_item(
    db: Session,
    tenant_id: int,
    actor: UserModel,
    *,
    name: str,
    item_type: str,
    unit_price: Decimal,
    description: Optional[str],
    photo_base64: Optional[str] = None,
    ip_address: Optional[str] = None,
) -> dict:
    clean_name = (name or "").strip()
    if not clean_name:
        raise CommerceValidationError("Item name is required.")

    clean_type = (item_type or "service").strip().lower()
    if clean_type not in VALID_COMMERCE_ITEM_TYPES:
        raise CommerceValidationError("Invalid item_type. Allowed: service, product.")

    price = _q2(unit_price)
    if price < Decimal("0.00"):
        raise CommerceValidationError("unit_price must be greater than or equal to 0.")

    clean_desc = (description or "").strip() or None
    now_utc = datetime.now(timezone.utc)

    row = CommerceItemModel(
        tenant_id=tenant_id,
        name=clean_name,
        item_type=clean_type,
        unit_price=price,
        description=clean_desc,
        photo=_catalog_photo(photo_base64),
        is_active=True,
        created_at=now_utc,
        updated_at=now_utc,
    )
    db.add(row)
    db.flush()

    record_audit_event(
        db,
        "COMMERCE_ITEM_CREATED",
        "commerce_item",
        "SUCCESS",
        actor=actor,
        resource_id=str(row.id),
        ip_address=ip_address,
        details={"name": clean_name[:120], "item_type": clean_type, "unit_price": str(price)},
        commit=False,
    )
    db.commit()
    db.refresh(row)
    return serialize_commerce_item(row)


def update_commerce_item(
    db: Session,
    tenant_id: int,
    actor: UserModel,
    item_id: int,
    *,
    name: Optional[str] = None,
    item_type: Optional[str] = None,
    unit_price: Optional[Decimal] = None,
    description: Optional[str] = None,
    photo_base64: Optional[str] = None,
    is_active: Optional[bool] = None,
    fields_set: Optional[Iterable[str]] = None,
    ip_address: Optional[str] = None,
) -> dict:
    row = (
        db.query(CommerceItemModel)
        .filter(CommerceItemModel.id == item_id, CommerceItemModel.tenant_id == tenant_id)
        .first()
    )
    if not row:
        raise CommerceNotFoundError("Catalog item not found.")

    provided = set(fields_set or ())
    updated_fields: list[str] = []

    if "name" in provided or name is not None:
        clean_name = (name or "").strip()
        if not clean_name:
            raise CommerceValidationError("Item name cannot be empty.")
        row.name = clean_name
        updated_fields.append("name")

    if "item_type" in provided or item_type is not None:
        clean_type = (item_type or "").strip().lower()
        if clean_type not in VALID_COMMERCE_ITEM_TYPES:
            raise CommerceValidationError("Invalid item_type. Allowed: service, product.")
        row.item_type = clean_type
        updated_fields.append("item_type")

    if "unit_price" in provided or unit_price is not None:
        if unit_price is None:
            raise CommerceValidationError("unit_price cannot be null.")
        price = _q2(unit_price)
        if price < Decimal("0.00"):
            raise CommerceValidationError("unit_price must be greater than or equal to 0.")
        row.unit_price = price
        updated_fields.append("unit_price")

    if "photo_base64" in provided:
        row.photo = _catalog_photo(photo_base64)
        updated_fields.append("photo")

    if "description" in provided:
        row.description = (description or "").strip() or None
        updated_fields.append("description")

    if "is_active" in provided and is_active is not None:
        row.is_active = bool(is_active)
        updated_fields.append("is_active")

    row.updated_at = datetime.now(timezone.utc)
    db.flush()

    record_audit_event(
        db,
        "COMMERCE_ITEM_UPDATED",
        "commerce_item",
        "SUCCESS",
        actor=actor,
        resource_id=str(row.id),
        ip_address=ip_address,
        details={"updated_fields": ",".join(updated_fields) or "none"},
        commit=False,
    )
    db.commit()
    db.refresh(row)
    return serialize_commerce_item(row)


def deactivate_commerce_item(
    db: Session,
    tenant_id: int,
    actor: UserModel,
    item_id: int,
    *,
    ip_address: Optional[str] = None,
) -> dict:
    row = (
        db.query(CommerceItemModel)
        .filter(CommerceItemModel.id == item_id, CommerceItemModel.tenant_id == tenant_id)
        .first()
    )
    if not row:
        raise CommerceNotFoundError("Catalog item not found.")

    row.is_active = False
    row.updated_at = datetime.now(timezone.utc)
    db.flush()

    record_audit_event(
        db,
        "COMMERCE_ITEM_DEACTIVATED",
        "commerce_item",
        "SUCCESS",
        actor=actor,
        resource_id=str(row.id),
        ip_address=ip_address,
        details={"name": row.name[:120]},
        commit=False,
    )
    db.commit()
    db.refresh(row)
    return serialize_commerce_item(row)


# =========================================================================
# QUOTES
# =========================================================================
def _hydrate_quotes(db: Session, tenant_id: int, quotes: list[CommerceQuoteModel]) -> list[dict]:
    if not quotes:
        return []
    quote_ids = [q.id for q in quotes]
    lead_ids = {q.lead_id for q in quotes if q.lead_id is not None}
    cust_ids = {q.customer_id for q in quotes if q.customer_id is not None}

    lines_rows = (
        db.query(CommerceQuoteItemModel)
        .filter(CommerceQuoteItemModel.quote_id.in_(quote_ids))
        .order_by(CommerceQuoteItemModel.id.asc())
        .all()
    )
    lines_by_quote: dict[int, list[CommerceQuoteItemModel]] = {}
    for ln in lines_rows:
        lines_by_quote.setdefault(ln.quote_id, []).append(ln)

    leads_map = (
        {
            l.id: l
            for l in db.query(LeadModel)
            .filter(LeadModel.tenant_id == tenant_id, LeadModel.id.in_(lead_ids))
            .all()
        }
        if lead_ids
        else {}
    )
    custs_map = (
        {
            c.id: c
            for c in db.query(CustomerModel)
            .filter(CustomerModel.tenant_id == tenant_id, CustomerModel.id.in_(cust_ids))
            .all()
        }
        if cust_ids
        else {}
    )

    sales = dict(db.query(CommerceSale.quote_id, CommerceSale.id).filter(
        CommerceSale.tenant_id == tenant_id, CommerceSale.quote_id.in_(quote_ids)
    ).all())
    return [
        serialize_commerce_quote(
            q,
            lines=lines_by_quote.get(q.id, []),
            lead=leads_map.get(q.lead_id) if q.lead_id is not None else None,
            customer=custs_map.get(q.customer_id) if q.customer_id is not None else None,
        ) | {"sale_id": sales.get(q.id)}
        for q in quotes
    ]


def list_commerce_quotes(
    db: Session,
    tenant_id: int,
    *,
    status: Optional[str] = None,
    search: Optional[str] = None,
) -> dict:
    clean_status = None
    if status and status.strip() and status.strip().lower() != "all":
        clean_status = status.strip().lower()
        if clean_status not in VALID_COMMERCE_QUOTE_STATUSES:
            raise CommerceValidationError(
                f"Invalid status '{status}'. Allowed: {', '.join(sorted(VALID_COMMERCE_QUOTE_STATUSES))}."
            )

    # Always compute tenant-wide KPI ("Dinero en el aire") and status counts across all tenant quotes
    all_tenant_quotes = (
        db.query(CommerceQuoteModel)
        .filter(CommerceQuoteModel.tenant_id == tenant_id)
        .order_by(desc(CommerceQuoteModel.created_at), desc(CommerceQuoteModel.id))
        .all()
    )

    open_pipeline = Decimal("0.00")
    counts = {"all": len(all_tenant_quotes), "quoted": 0, "follow_up": 0, "closed_won": 0, "closed_lost": 0}
    for q in all_tenant_quotes:
        if q.status in counts:
            counts[q.status] += 1
        if q.status in OPEN_COMMERCE_QUOTE_STATUSES:
            open_pipeline += _q2(q.total_amount)

    open_pipeline = _q2(open_pipeline)

    filtered_quotes = [q for q in all_tenant_quotes if (clean_status is None or q.status == clean_status)]
    serialized = _hydrate_quotes(db, tenant_id, filtered_quotes)

    if search and search.strip():
        needle = search.strip().lower()
        serialized = [
            item
            for item in serialized
            if needle in (item["quote_number"] or "").lower()
            or needle in (item["contact_name"] or "").lower()
            or needle in (item["contact_code"] or "").lower()
            or needle in (item["notes"] or "").lower()
        ]

    return {
        "open_pipeline_amount": float(open_pipeline),
        "open_pipeline_amount_decimal": str(open_pipeline),
        "open_quotes_count": counts["quoted"] + counts["follow_up"],
        "counts": counts,
        "currency": "MXN",
        "items": serialized,
        "total": len(serialized),
    }


def get_commerce_summary(
    db: Session,
    tenant_id: int,
    *,
    recent_limit: int = 5,
) -> dict:
    """Executive summary metrics for the Dashboard COMMERCE card & recent activity."""
    from services.sales import sales_summary
    crm_tz = get_crm_timezone()
    now_local = datetime.now(crm_tz)
    month_start_utc = now_local.replace(day=1, hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)

    all_quotes = (
        db.query(CommerceQuoteModel)
        .filter(CommerceQuoteModel.tenant_id == tenant_id)
        .order_by(desc(CommerceQuoteModel.updated_at), desc(CommerceQuoteModel.id))
        .all()
    )

    open_pipeline = Decimal("0.00")
    open_count = 0
    won_month_amount = Decimal("0.00")
    won_month_count = 0

    for q in all_quotes:
        amt = _q2(q.total_amount)
        if q.status in OPEN_COMMERCE_QUOTE_STATUSES:
            open_pipeline += amt
            open_count += 1
        elif q.status == "closed_won":
            closed_ts = _as_utc(q.updated_at) or _as_utc(q.created_at)
            if closed_ts is not None and closed_ts >= month_start_utc:
                won_month_amount += amt
                won_month_count += 1

    open_pipeline = _q2(open_pipeline)
    won_month_amount = _q2(won_month_amount)

    recent_models = sorted(
        all_quotes,
        key=lambda q: (_as_utc(q.created_at) or datetime.min.replace(tzinfo=timezone.utc), q.id),
        reverse=True,
    )[: max(1, min(int(recent_limit or 5), 20))]
    hydrated_recent = _hydrate_quotes(db, tenant_id, recent_models)
    recent_quotes = [
        {
            "id": q["id"],
            "quote_number": q["quote_number"],
            "contact_type": q["contact_type"],
            "contact_name": q["contact_name"],
            "contact_code": q["contact_code"],
            "contact_phone": q["contact_phone"],
            "total_amount": q["total_amount"],
            "currency": q["currency"],
            "status": q["status"],
            "next_action_at": q["next_action_at"],
            "created_at": q["created_at"],
            "updated_at": q["updated_at"],
        }
        for q in hydrated_recent
    ]

    return {
        "sales": sales_summary(db, tenant_id, now_local),
        "local_time": now_local.isoformat(),
        "month_start": month_start_utc.isoformat(),
        "follow_ups_due": sum(1 for q in all_quotes if q.status in OPEN_COMMERCE_QUOTE_STATUSES
                              and q.next_action_at and _as_utc(q.next_action_at).astimezone(crm_tz).date() <= now_local.date()),
        "open_pipeline_amount": float(open_pipeline),
        "open_pipeline_amount_decimal": str(open_pipeline),
        "open_quotes_count": open_count,
        "won_month_amount": float(won_month_amount),
        "won_month_amount_decimal": str(won_month_amount),
        "won_month_count": won_month_count,
        "currency": "MXN",
        "recent_quotes": recent_quotes,
    }


def create_commerce_quote(
    db: Session,
    tenant_id: int,
    actor: UserModel,
    *,
    lead_id: Optional[int],
    customer_id: Optional[int],
    status: str,
    next_action_at: Optional[str],
    next_action_explicitly_set: bool,
    notes: Optional[str],
    items: list[dict],
    customer_terms: Optional[str] = None,
    valid_until: Optional[date] = None,
    ip_address: Optional[str] = None,
) -> dict:
    has_lead = lead_id is not None
    has_customer = customer_id is not None
    if not has_lead and not has_customer:
        raise CommerceValidationError("Either lead_id or customer_id is required.")
    if has_lead and has_customer:
        raise CommerceValidationError("Provide either lead_id or customer_id, not both.")

    clean_status = (status or "quoted").strip().lower()
    if clean_status not in VALID_COMMERCE_QUOTE_STATUSES:
        raise CommerceValidationError(
            f"Invalid status '{status}'. Allowed: {', '.join(sorted(VALID_COMMERCE_QUOTE_STATUSES))}."
        )

    if not items:
        raise CommerceValidationError("At least one quote line item is required.")

    lead: Optional[LeadModel] = None
    customer: Optional[CustomerModel] = None
    if has_lead:
        lead = (
            db.query(LeadModel)
            .filter(LeadModel.id == lead_id, LeadModel.tenant_id == tenant_id)
            .first()
        )
        if not lead:
            raise CommerceNotFoundError("Lead not found.")
    else:
        customer = (
            db.query(CustomerModel)
            .filter(CustomerModel.id == customer_id, CustomerModel.tenant_id == tenant_id)
            .first()
        )
        if not customer:
            raise CommerceNotFoundError("Customer not found.")

    now_utc = datetime.now(timezone.utc)
    parsed_next_action = _parse_iso_datetime_utc(next_action_at)
    if clean_status in OPEN_COMMERCE_QUOTE_STATUSES:
        if parsed_next_action is None:
            if next_action_explicitly_set:
                raise CommerceValidationError(
                    "next_action_at is required when quote status is 'quoted' or 'follow_up'."
                )
            parsed_next_action = now_utc + timedelta(hours=24)

    # Resolve referenced catalog items within the same tenant
    catalog_ids = {int(ln["item_id"]) for ln in items if ln.get("item_id") is not None}
    catalog_map: dict[int, CommerceItemModel] = {}
    if catalog_ids:
        cat_rows = (
            db.query(CommerceItemModel)
            .filter(CommerceItemModel.tenant_id == tenant_id, CommerceItemModel.id.in_(catalog_ids))
            .all()
        )
        catalog_map = {c.id: c for c in cat_rows}
        missing_ids = catalog_ids - set(catalog_map.keys())
        if missing_ids:
            raise CommerceNotFoundError("Referenced catalog item was not found in this organization.")

    prepared_lines: list[dict] = []
    running_total = Decimal("0.00")

    for raw_line in items:
        raw_item_id = raw_line.get("item_id")
        cat_item = catalog_map.get(int(raw_item_id)) if raw_item_id is not None else None

        desc_str = (raw_line.get("description") or "").strip()
        if not desc_str and cat_item is not None:
            desc_str = cat_item.name
        if not desc_str:
            raise CommerceValidationError("Each quote line must have a non-empty description.")
        if len(desc_str) > 255:
            desc_str = desc_str[:255]

        qty = _q2(raw_line.get("quantity", Decimal("1")))
        if qty <= Decimal("0.00"):
            raise CommerceValidationError("Line quantity must be greater than 0.")

        raw_price = raw_line.get("unit_price")
        if raw_price is None:
            if cat_item is None:
                raise CommerceValidationError("unit_price is required for custom quote lines.")
            unit_price = _q2(cat_item.unit_price)
        else:
            unit_price = _q2(raw_price)
        if unit_price < Decimal("0.00"):
            raise CommerceValidationError("Line unit_price must be greater than or equal to 0.")

        subtotal = _q2(qty * unit_price)
        running_total += subtotal

        prepared_lines.append({
            "item_id": cat_item.id if cat_item is not None else None,
            "description": desc_str,
            "quantity": qty,
            "unit_price": unit_price,
            "subtotal": subtotal,
        })

    total_amount = _q2(running_total)
    quote_number = generate_next_quote_number(db, tenant_id)
    clean_notes = (notes or "").strip() or None

    quote = CommerceQuoteModel(
        tenant_id=tenant_id,
        quote_number=quote_number,
        lead_id=lead.id if lead is not None else None,
        customer_id=customer.id if customer is not None else None,
        status=clean_status,
        total_amount=total_amount,
        next_action_at=parsed_next_action,
        notes=clean_notes,
        valid_until=valid_until,
        customer_terms=(customer_terms or "").strip() or None,
        created_at=now_utc,
        updated_at=now_utc,
    )
    db.add(quote)
    db.flush()

    created_lines: list[CommerceQuoteItemModel] = []
    for pl in prepared_lines:
        ln = CommerceQuoteItemModel(
            quote_id=quote.id,
            item_id=pl["item_id"],
            description=pl["description"],
            quantity=pl["quantity"],
            unit_price=pl["unit_price"],
            subtotal=pl["subtotal"],
        )
        db.add(ln)
        created_lines.append(ln)
    db.flush()

    record_audit_event(
        db,
        "COMMERCE_QUOTE_CREATED",
        "commerce_quote",
        "SUCCESS",
        actor=actor,
        resource_id=quote.quote_number,
        ip_address=ip_address,
        details={
            "quote_number": quote.quote_number,
            "contact_type": "customer" if customer is not None else "lead",
            "status": quote.status,
            "total_amount": str(total_amount),
            "lines_count": len(created_lines),
        },
        commit=False,
    )
    db.commit()
    db.refresh(quote)
    for ln in created_lines:
        db.refresh(ln)

    return serialize_commerce_quote(quote, lines=created_lines, lead=lead, customer=customer)


def update_commerce_quote(
    db: Session,
    tenant_id: int,
    actor: UserModel,
    quote_id: int,
    *,
    status: Optional[str] = None,
    next_action_at: Optional[str] = None,
    notes: Optional[str] = None,
    customer_terms: Optional[str] = None,
    valid_until: Optional[date] = None,
    fields_set: Optional[Iterable[str]] = None,
    ip_address: Optional[str] = None,
) -> dict:
    quote = (
        db.query(CommerceQuoteModel)
        .filter(CommerceQuoteModel.id == quote_id, CommerceQuoteModel.tenant_id == tenant_id)
        .with_for_update()
        .first()
    )
    if not quote:
        raise CommerceNotFoundError("Quote not found.")

    provided = set(fields_set or ())
    updated_fields: list[str] = []

    target_status = quote.status
    if "status" in provided or status is not None:
        clean_status = (status or "").strip().lower()
        if clean_status not in VALID_COMMERCE_QUOTE_STATUSES:
            raise CommerceValidationError(
                f"Invalid status '{status}'. Allowed: {', '.join(sorted(VALID_COMMERCE_QUOTE_STATUSES))}."
            )
        target_status = clean_status
        if target_status != quote.status:
            updated_fields.append("status")

    if target_status != "closed_won" and quote.status == "closed_won" and db.query(CommerceSale.id).filter_by(
        tenant_id=tenant_id, quote_id=quote.id
    ).first():
        raise CommerceValidationError("Esta cotización ya tiene una venta registrada.")

    target_next_action = quote.next_action_at
    if "next_action_at" in provided:
        target_next_action = _parse_iso_datetime_utc(next_action_at)
        updated_fields.append("next_action_at")

    if target_status in OPEN_COMMERCE_QUOTE_STATUSES and target_next_action is None:
        raise CommerceValidationError(
            "next_action_at is required when quote status is 'quoted' or 'follow_up'."
        )
    if target_status not in OPEN_COMMERCE_QUOTE_STATUSES:
        # Cleanly clear any stale next_action_at when closing a quote as won/lost
        if quote.next_action_at is not None and "next_action_at" not in updated_fields:
            updated_fields.append("next_action_at")
        target_next_action = None

    quote.status = target_status
    quote.next_action_at = target_next_action

    if "notes" in provided:
        quote.notes = (notes or "").strip() or None
        updated_fields.append("notes")
    if "valid_until" in provided:
        quote.valid_until = valid_until
        updated_fields.append("valid_until")
    if "customer_terms" in provided:
        quote.customer_terms = (customer_terms or "").strip() or None
        updated_fields.append("customer_terms")

    quote.updated_at = datetime.now(timezone.utc)
    db.flush()

    record_audit_event(
        db,
        "COMMERCE_QUOTE_UPDATED",
        "commerce_quote",
        "SUCCESS",
        actor=actor,
        resource_id=quote.quote_number,
        ip_address=ip_address,
        details={
            "quote_number": quote.quote_number,
            "status": quote.status,
            "updated_fields": ",".join(updated_fields) or "none",
        },
        commit=False,
    )
    db.commit()
    db.refresh(quote)

    return _hydrate_quotes(db, tenant_id, [quote])[0]


def get_commerce_quote(
    db: Session,
    tenant_id: int,
    quote_id: int,
) -> dict:
    quote = (
        db.query(CommerceQuoteModel)
        .filter(CommerceQuoteModel.id == quote_id, CommerceQuoteModel.tenant_id == tenant_id)
        .first()
    )
    if not quote:
        raise CommerceNotFoundError("Quote not found.")
    return _hydrate_quotes(db, tenant_id, [quote])[0]


# =========================================================================
# EXPLICIT CONTRACTS FOR CORE / DAILY QUEUE & WHATSAPP EVENTS (ZERO CYCLES)
# =========================================================================
def list_open_quotes_for_daily_queue(
    db: Session,
    tenant_id: int,
    *,
    today_start_utc: datetime,
    today_end_utc: datetime,
    cooling_cutoff_utc: datetime,
    now_utc: datetime,
    latest_logs_by_deal_id: dict[int, FollowUpLogModel],
) -> tuple[list[tuple[datetime, dict]], list[tuple[datetime, dict]]]:
    """Read-only contract returning open COMMERCE quotes projected for Tu Dia en NURA."""
    due_entries: list[tuple[datetime, dict]] = []
    cooling_entries: list[tuple[datetime, dict]] = []

    open_quotes = (
        db.query(CommerceQuoteModel)
        .filter(
            CommerceQuoteModel.tenant_id == tenant_id,
            CommerceQuoteModel.status.in_(list(OPEN_COMMERCE_QUOTE_STATUSES)),
        )
        .order_by(CommerceQuoteModel.next_action_at.asc(), CommerceQuoteModel.id.asc())
        .all()
    )
    if not open_quotes:
        return due_entries, cooling_entries

    q_ids = [q.id for q in open_quotes]
    q_lead_ids = {q.lead_id for q in open_quotes if q.lead_id is not None}
    q_cust_ids = {q.customer_id for q in open_quotes if q.customer_id is not None}

    q_leads = (
        {
            l.id: l
            for l in db.query(LeadModel)
            .filter(LeadModel.tenant_id == tenant_id, LeadModel.id.in_(q_lead_ids))
            .all()
        }
        if q_lead_ids
        else {}
    )
    q_custs = (
        {
            c.id: c
            for c in db.query(CustomerModel)
            .filter(CustomerModel.tenant_id == tenant_id, CustomerModel.id.in_(q_cust_ids))
            .all()
        }
        if q_cust_ids
        else {}
    )
    q_lines_map: dict[int, list[CommerceQuoteItemModel]] = {}
    for ln in (
        db.query(CommerceQuoteItemModel)
        .filter(CommerceQuoteItemModel.quote_id.in_(q_ids))
        .order_by(CommerceQuoteItemModel.id.asc())
        .all()
    ):
        q_lines_map.setdefault(ln.quote_id, []).append(ln)

    # B4: Prioritize the latest real follow-up log (channel != 'whatsapp_prepared') over an
    # abandoned whatsapp_prepared entry so opening/closing the WhatsApp modal never hides
    # the last negotiation note in Tu Dia en NURA.
    non_prepared_logs = (
        db.query(FollowUpLogModel)
        .filter(
            FollowUpLogModel.tenant_id == tenant_id,
            FollowUpLogModel.entity_type == "deal",
            FollowUpLogModel.entity_id.in_(q_ids),
            FollowUpLogModel.channel != WHATSAPP_EVENT_PREPARED,
        )
        .order_by(desc(FollowUpLogModel.created_at), desc(FollowUpLogModel.id))
        .all()
    )
    preferred_log_by_deal_id: dict[int, FollowUpLogModel] = {}
    for row in non_prepared_logs:
        eid = int(row.entity_id)
        if eid not in preferred_log_by_deal_id:
            preferred_log_by_deal_id[eid] = row

    for quote in open_quotes:
        if quote.customer_id is not None:
            cust = q_custs.get(quote.customer_id)
            c_type = "customer"
            c_name = cust.full_legal_name if cust else f"Cliente #{quote.customer_id}"
            c_phone = cust.phone_primary if cust else None
            c_code = cust.customer_number if cust else None
        else:
            ld = q_leads.get(quote.lead_id)
            c_type = "lead"
            c_name = ld.full_name if ld else f"Prospecto #{quote.lead_id}"
            c_phone = ld.phone_primary if ld else None
            c_code = ld.lead_number if ld else None

        lines = q_lines_map.get(quote.id, [])
        if len(lines) == 1:
            title_txt = f"Cotización · {lines[0].description}"
        elif len(lines) > 1:
            title_txt = f"Cotización · {lines[0].description} (+{len(lines) - 1} más)"
        else:
            title_txt = "Cotización comercial"

        dec_amt = Decimal(str(quote.total_amount or 0))
        amt_cents = int((dec_amt * Decimal("100")).quantize(Decimal("1")))
        amt_float = float(dec_amt.quantize(Decimal("0.01")))
        next_utc = _as_utc(quote.next_action_at)
        updated_utc = _as_utc(quote.updated_at) or _as_utc(quote.created_at)
        latest_log = latest_logs_by_deal_id.get(quote.id)
        preferred_log = preferred_log_by_deal_id.get(quote.id)
        if preferred_log is not None:
            resolved_last_note = preferred_log.message_summary
        elif latest_log is not None and latest_log.channel != WHATSAPP_EVENT_PREPARED:
            resolved_last_note = latest_log.message_summary
        elif quote.notes:
            resolved_last_note = quote.notes
        elif latest_log is not None:
            resolved_last_note = latest_log.message_summary
        else:
            resolved_last_note = None

        deal_item = {
            "source_module": "COMMERCE",
            "entity_type": "deal",
            "entity_id": quote.id,
            "interaction_id": None,
            "contact_type": c_type,
            "lead_id": quote.lead_id,
            "customer_id": quote.customer_id,
            "activity_type": None,
            "reference_code": quote.quote_number,
            "contact_code": c_code,
            "client_name": c_name,
            "phone": c_phone,
            "title": title_txt,
            "stage_or_status": quote.status,
            "amount": amt_float,
            "amount_cents": amt_cents if amt_cents > 0 else None,
            "currency": "MXN",
            "last_note": resolved_last_note,
            "quote_notes": quote.notes,
            "next_action_at": next_utc.isoformat() if next_utc else None,
            "last_contact_at": updated_utc.isoformat() if updated_utc else None,
            "cadence_step": 0,
            "due_date": None,
        }

        if next_utc is not None and next_utc <= today_end_utc:
            item_due = dict(deal_item)
            item_due["urgency_label"] = "Atrasado" if next_utc < today_start_utc else "Vence hoy"
            due_entries.append((next_utc, item_due))

        if updated_utc is not None and updated_utc < cooling_cutoff_utc:
            item_cool = dict(deal_item)
            hours_since = int((now_utc - updated_utc).total_seconds() // 3600)
            item_cool["urgency_label"] = f"+{hours_since}h sin avance"
            cooling_entries.append((updated_utc, item_cool))

    return due_entries, cooling_entries


def mark_quote_whatsapp_event(
    db: Session,
    tenant_id: int,
    actor: UserModel,
    quote_id: int,
    *,
    event_type: str,
    message_text: Optional[str] = None,
    template_mode: str = "share",
    ip_address: Optional[str] = None,
    commit: bool = True,
) -> dict:
    """Explicit 3-event WhatsApp lifecycle contract for COMMERCE quotes.

    - `whatsapp_prepared`: generates/logs prepared message; NO status or schedule mutation.
    - `whatsapp_open_requested`: logs wa.me open request; NO status, cadence, or schedule mutation.
    - `whatsapp_send_confirmed`: logs manual rep confirmation of send and touches `updated_at`;
      preserves commercial status and any agreed `next_action_at`.
    """
    clean_event = (event_type or "").strip().lower()
    if clean_event not in VALID_WHATSAPP_EVENTS:
        raise CommerceValidationError(
            f"Invalid WhatsApp event '{event_type}'. Allowed: {', '.join(VALID_WHATSAPP_EVENTS)}."
        )

    quote = (
        db.query(CommerceQuoteModel)
        .filter(CommerceQuoteModel.id == quote_id, CommerceQuoteModel.tenant_id == tenant_id)
        .with_for_update()
        .first()
    )
    if not quote:
        raise CommerceNotFoundError("Quote not found.")

    lines = (
        db.query(CommerceQuoteItemModel)
        .filter(CommerceQuoteItemModel.quote_id == quote.id)
        .order_by(CommerceQuoteItemModel.id.asc())
        .all()
    )
    tenant = db.query(TenantModel).filter(TenantModel.id == tenant_id).first()
    org_name = tenant.name if tenant and tenant.name else "NURA"

    if quote.customer_id is not None:
        cust = (
            db.query(CustomerModel)
            .filter(CustomerModel.id == quote.customer_id, CustomerModel.tenant_id == tenant_id)
            .first()
        )
        contact_name = cust.full_legal_name if cust else f"Cliente #{quote.customer_id}"
        client_short = short_client_name(contact_name, cust.first_name if cust else None)
        raw_phone = cust.phone_primary if cust else None
    else:
        ld = (
            db.query(LeadModel)
            .filter(LeadModel.id == quote.lead_id, LeadModel.tenant_id == tenant_id)
            .first()
        )
        contact_name = ld.full_name if ld else f"Prospecto #{quote.lead_id}"
        client_short = short_client_name(contact_name, ld.first_name if ld else None)
        raw_phone = ld.phone_primary if ld else None

    custom_msg = (message_text or "").strip()
    if custom_msg:
        final_message = custom_msg
    elif (template_mode or "").strip().lower() == "followup":
        amt_cents = int((Decimal(str(quote.total_amount or 0)) * Decimal("100")).quantize(Decimal("1")))
        final_message = build_commerce_quote_followup_message(
            client_name=client_short,
            quote_number=quote.quote_number,
            amount_cents=amt_cents,
            currency="MXN",
            org_name=org_name,
        )
    else:
        final_message = build_commerce_quote_share_message(
            client_name=client_short,
            quote_number=quote.quote_number,
            items=[serialize_commerce_quote_line(ln) for ln in lines],
            total_amount=_q2(quote.total_amount),
            currency="MXN",
            customer_terms=quote.customer_terms,
        )

    now_utc = datetime.now(timezone.utc)
    whatsapp_url = build_whatsapp_url(raw_phone, final_message)

    # Commercial follow-up history lives in FollowUpLogModel (never mixed with AuditLogModel)
    log_entry = FollowUpLogModel(
        tenant_id=tenant_id,
        entity_type="deal",
        entity_id=quote.id,
        user_id=actor.id,
        channel=clean_event,
        message_summary=final_message,
        created_at=now_utc,
    )
    db.add(log_entry)

    # Only manual send confirmation counts as an effective commercial touch
    if clean_event == WHATSAPP_EVENT_SEND_CONFIRMED:
        quote.updated_at = now_utc

    db.flush()

    audit_event_map = {
        WHATSAPP_EVENT_PREPARED: "WHATSAPP_PREPARED",
        WHATSAPP_EVENT_OPEN_REQUESTED: "WHATSAPP_OPEN_REQUESTED",
        WHATSAPP_EVENT_SEND_CONFIRMED: "WHATSAPP_SEND_CONFIRMED",
    }
    record_audit_event(
        db,
        audit_event_map[clean_event],
        "commerce_quote",
        "SUCCESS",
        actor=actor,
        resource_id=quote.quote_number,
        ip_address=ip_address,
        details={
            "quote_id": quote.id,
            "quote_number": quote.quote_number,
            "event": clean_event,
            "has_whatsapp_url": bool(whatsapp_url),
        },
        commit=False,
    )

    if commit:
        db.commit()

    return {
        "event": clean_event,
        "entity_type": "deal",
        "entity_id": quote.id,
        "quote_number": quote.quote_number,
        "status": quote.status,
        "contact_name": contact_name,
        "phone": raw_phone,
        "cadence_step": 0,
        "message": final_message,
        "whatsapp_url": whatsapp_url,
        "log_id": log_entry.id,
        "logged_at": now_utc.isoformat(),
    }


def apply_quote_daily_queue_result(
    db: Session,
    tenant_id: int,
    actor: UserModel,
    quote_id: int,
    *,
    note: str,
    channel: str,
    stage: Optional[str] = None,
    next_action_at: Optional[str] = None,
    ip_address: Optional[str] = None,
) -> dict:
    """Explicit write contract for Tu Dia en NURA follow-up results on COMMERCE quotes.

    Preserves `quote.notes` (internal notes) untouched; stores the follow-up note
    strictly in `FollowUpLogModel`; clears `next_action_at` on `closed_won`/`closed_lost`;
    and emits `COMMERCE_QUOTE_UPDATED` audit whenever `status` or `next_action_at` changes.
    """
    quote = (
        db.query(CommerceQuoteModel)
        .filter(CommerceQuoteModel.id == quote_id, CommerceQuoteModel.tenant_id == tenant_id)
        .with_for_update()
        .first()
    )
    if not quote:
        raise CommerceNotFoundError("Quote not found.")

    note_clean = (note or "").strip()
    if not note_clean:
        raise CommerceValidationError("Follow-up note cannot be empty.")

    old_status = quote.status
    old_next_action = _as_utc(quote.next_action_at)

    target_status = old_status
    if stage is not None and stage.strip():
        cand_status = stage.strip().lower()
        if cand_status not in VALID_COMMERCE_QUOTE_STATUSES:
            raise CommerceValidationError(
                f"Invalid quote status '{stage}'. Allowed: {', '.join(sorted(VALID_COMMERCE_QUOTE_STATUSES))}."
            )
        target_status = cand_status

    if target_status != "closed_won" and quote.status == "closed_won" and db.query(CommerceSale.id).filter_by(
        tenant_id=tenant_id, quote_id=quote.id
    ).first():
        raise CommerceValidationError("Esta cotización ya tiene una venta registrada.")

    parsed_next_action = _parse_iso_datetime_utc(next_action_at)
    final_next_action_utc: Optional[datetime] = None

    if target_status in OPEN_COMMERCE_QUOTE_STATUSES:
        if parsed_next_action is not None:
            final_next_action_utc = parsed_next_action
        elif old_next_action is not None:
            final_next_action_utc = old_next_action
        else:
            raise CommerceValidationError(
                "next_action_at is required when quote status is 'quoted' or 'follow_up'."
            )
    else:
        # Explicitly clear next_action_at when closing won or lost
        final_next_action_utc = None

    now_utc = datetime.now(timezone.utc)
    updated_fields: list[str] = []
    if target_status != old_status:
        quote.status = target_status
        updated_fields.append("status")
    if final_next_action_utc != old_next_action:
        quote.next_action_at = final_next_action_utc
        updated_fields.append("next_action_at")

    # Never overwrite quote.notes (internal notes); touch updated_at on follow-up
    quote.updated_at = now_utc

    log_entry = FollowUpLogModel(
        tenant_id=tenant_id,
        entity_type="deal",
        entity_id=quote.id,
        user_id=actor.id,
        channel=channel,
        message_summary=note_clean,
        created_at=now_utc,
    )
    db.add(log_entry)
    db.flush()

    if updated_fields:
        record_audit_event(
            db,
            "COMMERCE_QUOTE_UPDATED",
            "commerce_quote",
            "SUCCESS",
            actor=actor,
            resource_id=quote.quote_number,
            ip_address=ip_address,
            details={
                "quote_number": quote.quote_number,
                "status": quote.status,
                "updated_fields": ",".join(updated_fields),
                "source": "daily_queue",
            },
            commit=False,
        )

    contact_type = "customer" if quote.customer_id is not None else "lead"
    contact_name = None
    lead_stage = None
    if quote.customer_id is not None:
        cust = (
            db.query(CustomerModel)
            .filter(CustomerModel.id == quote.customer_id, CustomerModel.tenant_id == tenant_id)
            .first()
        )
        contact_name = cust.full_legal_name if cust else f"Cliente #{quote.customer_id}"
    else:
        ld = (
            db.query(LeadModel)
            .filter(LeadModel.id == quote.lead_id, LeadModel.tenant_id == tenant_id)
            .first()
        )
        contact_name = ld.full_name if ld else f"Prospecto #{quote.lead_id}"
        lead_stage = ld.stage if ld else None

    return {
        "log_id": log_entry.id,
        "entity_type": "deal",
        "entity_id": quote.id,
        "quote_number": quote.quote_number,
        "lead_id": quote.lead_id,
        "lead_stage": lead_stage,
        "customer_id": quote.customer_id,
        "contact_type": contact_type,
        "contact_name": contact_name,
        "channel": channel,
        "stage": quote.status,
        "next_action_at": final_next_action_utc.isoformat() if final_next_action_utc else None,
        "next_action_note": note_clean,
        "last_contact_at": None,
        "logged_at": now_utc.isoformat(),
    }

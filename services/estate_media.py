"""Unit gallery. Only sanitized still images are persisted, never originals."""

from hashlib import sha256
from io import BytesIO
from threading import BoundedSemaphore

from fastapi import HTTPException
from PIL import Image, ImageOps
from sqlalchemy.exc import IntegrityError

from models import RealEstateMedia as Media, RealEstateUnit as Unit
from services.audit import record_audit_event
from services.real_estate import get

MAX_BYTES = 12 * 1024 * 1024
MAX_PHOTOS = 16
_decode_slot = BoundedSemaphore(1)


def encode(image, edge, quality):
    image.thumbnail((edge, edge), Image.Resampling.LANCZOS)
    output = BytesIO()
    image.save(output, "JPEG", quality=quality, optimize=True)
    return output.getvalue()


def sanitize(data):
    if not _decode_slot.acquire(blocking=False):
        raise HTTPException(429, "PHOTO_BUSY")
    try:
        with Image.open(BytesIO(data), formats=("JPEG", "PNG", "WEBP")) as source:
            if source.width * source.height > 25_000_000 or getattr(
                source, "is_animated", False
            ):
                raise HTTPException(422, "PHOTO_INVALID")
            source.draft("RGB", (1920, 1920))
            source.thumbnail((1920, 1920))
            ImageOps.exif_transpose(source, in_place=True)
            rgba = source.convert("RGBA")
            clean = Image.new("RGB", source.size, "white")
            clean.paste(rgba, mask=rgba.getchannel("A"))
            full = encode(clean, 1920, 84)
            if len(full) > 2 * 1024 * 1024:
                full = encode(clean, 1440, 75)
            if len(full) > 2 * 1024 * 1024:
                raise HTTPException(413, "PHOTO_SIZE")
            return full, encode(clean, 480, 78)
    except (
        OSError,
        ValueError,
        SyntaxError,
        Image.DecompressionBombError,
        OverflowError,
    ):
        raise HTTPException(422, "PHOTO_INVALID")
    finally:
        _decode_slot.release()


def photos(db, user, key):
    return (
        db.query(Media)
        .filter_by(tenant_id=user.tenant_id, unit_id=key)
        .order_by(Media.position)
    )


def gallery(db, user, key):
    get(db, user, Unit, key)
    return [{"id": r.id, "size_bytes": r.size_bytes} for r in photos(db, user, key)]


def covers(db, user, result):
    rows = {x["id"]: x for x in result["items"]}
    if rows:
        for unit_id, photo_id in (
            db.query(Media.unit_id, Media.id)
            .filter(Media.tenant_id == user.tenant_id, Media.unit_id.in_(rows))
            .order_by(Media.position)
        ):
            rows[unit_id].setdefault("cover_id", photo_id)
    return result


def finish(db, user, key, photo_id, action):
    record_audit_event(
        db,
        "RE_PHOTO_" + action,
        "re_units",
        "SUCCESS",
        actor=user,
        resource_id=str(key),
        details={"media_id": photo_id},
        commit=False,
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "PHOTO_CONFLICT")
    return {"id": photo_id}


def upload(db, user, key, data):
    get(db, user, Unit, key)
    full, thumb = sanitize(data)
    get(db, user, Unit, key, lock=True)
    items = photos(db, user, key).all()
    if len(items) >= MAX_PHOTOS:
        raise HTTPException(409, "PHOTO_LIMIT")
    row = Media(
        tenant_id=user.tenant_id,
        unit_id=key,
        uploaded_by=user.id,
        usage_confirmed=True,
        position=items[-1].position + 1 if items else 0,
        digest=sha256(full).hexdigest(),
        content_type="image/jpeg",
        size_bytes=len(full),
        image=full,
        thumbnail=thumb,
    )
    db.add(row)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "PHOTO_CONFLICT")
    return finish(db, user, key, row.id, "UPLOADED")


def change(db, user, key, photo_id, remove=False):
    get(db, user, Unit, key, lock=True)
    query = photos(db, user, key)
    photo = query.filter_by(id=photo_id).first()
    if not photo:
        raise HTTPException(404, "NOT_FOUND")
    if remove:
        db.delete(photo)
    elif photo.position != query.first().position:
        photo.position = query.first().position - 1
    return finish(db, user, key, photo_id, "REMOVED" if remove else "COVER")

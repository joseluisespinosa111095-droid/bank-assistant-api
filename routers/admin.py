import json
import os
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import text
from sqlalchemy.orm import Session

from core.config import VALID_ROLES, logger, pwd_context
from core.schema_guard import is_auth_security_schema_ready
from core.security import get_client_ip, hash_token, mask_email_for_audit
from dependencies.auth import require_roles, verify_csrf
from dependencies.db import get_db
from models import AuditLogModel, PasswordResetTokenModel, SessionModel, UserModel
from schemas.auth import UserRegister, UserUpdateByAdmin
from services.audit import record_audit_event

router = APIRouter()


# --- TEAM MANAGEMENT ENDPOINTS ---
@router.post("/api/auth/register", dependencies=[Depends(verify_csrf)])
def register(
    user_data: UserRegister,
    request: Request,
    admin: UserModel = Depends(require_roles("OWNER_ADMIN")),
    db: Session = Depends(get_db)
):
    ip = get_client_ip(request)
    email_clean = user_data.email.strip().lower()

    if user_data.role not in VALID_ROLES:
        raise HTTPException(status_code=400, detail=f"Invalid role. Allowed: {', '.join(sorted(VALID_ROLES))}")

    if db.query(UserModel).filter(UserModel.email == email_clean).first():
        record_audit_event(
            db, "USER_CREATE_DUPLICATE", "user", "ERROR",
            actor=admin, resource_id=mask_email_for_audit(email_clean), ip_address=ip, commit=True
        )
        raise HTTPException(status_code=400, detail="Email is already registered")

    try:
        new_user = UserModel(
            tenant_id=admin.tenant_id,
            email=email_clean,
            full_name=user_data.full_name.strip() if user_data.full_name else None,
            password_hash=pwd_context.hash(user_data.password),
            role=user_data.role,
            is_superadmin=False,
            is_active=True
        )
        db.add(new_user)
        db.flush()

        record_audit_event(
            db, "USER_CREATED", "user", "SUCCESS",
            actor=admin, resource_id=str(new_user.id), ip_address=ip,
            details={"assigned_role": new_user.role}, commit=False
        )
        db.commit()
        db.refresh(new_user)
        return {
            "message": "Team member created successfully",
            "id": new_user.id,
            "email": new_user.email,
            "full_name": new_user.full_name,
            "role": new_user.role
        }
    except Exception as e:
        db.rollback()
        logger.error(f"User creation rollback: {type(e).__name__}")
        raise HTTPException(status_code=500, detail="Failed to create user with audit trail.")


@router.get("/api/admin/users")
def list_team_users(
    admin: UserModel = Depends(require_roles("OWNER_ADMIN")),
    db: Session = Depends(get_db)
):
    users = (
        db.query(UserModel)
        .filter(UserModel.tenant_id == admin.tenant_id)
        .order_by(UserModel.id.asc())
        .all()
    )
    return [{
        "id": u.id,
        "email": u.email,
        "full_name": u.full_name,
        "role": u.role,
        "is_active": u.is_active,
        "created_at": u.created_at
    } for u in users]


@router.patch("/api/admin/users/{target_user_id}", dependencies=[Depends(verify_csrf)])
def update_team_user(
    target_user_id: int,
    payload: UserUpdateByAdmin,
    request: Request,
    admin: UserModel = Depends(require_roles("OWNER_ADMIN")),
    db: Session = Depends(get_db)
):
    ip = get_client_ip(request)
    try:
        target = (
            db.query(UserModel)
            .filter(UserModel.id == target_user_id, UserModel.tenant_id == admin.tenant_id)
            .with_for_update()
            .first()
        )
        if not target:
            raise HTTPException(status_code=404, detail="User not found")

        new_role = payload.role if payload.role is not None else target.role
        new_active = payload.is_active if payload.is_active is not None else target.is_active

        if new_role not in VALID_ROLES:
            raise HTTPException(status_code=400, detail="Invalid role specified")

        if target.id == admin.id and (new_role != "OWNER_ADMIN" or not new_active):
            raise HTTPException(
                status_code=400,
                detail="You cannot demote or deactivate your own OWNER_ADMIN account."
            )

        if target.role == "OWNER_ADMIN" and (new_role != "OWNER_ADMIN" or not new_active):
            active_owner_rows = (
                db.query(UserModel.id)
                .filter(
                    UserModel.tenant_id == admin.tenant_id,
                    UserModel.role == "OWNER_ADMIN",
                    UserModel.is_active.is_(True)
                )
                .with_for_update()
                .all()
            )
            if len(active_owner_rows) <= 1:
                raise HTTPException(
                    status_code=400,
                    detail="Cannot demote or deactivate the last active OWNER_ADMIN."
                )

        if payload.full_name is not None:
            target.full_name = payload.full_name.strip() or None
        target.role = new_role
        target.is_active = new_active

        if not new_active:
            db.query(SessionModel).filter(SessionModel.user_id == target.id).delete()

        record_audit_event(
            db, "USER_UPDATED", "user", "SUCCESS",
            actor=admin, resource_id=str(target.id), ip_address=ip,
            details={"role": target.role, "is_active": target.is_active}, commit=False
        )
        db.commit()
        return {
            "message": "Team member updated",
            "id": target.id,
            "role": target.role,
            "is_active": target.is_active
        }
    except HTTPException:
        db.rollback()
        raise
    except Exception as e:
        db.rollback()
        logger.error(f"User update failed: {type(e).__name__}")
        raise HTTPException(status_code=500, detail="Could not update user.")


@router.post("/api/admin/users/{target_user_id}/reset-password", dependencies=[Depends(verify_csrf)])
def admin_issue_password_reset_link(
    target_user_id: int,
    request: Request,
    admin: UserModel = Depends(require_roles("OWNER_ADMIN")),
    db: Session = Depends(get_db)
):
    """OWNER_ADMIN assisted password reset (tenant-isolated, reuses PasswordResetTokenModel)."""
    ip = get_client_ip(request)
    if not is_auth_security_schema_ready(db):
        raise HTTPException(status_code=503, detail="Password recovery service is not active yet.")

    now_utc = datetime.now(timezone.utc)
    expires_in_minutes = 30
    expires_at = now_utc + timedelta(minutes=expires_in_minutes)

    try:
        target = (
            db.query(UserModel)
            .filter(UserModel.id == target_user_id, UserModel.tenant_id == admin.tenant_id)
            .with_for_update()
            .first()
        )
        if not target:
            raise HTTPException(status_code=404, detail="User not found")

        if not target.is_active:
            raise HTTPException(
                status_code=400,
                detail="Cannot issue a password reset link for an inactive user. Reactivate the account first."
            )

        # Invalidate all prior unconsumed reset tokens for this user so single-active constraint holds
        db.execute(
            text("""
                UPDATE password_reset_tokens
                SET used_at = :now_utc
                WHERE user_id = :user_id
                  AND used_at IS NULL
            """),
            {"now_utc": now_utc, "user_id": target.id}
        )

        raw_token = secrets.token_urlsafe(32)
        token_hash_val = hash_token(raw_token)

        db.add(PasswordResetTokenModel(
            user_id=target.id,
            token_hash=token_hash_val,
            created_at=now_utc,
            expires_at=expires_at,
            used_at=None,
            request_ip=ip
        ))

        revoked_sessions = (
            db.query(SessionModel)
            .filter(SessionModel.user_id == target.id)
            .delete(synchronize_session=False)
        )

        record_audit_event(
            db, "ADMIN_PASSWORD_RESET_ISSUED", "user", "SUCCESS",
            actor=admin, resource_id=str(target.id), ip_address=ip,
            details={
                "target_user_id": target.id,
                "expires_in_minutes": expires_in_minutes,
                "sessions_revoked": revoked_sessions,
            },
            commit=False
        )
        db.commit()

        base_url = os.getenv("PASSWORD_RESET_BASE_URL", "").strip().rstrip("/")
        if not base_url:
            base_url = f"{request.url.scheme}://{request.url.netloc}".rstrip("/")
        reset_url = f"{base_url}/?reset_token={raw_token}"

        return {
            "user_id": target.id,
            "email": target.email,
            "reset_url": reset_url,
            "expires_in_minutes": expires_in_minutes,
            "sessions_revoked": revoked_sessions,
        }
    except HTTPException:
        db.rollback()
        raise
    except Exception as e:
        db.rollback()
        logger.error(f"Admin password reset failed: {type(e).__name__}")
        raise HTTPException(status_code=500, detail="Could not generate password reset link.")


@router.get("/api/admin/audit-logs")
def get_audit_logs(
    limit: int = 40,
    admin: UserModel = Depends(require_roles("OWNER_ADMIN")),
    db: Session = Depends(get_db)
):
    safe_limit = min(max(1, limit), 100)
    logs = (
        db.query(AuditLogModel)
        .filter(
            AuditLogModel.tenant_id == admin.tenant_id,
            AuditLogModel.scope == "TENANT"
        )
        .order_by(AuditLogModel.id.desc())
        .limit(safe_limit)
        .all()
    )
    return [{
        "id": l.id,
        "created_at": l.created_at,
        "actor_user_id": l.actor_user_id,
        "actor_role": l.actor_role,
        "event_type": l.event_type,
        "resource_type": l.resource_type,
        "resource_id": l.resource_id,
        "outcome": l.outcome,
        "ip_address": l.ip_address,
        "details": json.loads(l.details_json) if l.details_json else None
    } for l in logs]

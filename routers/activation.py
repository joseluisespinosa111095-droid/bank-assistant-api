from typing import Literal

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from dependencies.auth import require_module, require_roles, require_superadmin, verify_csrf
from dependencies.db import get_db
from models import TenantModel, UserModel
from services.activation import GUIDE, adoption, events, progress, results
from services.audit import record_audit_event
from services.modules import is_module_enabled

router = APIRouter()
owner = require_roles("OWNER_ADMIN")
core = require_module("CORE")


def checklist(db, tenant):
    ids = [tenant.id] if is_module_enabled(db, tenant.id, "COMMERCE") else []
    estate = [tenant.id] if is_module_enabled(db, tenant.id, "REAL_ESTATE") else []
    return progress(db, [tenant], ids, estate)[tenant.id]


@router.get("/api/onboarding", dependencies=[Depends(core)])
def onboarding(response: Response, user: UserModel = Depends(owner), db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "private, no-store"
    return checklist(db, user.tenant)


@router.post("/api/onboarding/queue", dependencies=[Depends(core), Depends(verify_csrf)])
def review_queue(user: UserModel = Depends(owner), db: Session = Depends(get_db)):
    tenant = db.query(TenantModel).filter_by(id=user.tenant_id).with_for_update().one()
    if not events(db, [tenant.id], [GUIDE]).first():
        record_audit_event(db, GUIDE, "tenant", "SUCCESS", actor=user,
                           resource_id=str(tenant.id), commit=False)
    db.commit()
    return checklist(db, tenant)


@router.get("/api/commerce/results", dependencies=[Depends(require_module("COMMERCE"))])
def commercial_results(response: Response, period: Literal["today", "7d", "30d", "month"] = "7d",
                       user: UserModel = Depends(require_roles("OWNER_ADMIN", "CREDIT_ADVISOR",
                           "SALES_AGENT", "OPERATIONS_OFFICER")), db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "private, no-store"
    return results(db, user.tenant_id, period)


@router.get("/api/platform/adoption", dependencies=[Depends(require_superadmin)])
def tenant_adoption(response: Response, db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "private, no-store"
    return adoption(db)

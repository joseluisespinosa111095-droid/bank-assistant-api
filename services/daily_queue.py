"""Transversal active follow-up engine ("Tu Dia en NURA") in CORE.

Aggregates actionable daily follow-ups from:
- CORE (`leads`: due today / overdue `next_action_at`, and cooling down >72h without contact)
- LENDING (`loans` + `loan_installments`: overdue or due within 48h, ONLY when LENDING is enabled)
- BROKER (`broker_cases`: actionable cases with offers received or stale >72h, ONLY when BROKER is enabled)

Enforces strict tenant isolation (`tenant_id`), zero cross-module leakage when a vertical is disabled,
and the "zero orphan leads" rule on active follow-up results.
"""
from datetime import datetime, time, timedelta, timezone
from typing import Optional

from sqlalchemy import desc
from sqlalchemy.orm import Session

from core.config import (
    CLOSED_LEAD_STAGES,
    QUALIFIED_OR_LATER_STAGES,
    VALID_FOLLOW_UP_CHANNELS,
    VALID_LEAD_STAGES,
)
from core.utils import get_crm_timezone, get_local_day_bounds_utc
from models import (
    BrokerCaseModel,
    CustomerModel,
    FollowUpLogModel,
    InteractionModel,
    LeadModel,
    LeadStageHistoryModel,
    LoanInstallmentModel,
    LoanModel,
    TenantModel,
    UserModel,
)
from services.commerce import (
    CommerceNotFoundError,
    CommerceValidationError,
    apply_quote_daily_queue_result,
    list_open_quotes_for_daily_queue,
    mark_quote_whatsapp_event,
)
from services.modules import (
    BROKER_MODULE_CODE,
    COMMERCE_MODULE_CODE,
    CORE_MODULE_CODE,
    LENDING_MODULE_CODE,
    get_enabled_module_codes,
    is_module_enabled,
)
from services.whatsapp_helper import (
    VALID_WHATSAPP_EVENTS,
    WHATSAPP_EVENT_OPEN_REQUESTED,
    WHATSAPP_EVENT_PREPARED,
    WHATSAPP_EVENT_SEND_CONFIRMED,
    build_broker_case_nudge_message,
    build_commerce_quote_followup_message as build_commerce_quote_nudge_message,
    build_customer_appointment_nudge_message,
    build_lead_nudge_message,
    build_loan_nudge_message,
    build_whatsapp_url,
    format_mxn_from_cents as _format_mxn_from_cents,
    normalize_whatsapp_phone,
    short_client_name as _short_client_name,
)

MAX_CADENCE_STEP = 3
COOLING_DOWN_HOURS = 72
COLLECTIONS_LOOKAHEAD_DAYS = 2
SUPPORTED_QUEUE_ENTITY_TYPES = ("lead", "customer", "loan", "broker_case", "deal")
OPEN_BROKER_CASE_STATUSES = ("DRAFT", "SUBMITTED", "OFFERS_RECEIVED")
CHANNEL_TO_INTERACTION_TYPE = {
    "whatsapp": "WHATSAPP",
    "call": "CALL",
    "meeting": "MEETING",
    "email": "EMAIL",
    "note": "NOTE",
}


class DailyQueueError(Exception):
    def __init__(self, message: str, *, status_code: int = 400, error_code: str = "DAILY_QUEUE_ERROR"):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.error_code = error_code


class DailyQueueNotFoundError(DailyQueueError):
    def __init__(self, message: str):
        super().__init__(message, status_code=404, error_code="NOT_FOUND")


class DailyQueueValidationError(DailyQueueError):
    def __init__(self, message: str):
        super().__init__(message, status_code=422, error_code="VALIDATION_ERROR")


class DailyQueueModuleForbiddenError(DailyQueueError):
    def __init__(self, module_code: str):
        self.module_code = module_code
        super().__init__(
            f"Module '{module_code}' is not enabled for this organization.",
            status_code=403,
            error_code="MODULE_ACCESS_DENIED",
        )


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
        raise DailyQueueValidationError(f"Invalid next_action_at datetime format: {raw_value}") from exc


def _fetch_latest_logs_map(db: Session, tenant_id: int) -> dict[tuple[str, int], FollowUpLogModel]:
    logs = (
        db.query(FollowUpLogModel)
        .filter(FollowUpLogModel.tenant_id == tenant_id)
        .order_by(desc(FollowUpLogModel.created_at), desc(FollowUpLogModel.id))
        .all()
    )
    latest: dict[tuple[str, int], FollowUpLogModel] = {}
    for row in logs:
        key = (row.entity_type, int(row.entity_id))
        if key not in latest:
            latest[key] = row
    return latest


def get_daily_queue(db: Session, *, tenant_id: int, viewer=None, enabled_modules=None) -> dict:
    if enabled_modules is None or viewer is None or viewer.tenant_id != tenant_id:
        enabled_modules = get_enabled_module_codes(db, tenant_id, is_superadmin=False)
    has_lending = LENDING_MODULE_CODE in enabled_modules
    has_broker = BROKER_MODULE_CODE in enabled_modules
    has_commerce = COMMERCE_MODULE_CODE in enabled_modules

    now_utc = datetime.now(timezone.utc)
    today_start_utc, today_end_utc, _, today_local = get_local_day_bounds_utc()
    cooling_cutoff_utc = now_utc - timedelta(hours=COOLING_DOWN_HOURS)
    crm_tz = get_crm_timezone()

    latest_logs = _fetch_latest_logs_map(db, tenant_id)

    # 1. CORE open leads -> feed due_today and cooling_down
    open_leads = (
        db.query(LeadModel)
        .filter(
            LeadModel.tenant_id == tenant_id,
            LeadModel.stage.notin_(list(CLOSED_LEAD_STAGES)),
        )
        .all()
    )

    due_today_entries: list[tuple[datetime, dict]] = []
    cooling_entries: list[tuple[datetime, dict]] = []

    for lead in open_leads:
        effective_next = _as_utc(lead.next_action_at) or _as_utc(lead.next_follow_up_at)
        effective_last_contact = (
            _as_utc(lead.last_contact_at)
            or _as_utc(lead.last_contacted_at)
            or _as_utc(lead.created_at)
        )
        latest_log = latest_logs.get(("lead", lead.id))
        last_note = (
            lead.next_action_note
            or (latest_log.message_summary if latest_log else None)
            or lead.summary_notes
        )
        amount_cents = int(lead.requested_amount_cents or 0)
        amount_value = round(amount_cents / 100.0, 2) if amount_cents > 0 else None

        lead_activity_type = (lead.next_follow_up_type or "").upper()
        if lead_activity_type not in ("CALL", "MEETING"):
            lead_activity_type = None

        base_item = {
            "source_module": CORE_MODULE_CODE,
            "entity_type": "lead",
            "entity_id": lead.id,
            "interaction_id": None,
            "contact_type": "lead",
            "activity_type": lead_activity_type,
            "reference_code": lead.lead_number,
            "client_name": lead.full_name,
            "phone": lead.phone_primary,
            "title": lead.product_interest,
            "stage_or_status": lead.stage,
            "amount": amount_value,
            "amount_cents": amount_cents if amount_cents > 0 else None,
            "currency": lead.currency or "MXN",
            "last_note": last_note,
            "next_action_at": effective_next.isoformat() if effective_next else None,
            "last_contact_at": effective_last_contact.isoformat() if effective_last_contact else None,
            "cadence_step": int(lead.cadence_step or 0),
            "due_date": None,
        }

        if effective_next is not None and effective_next <= today_end_utc:
            item_due = dict(base_item)
            item_due["urgency_label"] = "Atrasado" if effective_next < today_start_utc else "Vence hoy"
            due_today_entries.append((effective_next, item_due))

        booked = lead_activity_type == "MEETING" and effective_next and effective_next > now_utc
        if not booked and effective_last_contact is not None and effective_last_contact < cooling_cutoff_utc:
            item_cool = dict(base_item)
            hours_since = int((now_utc - effective_last_contact).total_seconds() // 3600)
            item_cool["urgency_label"] = f"+{hours_since}h sin contacto"
            cooling_entries.append((effective_last_contact, item_cool))

    # 1B. CORE scheduled calls & in-person appointments for Customers due today or overdue
    cust_inter_rows = (
        db.query(InteractionModel, CustomerModel)
        .join(
            CustomerModel,
            (InteractionModel.tenant_id == CustomerModel.tenant_id)
            & (InteractionModel.customer_id == CustomerModel.id),
        )
        .filter(
            InteractionModel.tenant_id == tenant_id,
            InteractionModel.lead_id.is_(None),
            InteractionModel.customer_id.isnot(None),
            InteractionModel.next_follow_up_at.isnot(None),
            InteractionModel.next_follow_up_at <= today_end_utc,
        )
        .order_by(InteractionModel.next_follow_up_at.asc(), InteractionModel.id.asc())
        .all()
    )
    grouped_cust_appts: dict[int, dict] = {}
    for inter, customer in cust_inter_rows:
        inter_utc = _as_utc(inter.next_follow_up_at)
        if inter_utc is None:
            continue
        bucket = grouped_cust_appts.get(customer.id)
        if bucket is None:
            grouped_cust_appts[customer.id] = {
                "customer": customer,
                "earliest": inter,
                "earliest_utc": inter_utc,
                "count": 1,
            }
        else:
            bucket["count"] += 1
            # Preserve one customer card while giving an imminent visit precedence over an older call.
            def soon(row, when):
                return row.next_follow_up_type == "MEETING" and now_utc <= when <= now_utc + timedelta(hours=1)
            if soon(inter, inter_utc) and not soon(bucket["earliest"], bucket["earliest_utc"]):
                bucket.update(earliest=inter, earliest_utc=inter_utc)

    for _, entry in grouped_cust_appts.items():
        customer: CustomerModel = entry["customer"]
        inter: InteractionModel = entry["earliest"]
        inter_utc: datetime = entry["earliest_utc"]
        pending_count: int = entry["count"]

        raw_ft = (inter.next_follow_up_type or "").upper()
        if raw_ft in ("CALL", "MEETING"):
            act_type = raw_ft
        elif (inter.interaction_type or "").upper() == "MEETING":
            act_type = "MEETING"
        else:
            act_type = "CALL"

        act_title = "Cita en persona" if act_type == "MEETING" else "Llamada programada"
        if pending_count > 1:
            act_title = f"{act_title} (+{pending_count - 1} más)"

        cust_item = {
            "source_module": CORE_MODULE_CODE,
            "entity_type": "customer",
            "entity_id": customer.id,
            "interaction_id": inter.id,
            "contact_type": "customer",
            "activity_type": act_type,
            "reference_code": customer.customer_number,
            "client_name": customer.full_legal_name,
            "phone": customer.phone_primary,
            "title": act_title,
            "stage_or_status": customer.status,
            "amount": None,
            "amount_cents": None,
            "currency": "MXN",
            "last_note": inter.content,
            "next_action_at": inter_utc.isoformat(),
            "last_contact_at": _as_utc(inter.created_at).isoformat() if inter.created_at else None,
            "cadence_step": 0,
            "due_date": None,
            "urgency_label": "Atrasado" if inter_utc < today_start_utc else "Vence hoy",
        }
        due_today_entries.append((inter_utc, cust_item))

    # 2. BROKER actionable open cases (ONLY when BROKER module is enabled)
    if has_broker:
        broker_rows = (
            db.query(BrokerCaseModel, CustomerModel)
            .join(
                CustomerModel,
                (BrokerCaseModel.tenant_id == CustomerModel.tenant_id)
                & (BrokerCaseModel.customer_id == CustomerModel.id),
            )
            .filter(
                BrokerCaseModel.tenant_id == tenant_id,
                BrokerCaseModel.status.in_(list(OPEN_BROKER_CASE_STATUSES)),
            )
            .all()
        )
        for case, customer in broker_rows:
            latest_log = latest_logs.get(("broker_case", case.id))
            last_touch = _as_utc(latest_log.created_at) if latest_log else (_as_utc(case.updated_at) or _as_utc(case.created_at))
            amount_cents = int(case.requested_amount_cents or 0)
            broker_item = {
                "source_module": BROKER_MODULE_CODE,
                "entity_type": "broker_case",
                "entity_id": case.id,
                "reference_code": case.case_number,
                "client_name": customer.full_legal_name,
                "phone": customer.phone_primary,
                "title": case.product_type,
                "stage_or_status": case.status,
                "amount": round(amount_cents / 100.0, 2) if amount_cents > 0 else None,
                "amount_cents": amount_cents if amount_cents > 0 else None,
                "currency": case.currency or "MXN",
                "last_note": (latest_log.message_summary if latest_log else None) or case.notes,
                "next_action_at": last_touch.isoformat() if last_touch else None,
                "last_contact_at": last_touch.isoformat() if last_touch else None,
                "cadence_step": 0,
                "due_date": None,
            }
            if case.status == "OFFERS_RECEIVED":
                item_offer = dict(broker_item)
                item_offer["urgency_label"] = "Oferta por revisar"
                due_today_entries.append((last_touch or now_utc, item_offer))
            elif last_touch is not None and last_touch < cooling_cutoff_utc:
                item_stale = dict(broker_item)
                hours_since = int((now_utc - last_touch).total_seconds() // 3600)
                item_stale["urgency_label"] = f"+{hours_since}h sin seguimiento"
                cooling_entries.append((last_touch, item_stale))

    # 2B. COMMERCE open quotes via explicit COMMERCE contract (ONLY when COMMERCE module is enabled)
    if has_commerce:
        latest_deal_logs = {
            eid: row
            for (etype, eid), row in latest_logs.items()
            if etype == "deal"
        }
        deal_due, deal_cooling = list_open_quotes_for_daily_queue(
            db,
            tenant_id,
            today_start_utc=today_start_utc,
            today_end_utc=today_end_utc,
            cooling_cutoff_utc=cooling_cutoff_utc,
            now_utc=now_utc,
            latest_logs_by_deal_id=latest_deal_logs,
        )
        # When a quote reminder points to its appointment, surface only the calendar task.
        # Keep unrelated follow-ups, even on the same contact, visible.
        if deal_due or deal_cooling:
            appointments = {
                (ref, _as_utc(at))
                for ref, at in db.query(InteractionModel.calendar_ref, InteractionModel.next_follow_up_at)
                .filter(InteractionModel.tenant_id == tenant_id,
                        InteractionModel.calendar_ref.like("quote/%"),
                        InteractionModel.next_follow_up_at.isnot(None)).all()
            }
            def independent(entry):
                item = entry[1]
                return (f"quote/{item['entity_id']}", _parse_iso_datetime_utc(item["next_action_at"])) not in appointments

            due_today_entries.extend(filter(independent, deal_due))
            cooling_entries.extend(filter(independent, deal_cooling))

    if "REAL_ESTATE" in enabled_modules and viewer and viewer.tenant_id == tenant_id and viewer.role in ("OWNER_ADMIN", "SALES_AGENT"):
        from services.estate_followups import queue
        estate_due, estate_cooling = queue(db, viewer, now_utc, today_end_utc, cooling_cutoff_utc)
        due_today_entries.extend(estate_due)
        cooling_entries.extend(estate_cooling)

    due_today_entries.sort(key=lambda pair: pair[0])
    cooling_entries.sort(key=lambda pair: pair[0])

    # 3. LENDING upcoming/overdue collections (ONLY when LENDING module is enabled)
    collections_due: list[dict] = []
    if has_lending:
        cutoff_date = today_local + timedelta(days=COLLECTIONS_LOOKAHEAD_DAYS)
        inst_rows = (
            db.query(LoanInstallmentModel, LoanModel, CustomerModel)
            .join(
                LoanModel,
                (LoanInstallmentModel.tenant_id == LoanModel.tenant_id)
                & (LoanInstallmentModel.loan_id == LoanModel.id),
            )
            .join(
                CustomerModel,
                (LoanModel.tenant_id == CustomerModel.tenant_id)
                & (LoanModel.customer_id == CustomerModel.id),
            )
            .filter(
                LoanInstallmentModel.tenant_id == tenant_id,
                LoanModel.tenant_id == tenant_id,
                LoanModel.status == "ACTIVE",
                LoanInstallmentModel.remaining_amount_cents > 0,
                LoanInstallmentModel.due_date <= cutoff_date,
            )
            .order_by(LoanInstallmentModel.due_date.asc(), LoanInstallmentModel.installment_number.asc())
            .all()
        )

        grouped_by_loan: dict[int, dict] = {}
        for inst, loan, customer in inst_rows:
            bucket = grouped_by_loan.get(loan.id)
            if bucket is None:
                grouped_by_loan[loan.id] = {
                    "loan": loan,
                    "customer": customer,
                    "earliest_inst": inst,
                    "due_cents": int(inst.remaining_amount_cents or 0),
                    "due_count": 1,
                }
            else:
                bucket["due_cents"] += int(inst.remaining_amount_cents or 0)
                bucket["due_count"] += 1

        collection_entries: list[tuple[tuple, dict]] = []
        for loan_id, entry in grouped_by_loan.items():
            loan: LoanModel = entry["loan"]
            customer: CustomerModel = entry["customer"]
            inst: LoanInstallmentModel = entry["earliest_inst"]
            due_cents = entry["due_cents"]
            due_count = entry["due_count"]

            due_dt_local = datetime.combine(inst.due_date, time(12, 0), tzinfo=crm_tz)
            due_dt_utc = due_dt_local.astimezone(timezone.utc)
            latest_log = latest_logs.get(("loan", loan.id))

            if inst.due_date < today_local:
                days_late = (today_local - inst.due_date).days
                urgency = f"Vencido ({days_late}d)"
            elif inst.due_date == today_local:
                urgency = "Vence hoy"
            else:
                urgency = f"Vence {inst.due_date.isoformat()}"

            installment_label = (
                f"Cuota #{inst.installment_number}"
                if due_count == 1
                else f"{due_count} cuotas (desde #{inst.installment_number})"
            )

            item = {
                "source_module": LENDING_MODULE_CODE,
                "entity_type": "loan",
                "entity_id": loan.id, "customer_id": customer.id,
                "reference_code": loan.loan_number,
                "client_name": customer.full_legal_name,
                "phone": customer.phone_primary,
                "title": f"{loan.product_name} · {installment_label}",
                "installment_count": due_count,
                "first_installment_cents": int(inst.remaining_amount_cents),
                "stage_or_status": loan.status,
                "amount": round(due_cents / 100.0, 2),
                "amount_cents": due_cents,
                "currency": loan.currency or "MXN",
                "last_note": (latest_log.message_summary if latest_log else None) or loan.notes,
                "next_action_at": due_dt_utc.isoformat(),
                "last_contact_at": _as_utc(latest_log.created_at).isoformat() if latest_log else None,
                "cadence_step": 0,
                "urgency_label": urgency,
                "due_date": inst.due_date.isoformat(),
            }
            collection_entries.append(((inst.due_date, -due_cents, loan.id), item))

        collection_entries.sort(key=lambda pair: pair[0])
        collections_due = [item for _, item in collection_entries]

    if has_commerce and (viewer is None or viewer.role in (
            "OWNER_ADMIN", "CREDIT_ADVISOR", "OPERATIONS_OFFICER", "SALES_AGENT")):
        from services.sales import upcoming_collections
        cutoff = today_local + timedelta(days=COLLECTIONS_LOOKAHEAD_DAYS)
        collections_due.extend(upcoming_collections(db, tenant_id, cutoff))
        collections_due.sort(key=lambda i: (i['due_date'], -i['amount_cents'], i['entity_id']))

    due_today = [item for _, item in due_today_entries]
    cooling_down = [item for _, item in cooling_entries]

    from services.intelligence import queue_priorities
    data = {
        "generated_at": now_utc.isoformat(),
        "enabled_modules": enabled_modules,
        "counts": {
            "due_today": len(due_today),
            "cooling_down": len(cooling_down),
            "collections_due": len(collections_due),
        },
        "due_today": due_today,
        "cooling_down": cooling_down,
        "collections_due": collections_due,
    }
    return queue_priorities(db, tenant_id, data, now_utc, today_local)


def _validate_entity_type_and_module(db: Session, tenant_id: int, entity_type: str) -> str:
    clean_type = (entity_type or "").strip().lower()
    if clean_type == "commerce_quote":
        clean_type = "deal"
    if clean_type not in SUPPORTED_QUEUE_ENTITY_TYPES:
        raise DailyQueueValidationError(
            f"Unsupported entity_type '{entity_type}'. Allowed: {', '.join(SUPPORTED_QUEUE_ENTITY_TYPES)}."
        )
    enabled_modules = get_enabled_module_codes(db, tenant_id, is_superadmin=False)
    if clean_type == "loan" and LENDING_MODULE_CODE not in enabled_modules:
        raise DailyQueueModuleForbiddenError(LENDING_MODULE_CODE)
    if clean_type == "broker_case" and BROKER_MODULE_CODE not in enabled_modules:
        raise DailyQueueModuleForbiddenError(BROKER_MODULE_CODE)
    if clean_type == "deal" and COMMERCE_MODULE_CODE not in enabled_modules:
        raise DailyQueueModuleForbiddenError(COMMERCE_MODULE_CODE)
    return clean_type


def record_whatsapp_event(
    db: Session,
    *,
    tenant_id: int,
    user: UserModel,
    entity_type: str,
    entity_id: int,
    event_type: str,
    message_text: Optional[str] = None,
    ip_address: Optional[str] = None,
) -> dict:
    """Strict 3-event WhatsApp lifecycle across Tu Dia en NURA entities.

    - `whatsapp_prepared`: builds/returns editable message and logs preparation; NO cadence or schedule advance.
    - `whatsapp_open_requested`: builds wa.me link and logs open intent; NO cadence, last_contact_at, or schedule advance.
    - `whatsapp_send_confirmed`: explicit manual declaration by the rep; advances lead cadence_step
      and logs effective commercial follow-up while preserving any agreed `next_action_at`.
    """
    clean_type = _validate_entity_type_and_module(db, tenant_id, entity_type)
    clean_event = (event_type or "").strip().lower()
    if clean_event not in VALID_WHATSAPP_EVENTS:
        raise DailyQueueValidationError(
            f"Invalid WhatsApp event '{event_type}'. Allowed: {', '.join(VALID_WHATSAPP_EVENTS)}."
        )

    if clean_type == "deal":
        try:
            return mark_quote_whatsapp_event(
                db,
                tenant_id,
                user,
                entity_id,
                event_type=clean_event,
                message_text=message_text,
                template_mode="followup",
                ip_address=ip_address,
                commit=False,
            )
        except CommerceNotFoundError as exc:
            raise DailyQueueNotFoundError(exc.message) from exc
        except CommerceValidationError as exc:
            raise DailyQueueValidationError(exc.message) from exc

    now_utc = datetime.now(timezone.utc)
    _, _, _, today_local = get_local_day_bounds_utc()

    tenant = db.query(TenantModel).filter(TenantModel.id == tenant_id).first()
    org_name = tenant.name if tenant and tenant.name else "NURA"

    cadence_step = 0
    raw_phone: Optional[str] = None
    default_message: str = ""
    contact_name: Optional[str] = None

    if clean_type == "lead":
        lead = (
            db.query(LeadModel)
            .filter(LeadModel.id == entity_id, LeadModel.tenant_id == tenant_id)
            .with_for_update()
            .first()
        )
        if not lead:
            raise DailyQueueNotFoundError("Lead not found.")

        prev_step = int(lead.cadence_step or 0)
        next_step = min(prev_step + 1, MAX_CADENCE_STEP)
        client_short = _short_client_name(lead.full_name, lead.first_name)
        contact_name = lead.full_name
        default_message = build_lead_nudge_message(
            client_name=client_short,
            concept=lead.product_interest or "tu solicitud",
            amount_cents=int(lead.requested_amount_cents or 0),
            currency=lead.currency or "MXN",
            previous_cadence_step=prev_step,
            next_cadence_step=next_step,
            org_name=org_name,
        )
        raw_phone = lead.phone_primary
        if clean_event == WHATSAPP_EVENT_SEND_CONFIRMED:
            lead.last_contact_at = now_utc
            lead.last_contacted_at = now_utc
            lead.cadence_step = next_step
            lead.updated_at = now_utc
            cadence_step = next_step
        else:
            cadence_step = prev_step

    elif clean_type == "customer":
        customer = (
            db.query(CustomerModel)
            .filter(CustomerModel.id == entity_id, CustomerModel.tenant_id == tenant_id)
            .first()
        )
        if not customer:
            raise DailyQueueNotFoundError("Customer not found.")

        crm_tz = get_crm_timezone()
        pending_inter = (
            db.query(InteractionModel)
            .filter(
                InteractionModel.tenant_id == tenant_id,
                InteractionModel.lead_id.is_(None),
                InteractionModel.customer_id == customer.id,
                InteractionModel.next_follow_up_at.isnot(None),
            )
            .order_by(InteractionModel.next_follow_up_at.asc(), InteractionModel.id.asc())
            .first()
        )
        act_type = "CALL"
        sched_local = None
        if pending_inter is not None:
            raw_ft = (pending_inter.next_follow_up_type or "").upper()
            if raw_ft in ("CALL", "MEETING"):
                act_type = raw_ft
            elif (pending_inter.interaction_type or "").upper() == "MEETING":
                act_type = "MEETING"
            utc_dt = _as_utc(pending_inter.next_follow_up_at)
            if utc_dt is not None:
                sched_local = utc_dt.astimezone(crm_tz)

        client_short = _short_client_name(customer.full_legal_name, customer.first_name)
        contact_name = customer.full_legal_name
        default_message = build_customer_appointment_nudge_message(
            client_name=client_short,
            activity_type=act_type,
            scheduled_local_dt=sched_local,
            org_name=org_name,
        )
        raw_phone = customer.phone_primary
        cadence_step = 0

    elif clean_type == "loan":
        row = (
            db.query(LoanModel, CustomerModel)
            .join(
                CustomerModel,
                (LoanModel.tenant_id == CustomerModel.tenant_id)
                & (LoanModel.customer_id == CustomerModel.id),
            )
            .filter(LoanModel.id == entity_id, LoanModel.tenant_id == tenant_id)
            .first()
        )
        if not row:
            raise DailyQueueNotFoundError("Loan not found.")
        loan, customer = row

        next_inst = (
            db.query(LoanInstallmentModel)
            .filter(
                LoanInstallmentModel.tenant_id == tenant_id,
                LoanInstallmentModel.loan_id == loan.id,
                LoanInstallmentModel.remaining_amount_cents > 0,
            )
            .order_by(LoanInstallmentModel.due_date.asc(), LoanInstallmentModel.installment_number.asc())
            .first()
        )
        due_date_val = next_inst.due_date if next_inst else loan.maturity_date
        due_cents = (
            int(next_inst.remaining_amount_cents)
            if next_inst is not None
            else int(loan.remaining_contract_total_cents or 0)
        )
        client_short = _short_client_name(customer.full_legal_name, customer.first_name)
        contact_name = customer.full_legal_name
        default_message = build_loan_nudge_message(
            client_name=client_short,
            loan_number=loan.loan_number,
            product_name=loan.product_name,
            amount_cents=due_cents,
            currency=loan.currency or "MXN",
            due_date_iso=due_date_val.isoformat(),
            is_overdue=due_date_val < today_local,
        )
        raw_phone = customer.phone_primary
        cadence_step = 0

    elif clean_type == "broker_case":
        row = (
            db.query(BrokerCaseModel, CustomerModel)
            .join(
                CustomerModel,
                (BrokerCaseModel.tenant_id == CustomerModel.tenant_id)
                & (BrokerCaseModel.customer_id == CustomerModel.id),
            )
            .filter(BrokerCaseModel.id == entity_id, BrokerCaseModel.tenant_id == tenant_id)
            .first()
        )
        if not row:
            raise DailyQueueNotFoundError("Broker case not found.")
        case, customer = row
        client_short = _short_client_name(customer.full_legal_name, customer.first_name)
        contact_name = customer.full_legal_name
        default_message = build_broker_case_nudge_message(
            client_name=client_short,
            case_number=case.case_number,
            product_type=case.product_type,
            amount_cents=int(case.funded_amount_cents or case.requested_amount_cents or 0),
            currency=case.currency or "MXN",
            status=case.status,
        )
        raw_phone = customer.phone_primary
        cadence_step = 0

    custom_msg = (message_text or "").strip()
    message = custom_msg if custom_msg else default_message
    whatsapp_url = build_whatsapp_url(raw_phone, message)

    log_id: Optional[int] = None
    if clean_type == "customer":
        inter_entry = InteractionModel(
            tenant_id=tenant_id,
            lead_id=None,
            customer_id=entity_id,
            interaction_type="WHATSAPP",
            direction="OUTBOUND",
            visibility="INTERNAL",
            outcome=clean_event.upper(),
            content=message,
            next_follow_up_at=None,
            next_follow_up_type=None,
            created_by_user_id=user.id,
            created_at=now_utc,
        )
        db.add(inter_entry)
        db.flush()
        log_id = inter_entry.id
    else:
        log_entry = FollowUpLogModel(
            tenant_id=tenant_id,
            entity_type=clean_type,
            entity_id=entity_id,
            user_id=user.id,
            channel=clean_event,
            message_summary=message,
            created_at=now_utc,
        )
        db.add(log_entry)
        db.flush()
        log_id = log_entry.id

    return {
        "event": clean_event,
        "entity_type": clean_type,
        "entity_id": entity_id,
        "contact_name": contact_name,
        "phone": raw_phone,
        "cadence_step": cadence_step,
        "message": message,
        "whatsapp_url": whatsapp_url,
        "log_id": log_id,
        "logged_at": now_utc.isoformat(),
    }


def execute_nudge(
    db: Session,
    *,
    tenant_id: int,
    user: UserModel,
    entity_type: str,
    entity_id: int,
    ip_address: Optional[str] = None,
) -> dict:
    """Opens a wa.me nudge link by recording `whatsapp_open_requested`.

    Does NOT advance `cadence_step`, mark a follow-up completed, or alter `next_action_at`
    until an explicit `whatsapp_send_confirmed` event is recorded.
    """
    return record_whatsapp_event(
        db,
        tenant_id=tenant_id,
        user=user,
        entity_type=entity_type,
        entity_id=entity_id,
        event_type=WHATSAPP_EVENT_OPEN_REQUESTED,
        ip_address=ip_address,
    )


def record_follow_up_result(
    db: Session,
    *,
    tenant_id: int,
    user: UserModel,
    entity_type: str,
    entity_id: int,
    note: str,
    channel: str = "note",
    next_action_at: Optional[str] = None,
    next_action_note: Optional[str] = None,
    stage: Optional[str] = None,
    lost_reason: Optional[str] = None,
    interaction_id: Optional[int] = None,
    ip_address: Optional[str] = None,
) -> dict:
    clean_type = _validate_entity_type_and_module(db, tenant_id, entity_type)
    note_clean = (note or "").strip()
    if not note_clean:
        raise DailyQueueValidationError("Follow-up note cannot be empty.")

    channel_clean = (channel or "note").strip().lower()
    if channel_clean not in VALID_FOLLOW_UP_CHANNELS:
        raise DailyQueueValidationError(
            f"Invalid channel '{channel}'. Allowed: {', '.join(sorted(VALID_FOLLOW_UP_CHANNELS))}."
        )

    now_utc = datetime.now(timezone.utc)
    resulting_stage: Optional[str] = None
    final_next_action_utc: Optional[datetime] = None
    final_next_action_note: Optional[str] = None

    if clean_type == "lead":
        lead = (
            db.query(LeadModel)
            .filter(LeadModel.id == entity_id, LeadModel.tenant_id == tenant_id)
            .with_for_update()
            .first()
        )
        if not lead:
            raise DailyQueueNotFoundError("Lead not found.")

        old_stage = lead.stage
        target_stage = old_stage
        if stage is not None and stage.strip():
            candidate_stage = stage.strip().upper()
            if candidate_stage not in VALID_LEAD_STAGES:
                raise DailyQueueValidationError("Invalid lead stage.")
            if candidate_stage == "CONVERTED":
                raise DailyQueueValidationError(
                    "Use POST /api/leads/{id}/convert to convert a lead into a customer."
                )
            if (
                candidate_stage in QUALIFIED_OR_LATER_STAGES
                and int(lead.requested_amount_cents or 0) <= 0
                and is_module_enabled(db, tenant_id, LENDING_MODULE_CODE)
            ):
                raise DailyQueueValidationError(
                    f"Stage {candidate_stage} requires a requested amount greater than $0.00 MXN."
                )
            target_stage = candidate_stage

        parsed_next_action = _parse_iso_datetime_utc(next_action_at)

        # Regla "Cero prospectos huerfanos": todo lead que permanece abierto debe fijar next_action_at.
        if target_stage not in CLOSED_LEAD_STAGES:
            if parsed_next_action is None:
                raise DailyQueueValidationError(
                    "next_action_at is required when a lead remains in an open stage (zero orphan leads rule)."
                )
            lead.next_action_at = parsed_next_action
            lead.next_follow_up_at = parsed_next_action
            if not lead.next_follow_up_type:
                lead.next_follow_up_type = "CALL"
            final_next_action_utc = parsed_next_action
        else:
            lead.next_action_at = None
            lead.next_follow_up_at = None
            if target_stage == "LOST":
                lead.lost_reason = ((lost_reason or "").strip() or note_clean)[:160]

        lead.last_contact_at = now_utc
        lead.last_contacted_at = now_utc
        final_next_action_note = (next_action_note or "").strip() or note_clean
        lead.next_action_note = final_next_action_note
        lead.updated_at = now_utc

        if target_stage != old_stage:
            lead.stage = target_stage
            db.add(
                LeadStageHistoryModel(
                    tenant_id=tenant_id,
                    lead_id=lead.id,
                    from_stage=old_stage,
                    to_stage=target_stage,
                    changed_by_user_id=user.id,
                    reason_or_note=note_clean[:500],
                )
            )
        resulting_stage = lead.stage

    elif clean_type == "customer":
        customer = (
            db.query(CustomerModel)
            .filter(CustomerModel.id == entity_id, CustomerModel.tenant_id == tenant_id)
            .first()
        )
        if not customer:
            raise DailyQueueNotFoundError("Customer not found.")

        _, today_end_utc, _, _ = get_local_day_bounds_utc()
        parsed_next_action = _parse_iso_datetime_utc(next_action_at)

        prev_type = None
        pending_q = db.query(InteractionModel).filter(
            InteractionModel.tenant_id == tenant_id,
            InteractionModel.lead_id.is_(None),
            InteractionModel.customer_id == customer.id,
            InteractionModel.next_follow_up_at.isnot(None),
        )
        if interaction_id is not None:
            pending_rows = pending_q.filter(InteractionModel.id == interaction_id).all()
        else:
            pending_rows = pending_q.filter(InteractionModel.next_follow_up_at <= today_end_utc).all()

        for row in pending_rows:
            if prev_type is None and (row.next_follow_up_type or "").upper() in ("CALL", "MEETING"):
                prev_type = row.next_follow_up_type.upper()
            row.next_follow_up_at = None
            if (row.outcome or "").upper() == "FOLLOW_UP_REQUIRED":
                row.outcome = "ANSWERED"

        mapped_itype = CHANNEL_TO_INTERACTION_TYPE.get(channel_clean, "NOTE")
        next_ft = None
        if parsed_next_action is not None:
            final_next_action_utc = parsed_next_action
            next_ft = "MEETING" if (channel_clean == "meeting" or prev_type == "MEETING") else "CALL"
            final_next_action_note = (next_action_note or "").strip() or note_clean

        result_inter = InteractionModel(
            tenant_id=tenant_id,
            lead_id=None,
            customer_id=customer.id,
            interaction_type=mapped_itype,
            direction="OUTBOUND",
            visibility="INTERNAL",
            outcome="FOLLOW_UP_REQUIRED" if parsed_next_action is not None else "ANSWERED",
            content=final_next_action_note if final_next_action_note else note_clean,
            next_follow_up_at=parsed_next_action,
            next_follow_up_type=next_ft,
            created_by_user_id=user.id,
            created_at=now_utc,
        )
        db.add(result_inter)
        db.flush()
        resulting_stage = customer.status
        return {
            "log_id": result_inter.id,
            "entity_type": clean_type,
            "entity_id": entity_id,
            "channel": channel_clean,
            "stage": resulting_stage,
            "next_action_at": final_next_action_utc.isoformat() if final_next_action_utc else None,
            "next_action_note": final_next_action_note,
            "last_contact_at": now_utc.isoformat(),
            "logged_at": now_utc.isoformat(),
        }

    elif clean_type == "loan":
        loan = (
            db.query(LoanModel)
            .filter(LoanModel.id == entity_id, LoanModel.tenant_id == tenant_id)
            .first()
        )
        if not loan:
            raise DailyQueueNotFoundError("Loan not found.")
        resulting_stage = loan.status

    elif clean_type == "broker_case":
        case = (
            db.query(BrokerCaseModel)
            .filter(BrokerCaseModel.id == entity_id, BrokerCaseModel.tenant_id == tenant_id)
            .first()
        )
        if not case:
            raise DailyQueueNotFoundError("Broker case not found.")
        resulting_stage = case.status

    elif clean_type == "deal":
        try:
            return apply_quote_daily_queue_result(
                db,
                tenant_id,
                user,
                entity_id,
                note=note_clean,
                channel=channel_clean,
                stage=stage,
                next_action_at=next_action_at,
                ip_address=ip_address,
            )
        except CommerceNotFoundError as exc:
            raise DailyQueueNotFoundError(exc.message) from exc
        except CommerceValidationError as exc:
            raise DailyQueueValidationError(exc.message) from exc

    log_entry = FollowUpLogModel(
        tenant_id=tenant_id,
        entity_type=clean_type,
        entity_id=entity_id,
        user_id=user.id,
        channel=channel_clean,
        message_summary=note_clean,
        created_at=now_utc,
    )
    db.add(log_entry)
    db.flush()

    return {
        "log_id": log_entry.id,
        "entity_type": clean_type,
        "entity_id": entity_id,
        "channel": channel_clean,
        "stage": resulting_stage,
        "next_action_at": final_next_action_utc.isoformat() if final_next_action_utc else None,
        "next_action_note": final_next_action_note,
        "last_contact_at": now_utc.isoformat() if clean_type == "lead" else None,
        "logged_at": now_utc.isoformat(),
    }

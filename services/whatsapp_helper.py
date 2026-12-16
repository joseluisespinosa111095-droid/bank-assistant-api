"""Shared internal WhatsApp link & commercial message helper (CORE + COMMERCE).

Pure stdlib helper: zero FastAPI, zero SQLAlchemy, zero cross-vertical imports.
Centralizes phone normalization for wa.me links, URL encoding, and message
templates without introducing a separate commercial module.
"""
from datetime import datetime
from decimal import Decimal
import re
from typing import Iterable, Optional
from urllib.parse import quote

WHATSAPP_EVENT_PREPARED = "whatsapp_prepared"
WHATSAPP_EVENT_OPEN_REQUESTED = "whatsapp_open_requested"
WHATSAPP_EVENT_SEND_CONFIRMED = "whatsapp_send_confirmed"
VALID_WHATSAPP_EVENTS = (
    WHATSAPP_EVENT_PREPARED,
    WHATSAPP_EVENT_OPEN_REQUESTED,
    WHATSAPP_EVENT_SEND_CONFIRMED,
)


def format_mxn_from_cents(cents: Optional[int], currency: str = "MXN") -> str:
    val = int(cents or 0) / 100.0
    return f"${val:,.2f} {currency}"


def format_mxn_from_decimal(amount: Decimal | float | int | str, currency: str = "MXN") -> str:
    try:
        dec = Decimal(str(amount))
    except Exception:
        dec = Decimal("0.00")
    return f"${float(dec):,.2f} {currency}"


def format_qty_compact(qty: Decimal | float | int | str) -> str:
    try:
        val = float(qty)
    except Exception:
        return "1"
    if val.is_integer():
        return str(int(val))
    return f"{val:.2f}".rstrip("0").rstrip(".")


def short_client_name(full_name: Optional[str], first_name: Optional[str] = None) -> str:
    if first_name and first_name.strip():
        return first_name.strip()
    raw = (full_name or "").strip()
    if not raw:
        return "cliente"
    return raw.split()[0]


def normalize_whatsapp_phone(raw_phone: Optional[str]) -> Optional[str]:
    """Normalize a raw phone string into digits suitable for https://wa.me/{digits}.

    Applies default Mexico country code (52) for 10-digit national numbers.
    """
    if not raw_phone or not str(raw_phone).strip():
        return None
    digits = re.sub(r"\D", "", str(raw_phone))
    if len(digits) < 10 or len(digits) > 15:
        return None
    if len(digits) == 10:
        return f"52{digits}"
    return digits


def build_whatsapp_url(raw_phone: Optional[str], message: str) -> Optional[str]:
    wa_digits = normalize_whatsapp_phone(raw_phone)
    if not wa_digits:
        return None
    encoded_text = quote(message, safe="")
    return f"https://wa.me/{wa_digits}?text={encoded_text}"


def build_commerce_quote_share_message(
    *,
    client_name: str,
    quote_number: str,
    items: Iterable[dict],
    total_amount: Decimal | float | int | str,
    currency: str = "MXN",
    customer_terms: Optional[str] = None,
) -> str:
    """Commercial quote breakdown message for sharing via WhatsApp."""
    lines_txt = []
    for ln in items or ():
        desc = str(ln.get("description") or "").strip()
        if not desc:
            continue
        qty_txt = format_qty_compact(ln.get("quantity", 1))
        sub_txt = format_mxn_from_decimal(ln.get("subtotal", 0), currency)
        lines_txt.append(f"• {desc} (x{qty_txt}) — {sub_txt}")

    parts = [
        f"Hola {client_name}, te comparto tu cotización {quote_number}:",
        "",
        "\n".join(lines_txt) if lines_txt else "• Cotización personalizada",
        "",
        f"Total: {format_mxn_from_decimal(total_amount, currency)}",
    ]
    terms = (customer_terms or "").strip()
    if terms:
        parts.extend(["", f"Condiciones: {terms}"])
    parts.extend(["", "Quedo atento a cualquier duda o comentario."])
    return "\n".join(parts)


def build_commerce_quote_followup_message(
    *,
    client_name: str,
    quote_number: str,
    amount_cents: int,
    currency: str = "MXN",
    org_name: str = "",
) -> str:
    sender = f" de {org_name}" if org_name else ""
    amount_txt = format_mxn_from_cents(amount_cents, currency)
    return (
        f"Hola {client_name}, te saludamos{sender}. Damos seguimiento a tu cotización "
        f"{quote_number} por {amount_txt}. ¿Tienes alguna duda o te gustaría que avancemos con el siguiente paso?"
    )


def build_lead_nudge_message(
    *,
    client_name: str,
    concept: str,
    amount_cents: int,
    currency: str,
    previous_cadence_step: int,
    next_cadence_step: int,
    org_name: str,
) -> str:
    clean_concept = (concept or "").strip()
    if not clean_concept or clean_concept.lower() == "general":
        clean_concept = "tu solicitud"
    amount_clause = f" por {format_mxn_from_cents(amount_cents, currency)}" if amount_cents and amount_cents > 0 else ""
    sender = f" de {org_name}" if org_name else ""

    if previous_cadence_step <= 0 and next_cadence_step == 1:
        return (
            f"Hola {client_name}, te saludamos{sender}. Damos seguimiento a tu solicitud de "
            f"{clean_concept}{amount_clause}. ¿Tienes unos minutos hoy para revisarla?"
        )
    if previous_cadence_step == 1 and next_cadence_step == 2:
        return (
            f"Hola {client_name}, ¿cómo vas? Seguimos al pendiente de tu solicitud de "
            f"{clean_concept}{amount_clause}. Avísanos si tienes alguna duda o si prefieres que lo retomemos hoy."
        )
    if previous_cadence_step == 2 and next_cadence_step == 3:
        return (
            f"Hola {client_name}, queremos confirmar si aún te interesa avanzar con "
            f"{clean_concept}{amount_clause} antes de cerrar el seguimiento. Quedamos a tus órdenes."
        )
    return (
        f"Hola {client_name}, te escribimos{sender} para retomar tu seguimiento sobre "
        f"{clean_concept}{amount_clause}. ¿Cuándo te queda mejor que lo revisemos?"
    )


def build_loan_nudge_message(
    *,
    client_name: str,
    loan_number: str,
    product_name: str,
    amount_cents: int,
    currency: str,
    due_date_iso: str,
    is_overdue: bool,
) -> str:
    amount_txt = format_mxn_from_cents(amount_cents, currency)
    if is_overdue:
        return (
            f"Hola {client_name}, te recordamos amablemente que tu pago de {product_name} "
            f"({loan_number}) por {amount_txt} venció el {due_date_iso}. "
            f"Si ya realizaste tu pago, por favor compártenos tu comprobante."
        )
    return (
        f"Hola {client_name}, te recordamos amablemente que tu próximo pago de {product_name} "
        f"({loan_number}) por {amount_txt} vence el {due_date_iso}. "
        f"Quedamos atentos para cualquier duda."
    )


def build_broker_case_nudge_message(
    *,
    client_name: str,
    case_number: str,
    product_type: str,
    amount_cents: int,
    currency: str,
    status: str,
) -> str:
    amount_clause = f" por {format_mxn_from_cents(amount_cents, currency)}" if amount_cents and amount_cents > 0 else ""
    if status == "OFFERS_RECEIVED":
        return (
            f"Hola {client_name}, ya tenemos ofertas listas para tu expediente {case_number} "
            f"de {product_type}{amount_clause}. ¿Tienes un espacio hoy para revisarlas juntos?"
        )
    return (
        f"Hola {client_name}, damos seguimiento a tu expediente {case_number} de "
        f"{product_type}{amount_clause}. Avísanos si necesitas apoyo con algún documento o duda."
    )


def build_customer_appointment_nudge_message(
    *,
    client_name: str,
    activity_type: str,
    scheduled_local_dt: Optional[datetime],
    org_name: str,
) -> str:
    sender = f" de {org_name}" if org_name else ""
    when_clause = ""
    if scheduled_local_dt is not None:
        when_clause = f" para el {scheduled_local_dt.strftime('%Y-%m-%d')} a las {scheduled_local_dt.strftime('%H:%M')}"
    if (activity_type or "").upper() == "MEETING":
        return (
            f"Hola {client_name}, te saludamos{sender}. Te recordamos nuestra cita en persona "
            f"programada{when_clause}. Avísanos si necesitas confirmar o ajustar el horario."
        )
    return (
        f"Hola {client_name}, te saludamos{sender}. Te recordamos nuestra llamada "
        f"programada{when_clause}. ¿Te sigue quedando bien ese horario?"
    )


def build_no_show_whatsapp(
    contact_name: str,
    raw_phone: Optional[str],
    activity_type: str,
) -> tuple[str, Optional[str]]:
    clean_name = (contact_name or "").strip() or "cliente"
    if activity_type == "MEETING":
        msg = (
            f"Hola {clean_name}, vimos que hoy no pudimos coincidir en nuestra cita. "
            "¿Te gustaría que la reagendemos para otro día u horario que te acomode mejor?"
        )
    else:
        msg = (
            f"Hola {clean_name}, vimos que hoy no pudimos coincidir en nuestra llamada. "
            "¿Te gustaría que la reagendemos para otro día u horario que te acomode mejor?"
        )
    return msg, build_whatsapp_url(raw_phone, msg)

"""Provider-agnostic transactional email delivery interface (prod-safe)."""
import os
import re
from html import escape
from urllib.parse import urlencode

import requests
from email_validator import EmailNotValidError, validate_email

from core.config import IS_PRODUCTION, logger
from core.security import mask_email_for_audit

GENERIC_PASSWORD_RESET_MESSAGE = (
    "If an active account is associated with that email address, "
    "password reset instructions have been sent."
)


def _resend_config():
    """Only explicit settings. Never construct a production action URL from request headers."""
    if os.getenv("EMAIL_PROVIDER", "").strip().upper() != "RESEND":
        return None
    key = os.getenv("RESEND_API_KEY", "").strip()
    origin = os.getenv("PASSWORD_RESET_BASE_URL", "").strip().rstrip("/")
    sender = os.getenv("RESEND_FROM_EMAIL", "").strip()
    if not re.fullmatch(r"re_[a-zA-Z0-9_-]+", key):
        return None
    if not re.fullmatch(r"https://(?:[a-zA-Z0-9][a-zA-Z0-9-]*\.)+[A-Za-z]{2,63}", origin):
        return None
    try:
        address = validate_email(sender, check_deliverability=False, allow_smtputf8=False)
    except EmailNotValidError:
        return None
    if address.domain == "resend.dev" or not address.ascii_email:
        return None
    return key, address.ascii_email, origin


def _send_resend(config, recipient, token):
    key, sender, origin = config
    try:
        recipient = validate_email(recipient, check_deliverability=False).normalized
    except EmailNotValidError:
        return False
    link = origin + "/#" + urlencode({"reset_token": token})
    title = "Restablece tu contraseña de NURA"
    message = "Recibimos una solicitud para cambiar tu contraseña. El enlace es de un solo uso y vence en 30 minutos."
    notice = "Si no lo solicitaste, ignora este correo. Tu contraseña seguirá igual."
    html = (
        '<div lang="es" style="max-width:500px;margin:auto;padding:28px;font:16px/1.6 Arial;color:#132742">'
        '<strong style="color:#065bb6">NURA CRM</strong>'
        f'<h1 style="font-size:23px">{title}</h1><p>{message}</p>'
        f'<p><a href="{escape(link, quote=True)}" style="display:inline-block;padding:12px 20px;'
        'background:#075fb7;color:white;border-radius:9px;text-decoration:none">Cambiar contraseña</a></p>'
        f'<p style="color:#526379">{notice}</p></div>'
    )
    try:
        response = requests.post(
            "https://api.resend.com/emails",
            headers={"Authorization": "Bearer " + key},
            json={"from": f"NURA CRM <{sender}>", "to": [recipient], "subject": title,
                  "text": "\n\n".join((title, message, link, notice)), "html": html},
            allow_redirects=False, timeout=(2, 5),
        )
        if 200 <= response.status_code < 300:
            result = response.json()
            if isinstance(result, dict) and isinstance(result.get("id"), str) and result["id"].strip():
                return True
        logger.warning("Resend did not confirm password reset submission (HTTP %s).", response.status_code)
    except (requests.RequestException, ValueError):
        # Transport errors and response bodies may contain sensitive fields.
        logger.warning("Password reset submission to Resend failed.")
    return False


class EmailDeliveryService:
    """
    Provider-agnostic email delivery interface.
    STRICT SECURITY POLICY:
    - In production (IS_PRODUCTION == True), raw tokens, reset links, or secrets
      are NEVER written to logs under any circumstance.
    - If no real transactional email provider is configured in production,
      delivery fails safely (returns False) without faking success.
    """

    @staticmethod
    def is_email_delivery_configured() -> bool:
        return _resend_config() is not None

    @staticmethod
    def send_password_reset_email(recipient_email: str, raw_token: str, fallback_base_url: str = "") -> bool:
        provider = os.getenv("EMAIL_PROVIDER", "NONE").strip().upper()
        if provider == "RESEND":
            config = _resend_config()
            if not config or not raw_token:
                logger.error("Resend password reset configuration is incomplete.")
                return False
            return _send_resend(config, recipient_email, raw_token)
        if IS_PRODUCTION:
            logger.error("Password reset email delivery aborted: provider unavailable.")
            return False

        base_url = (os.getenv("PASSWORD_RESET_BASE_URL", "").strip() or fallback_base_url or "").rstrip("/")
        reset_link = f"{base_url}/?reset_token={raw_token}"
        # Local / development environment only (IS_PRODUCTION == False)
        if provider in ("", "NONE", "DEV_CONSOLE", "MOCK"):
            logger.info(
                "[DEV ONLY - LOCAL PASSWORD RESET] Account=%s | Reset Link: %s",
                mask_email_for_audit(recipient_email),
                reset_link,
            )
            return True

        return False

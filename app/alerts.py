"""Night emergency alert (Subtask B).

An emergency lead that arrives outside business hours texts the dispatcher
(Rosa) straight away, so she can decide which tech to send. See SPEC.md for
why it goes to Rosa and not directly to a tech.
"""

import logging
import re
import unicodedata
from datetime import datetime
from typing import Optional

from app.config import settings
from app.db import get_conn
from app.hours import from_db_timestamp, local_time
from app.sms import send_sms

logger = logging.getLogger(__name__)

# Two SMS segments. Plain ASCII only: one emoji or a "…" switches the whole
# text to a format that fits just 70 characters per segment.
MAX_ALERT_CHARS = 306

_GAS = re.compile(r"\b(gas|olor a gas)\b", re.IGNORECASE)
_SEWAGE = re.compile(r"\b(sewage|sewer|main line)\b", re.IGNORECASE)


def _clock(local: datetime) -> str:
    # Not strftime("%-I"): that format code doesn't exist on Windows.
    hour = local.hour % 12 or 12
    return f"{local:%a} {hour}:{local:%M} {'AM' if local.hour < 12 else 'PM'}"


def format_alert(lead, local: datetime) -> str:
    where = f", {lead['address']}" if lead["address"] else ""
    head = f"URGENT Brightline lead #{lead['id']} ({_clock(local)}): {lead['name'] or 'Unknown'}{where}. "
    tail = f" Call {lead['phone'] or lead['email'] or '(no contact given)'}"
    text = " ".join((lead["message"] or "").split())
    # Plain SMS text: "reventó" -> "revento", anything else unusual is dropped.
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    room = MAX_ALERT_CHARS - len(head) - len(tail) - 2
    if len(text) > room:
        text = text[: max(room - 3, 0)].rstrip() + "..."
    return f'{head}"{text}"{tail}'


def emergency_customer_reply(name: Optional[str], message: str) -> str:
    first = (name or "").split()[0] if (name or "").split() else "there"
    reply = (
        f"Thanks {first}, Brightline Plumbing here. We got your message and have passed it to "
        "our on-call team. Someone will call you as soon as possible."
    )
    if _GAS.search(message or ""):
        return reply + " If you smell gas, leave the house now and call 911."
    if _SEWAGE.search(message or ""):
        return reply + " Until then, please don't run water or flush toilets."
    return reply + " If you can, turn off your main water valve."


def maybe_alert_on_call(lead_id: int) -> bool:
    """Text the dispatcher if this lead is an after-hours emergency.

    Returns True only if an alert was actually sent, so the customer is told
    "we've passed it to our on-call team" only when that is true.
    """
    with get_conn() as conn:
        lead = conn.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()
    if lead is None or lead["urgency"] != "emergency" or not lead["after_hours"] or lead["duplicate_of"]:
        return False

    phone = settings.alert_phone.strip()
    if not phone:
        logger.error("After-hours emergency lead %s, but ALERT_PHONE is not set", lead_id)
        with get_conn() as conn:
            conn.execute("UPDATE leads SET needs_review = 1 WHERE id = ?", (lead_id,))
        return False

    # Claim the alert in the database first: a second call for the same lead
    # finds alert_status already set and sends nothing.
    with get_conn() as conn:
        claimed = conn.execute(
            "UPDATE leads SET alert_status = 'sending' WHERE id = ? AND alert_status IS NULL", (lead_id,)
        ).rowcount
    if not claimed:
        return False

    body = format_alert(lead, local_time(from_db_timestamp(lead["created_at"])))
    try:
        ok = bool(send_sms(phone, body))
    except Exception:
        logger.exception("Night alert for lead %s failed", lead_id)
        ok = False

    with get_conn() as conn:
        if ok:
            conn.execute(
                "UPDATE leads SET alert_status = 'sent', alert_sent_at = CURRENT_TIMESTAMP WHERE id = ?",
                (lead_id,),
            )
        else:
            conn.execute("UPDATE leads SET alert_status = 'failed', needs_review = 1 WHERE id = ?", (lead_id,))
    logger.info("Night alert for lead %s: %s", lead_id, "sent" if ok else "FAILED")
    return ok
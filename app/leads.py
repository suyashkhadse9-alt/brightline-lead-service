import hashlib
import json
import logging
import re
from datetime import datetime, timezone
from typing import Optional, Tuple

from app.alerts import emergency_customer_reply, maybe_alert_on_call
from app.db import get_conn
from app.hours import from_db_timestamp, is_business_hours, next_opening_phrase
from app.llm import Triage, classify_lead
from app.sms import send_sms

logger = logging.getLogger(__name__)

AFTER_HOURS_REPLY = (
    "Thanks {name}! Brightline Plumbing here. Our office is closed right now, "
    "but we got your message and will call you first thing {when}."
)
DEFAULT_REPLY = "Thanks {name}! Brightline Plumbing here. We got your message and will reach out shortly."


def build_reply(name: str, triage: Triage, after_hours: bool, received_at: Optional[datetime] = None) -> str:
    first_name = (name or "there").split()[0]
    if after_hours:
        return AFTER_HOURS_REPLY.format(name=first_name, when=next_opening_phrase(received_at))
    return triage.reply or DEFAULT_REPLY.format(name=first_name)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def normalize_phone(raw: Optional[str]) -> str:
    """US numbers to +1XXXXXXXXXX, e.g. '(512) 555-0190'. Anything else is kept as typed."""
    raw = (raw or "").strip()
    digits = re.sub(r"\D", "", raw)
    if len(digits) == 10:
        return "+1" + digits
    if len(digits) == 11 and digits.startswith("1"):
        return "+" + digits
    return raw


def dedupe_key(payload: dict) -> str:
    """Same key for every retry of one form submission.

    The old key hashed the raw body, but each retry has a new `delivered_at`,
    so retries never matched and each one texted the customer again.
    """
    if payload.get("submission_id"):
        return "sub:" + payload["submission_id"]
    fields = payload.get("fields") or {}
    return "fields:" + hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()


def receive_submission(payload: dict) -> Tuple[Optional[int], bool]:
    """Save the lead straight away. Returns (lead_id, is_new).

    The dedupe key and the lead are written in one transaction, and the key is
    a primary key, so two retries arriving at once still create one lead.
    """
    fields = payload.get("fields") or {}
    with get_conn() as conn:
        cur = conn.execute(
            "INSERT OR IGNORE INTO processed_events (event_key) VALUES (?)", (dedupe_key(payload),)
        )
        if cur.rowcount == 0:
            return None, False
        cur = conn.execute(
            """
            INSERT INTO leads (submission_id, name, phone, email, address, message, urgency, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)
            """,
            (
                payload.get("submission_id"),
                (fields.get("name") or "").strip(),
                normalize_phone(fields.get("phone")),
                (fields.get("email") or "").strip(),  # email is optional on the form
                (fields.get("address") or "").strip() or None,
                (fields.get("message") or "").strip(),
                utc_now().strftime("%Y-%m-%d %H:%M:%S"),  # UTC, same format as before
            ),
        )
        return cur.lastrowid, True


def process_lead(lead_id: int) -> None:
    """Classify the lead and text the customer, once. Runs after the webhook has answered."""
    with get_conn() as conn:
        lead = conn.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone()
    if lead is None or lead["urgency"] != "pending":
        return
    try:
        # After-hours depends on when the customer wrote, in Austin time.
        received_at = from_db_timestamp(lead["created_at"])
        triage = classify_lead(lead["message"])
        after_hours = not is_business_hours(received_at)
        with get_conn() as conn:
            conn.execute(
                "UPDATE leads SET urgency = ?, summary = ?, after_hours = ? WHERE id = ?",
                (triage.urgency, triage.summary, int(after_hours), lead_id),
            )
        # Night emergency: alert the dispatcher first, then tell the customer
        # someone has their message, but only if the alert really went out.
        if maybe_alert_on_call(lead_id):
            body = emergency_customer_reply(lead["name"], lead["message"])
        else:
            body = build_reply(lead["name"], triage, after_hours, received_at)
        send_sms(lead["phone"], body)
    except Exception:
        # The lead is already saved, so nothing is lost; it stays visible on /leads.
        logger.exception("Processing lead %s failed", lead_id)
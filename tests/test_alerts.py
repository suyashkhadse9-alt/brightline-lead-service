import json
from datetime import datetime, timezone

import pytest

ROSA = "+15125550001"
CUSTOMER = "+15125550100"
BURST = "Pipe burst in the attic and water is coming through the ceiling!"

# Times in UTC, as the server sees them. Austin is UTC-6 in November.
TUESDAY_NIGHT = datetime(2026, 11, 18, 3, 42, tzinfo=timezone.utc)     # Tue 9:42 PM Austin
TUESDAY_MIDDAY = datetime(2026, 11, 17, 18, 0, tzinfo=timezone.utc)    # Tue 12:00 PM Austin
SATURDAY_AFTERNOON = datetime(2026, 11, 21, 20, 0, tzinfo=timezone.utc)  # Sat 2:00 PM Austin


@pytest.fixture()
def rosa(client, monkeypatch):
    """The normal test client, with Rosa's number configured."""
    from dataclasses import replace

    import app.db

    configured = replace(app.db.settings, alert_phone=ROSA)
    for module in ("app.config", "app.db", "app.llm", "app.sms", "app.hours", "app.main", "app.alerts"):
        monkeypatch.setattr(f"{module}.settings", configured, raising=False)
    return client


def submit(client, monkeypatch, message, at, submission_id="sub_1"):
    import app.leads

    monkeypatch.setattr(app.leads, "utc_now", lambda: at)
    payload = {
        "submission_id": submission_id,
        "form_id": "contact-v2",
        "submitted_at": at.isoformat(),
        "delivered_at": at.isoformat(),
        "fields": {"name": "Linda Morales", "phone": CUSTOMER, "email": "l@example.com",
                   "address": "2214 Elm St", "message": message},
    }
    return client.post("/webhooks/form", content=json.dumps(payload)).json()


def texts_to(client, number):
    if not client.outbox.exists():
        return []
    sent = [json.loads(line) for line in client.outbox.read_text().splitlines()]
    return [s["body"] for s in sent if s["to"] == number]


def lead(lead_id):
    from app.db import get_conn

    with get_conn() as conn:
        return dict(conn.execute("SELECT * FROM leads WHERE id = ?", (lead_id,)).fetchone())


def test_night_emergency_texts_rosa_once(rosa, monkeypatch):
    submit(rosa, monkeypatch, BURST, TUESDAY_NIGHT)
    alerts = texts_to(rosa, ROSA)
    assert len(alerts) == 1
    assert "Tue 9:42 PM" in alerts[0] and CUSTOMER in alerts[0] and "2214 Elm St" in alerts[0]
    reply = texts_to(rosa, CUSTOMER)
    assert len(reply) == 1 and "on-call team" in reply[0] and "main water valve" in reply[0]


def test_drippy_faucet_at_night_does_not_alert(rosa, monkeypatch):
    submit(rosa, monkeypatch, "Kitchen faucet is dripping, no rush.", TUESDAY_NIGHT)
    assert texts_to(rosa, ROSA) == []


def test_leaky_hose_bib_does_not_alert(rosa, monkeypatch):
    # The one that woke Danny up.
    submit(rosa, monkeypatch, "Leaky hose bib on the side of the house, it won't stop dripping.", TUESDAY_NIGHT)
    assert texts_to(rosa, ROSA) == []


def test_business_hours_emergency_does_not_alert(rosa, monkeypatch):
    submit(rosa, monkeypatch, BURST, TUESDAY_MIDDAY)
    assert texts_to(rosa, ROSA) == []


def test_weekend_daytime_counts_as_after_hours(rosa, monkeypatch):
    submit(rosa, monkeypatch, BURST, SATURDAY_AFTERNOON)
    assert len(texts_to(rosa, ROSA)) == 1


def test_form_builder_retries_send_one_alert(rosa, monkeypatch):
    for _ in range(3):
        submit(rosa, monkeypatch, BURST, TUESDAY_NIGHT, submission_id="sub_retry")
    assert len(texts_to(rosa, ROSA)) == 1


def test_second_call_sends_no_second_alert(rosa, monkeypatch):
    from app.alerts import maybe_alert_on_call

    lead_id = submit(rosa, monkeypatch, BURST, TUESDAY_NIGHT)["lead_id"]
    assert maybe_alert_on_call(lead_id) is False
    assert len(texts_to(rosa, ROSA)) == 1


def test_failed_alert_means_no_false_promise(rosa, monkeypatch):
    import app.alerts

    def down(to, body):
        raise RuntimeError("SMS provider down")

    monkeypatch.setattr(app.alerts, "send_sms", down)
    lead_id = submit(rosa, monkeypatch, BURST, TUESDAY_NIGHT)["lead_id"]
    reply = texts_to(rosa, CUSTOMER)
    assert len(reply) == 1 and "on-call" not in reply[0]  # normal after-hours text instead
    row = lead(lead_id)
    assert row["alert_status"] == "failed" and row["needs_review"] == 1


def test_no_alert_number_means_no_false_promise(client, monkeypatch):
    lead_id = submit(client, monkeypatch, BURST, TUESDAY_NIGHT)["lead_id"]
    assert "on-call" not in texts_to(client, CUSTOMER)[0]
    assert lead(lead_id)["needs_review"] == 1


def test_gas_smell_gets_safety_line(rosa, monkeypatch):
    submit(rosa, monkeypatch, "Strong gas smell near the water heater.", TUESDAY_NIGHT)
    assert "leave the house now and call 911" in texts_to(rosa, CUSTOMER)[0]


def test_spanish_emergency_alerts(rosa, monkeypatch):
    submit(rosa, monkeypatch, "Se reventó una tubería en el garaje y hay agua por todas partes.", TUESDAY_NIGHT)
    alerts = texts_to(rosa, ROSA)
    assert len(alerts) == 1
    assert "Se revento una tuberia" in alerts[0]  # accents simplified, not turned into "?"


def test_alert_is_short_plain_sms(rosa, monkeypatch):
    submit(rosa, monkeypatch, "Water coming through the ceiling! " + "Please hurry. " * 60, TUESDAY_NIGHT)
    alert = texts_to(rosa, ROSA)[0]
    assert len(alert) <= 306
    assert alert.isascii()  # one non-ASCII character cuts a segment from 160 to 70 characters
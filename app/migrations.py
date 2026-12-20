"""Changes to the live database, kept safe:

- `ensure_schema` only adds columns and tables. It runs at every startup and
  is a no-op once applied.
- `repair_data` fixes bad rows already in production (run it with
  scripts/migrate_db.py). It never deletes a lead or edits a message, and it
  writes every value it changes to `lead_changes`, so any change can be undone.
"""

import sqlite3
from datetime import timedelta
from typing import Dict, List, Tuple

from app.hours import from_db_timestamp, is_business_hours
from app.llm import URGENCY_LEVELS, emergency_signal

# Old rows have no submission_id. Retries of one submission land seconds
# apart with the same phone and message.
LEGACY_RETRY_WINDOW = timedelta(minutes=2)
DATA_VERSION = 1


def _columns(conn: sqlite3.Connection, table: str) -> set:
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def ensure_schema(conn: sqlite3.Connection) -> None:
    columns = _columns(conn, "leads")
    if "duplicate_of" not in columns:
        # Set on extra copies created by form-builder retries. Kept, not deleted.
        conn.execute("ALTER TABLE leads ADD COLUMN duplicate_of INTEGER REFERENCES leads(id)")
    if "needs_review" not in columns:
        # 1 when a person should check this lead, e.g. urgency was raised after the fact.
        conn.execute("ALTER TABLE leads ADD COLUMN needs_review INTEGER NOT NULL DEFAULT 0")
    if "alert_status" not in columns:
        # Night emergency alert: NULL (none), sending, sent or failed. Also stops a second alert.
        conn.execute("ALTER TABLE leads ADD COLUMN alert_status TEXT")
    if "alert_sent_at" not in columns:
        conn.execute("ALTER TABLE leads ADD COLUMN alert_sent_at TEXT")
    conn.execute(
        """CREATE TABLE IF NOT EXISTS lead_changes (
               id         INTEGER PRIMARY KEY AUTOINCREMENT,
               lead_id    INTEGER NOT NULL REFERENCES leads(id),
               field      TEXT NOT NULL,
               old_value  TEXT,
               new_value  TEXT,
               reason     TEXT NOT NULL,
               changed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
           )"""
    )


def _change(conn, lead_id, field, old, new, reason) -> None:
    conn.execute(f"UPDATE leads SET {field} = ? WHERE id = ?", (new, lead_id))
    conn.execute(
        "INSERT INTO lead_changes (lead_id, field, old_value, new_value, reason) VALUES (?, ?, ?, ?, ?)",
        (lead_id, field, None if old is None else str(old), str(new), reason),
    )


def _mark_duplicates(conn) -> List[Tuple[int, int]]:
    first_by_submission: Dict[str, int] = {}
    last_legacy: Dict[tuple, tuple] = {}
    found = []
    rows = conn.execute(
        "SELECT id, submission_id, phone, message, created_at FROM leads WHERE duplicate_of IS NULL ORDER BY id"
    ).fetchall()
    for row in rows:
        if row["submission_id"]:
            original = first_by_submission.setdefault(row["submission_id"], row["id"])
            if original != row["id"]:
                found.append((row["id"], original))
            continue
        created = from_db_timestamp(row["created_at"])
        key = (row["phone"], row["message"])
        previous = last_legacy.get(key)
        if previous and created - previous[1] <= LEGACY_RETRY_WINDOW:
            found.append((row["id"], previous[0]))
        else:
            last_legacy[key] = (row["id"], created)
    for dup_id, original_id in found:
        _change(conn, dup_id, "duplicate_of", None, original_id, "form builder retry of the same submission")
    return found


def _fix_after_hours(conn) -> int:
    fixed = 0
    for row in conn.execute("SELECT id, created_at, after_hours FROM leads").fetchall():
        correct = int(not is_business_hours(from_db_timestamp(row["created_at"])))
        if correct != row["after_hours"]:
            _change(conn, row["id"], "after_hours", row["after_hours"], correct,
                    "recomputed in Austin time (was the server's UTC clock)")
            fixed += 1
    return fixed


def _fix_urgency(conn) -> List[int]:
    raised = []
    for row in conn.execute("SELECT id, message, urgency FROM leads").fetchall():
        old = row["urgency"]
        new = (old or "").strip().lower()
        reason = "normalised case"
        if new not in URGENCY_LEVELS:
            new, reason = "soon", f"unknown urgency {old!r}"
        match = emergency_signal(row["message"])
        if match and new != "emergency":
            new, reason = "emergency", f"missed emergency, safety net matched {match!r}"
        if new != old:
            _change(conn, row["id"], "urgency", old, new, reason)
            if new == "emergency":
                conn.execute("UPDATE leads SET needs_review = 1 WHERE id = ?", (row["id"],))
                raised.append(row["id"])
    return raised


def repair_data(conn: sqlite3.Connection) -> Dict:
    """Fix existing rows. Call inside a transaction. Does nothing on a second run."""
    if conn.execute("PRAGMA user_version").fetchone()[0] >= DATA_VERSION:
        return {"already_applied": True}
    ensure_schema(conn)
    duplicates = _mark_duplicates(conn)
    report = {
        "duplicates": duplicates,
        "after_hours_fixed": _fix_after_hours(conn),
        "raised_to_emergency": _fix_urgency(conn),
    }
    # Old rows used a hash of the request body as the dedupe key. Add the new
    # key format for them too, so a late retry of an old submission is still caught.
    conn.execute(
        "INSERT OR IGNORE INTO processed_events (event_key) "
        "SELECT DISTINCT 'sub:' || submission_id FROM leads WHERE submission_id IS NOT NULL"
    )
    conn.execute(f"PRAGMA user_version = {DATA_VERSION}")
    return report
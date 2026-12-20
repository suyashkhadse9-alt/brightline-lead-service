import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from app.migrations import repair_data

ROOT = Path(__file__).resolve().parent.parent
SNAPSHOT = ROOT / "data" / "prod_snapshot.db"


@pytest.fixture()
def prod_copy(tmp_path):
    path = tmp_path / "working.db"
    shutil.copy(SNAPSHOT, path)
    return path


def run(db, *flags):
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "migrate_db.py"), str(db), *flags],
        capture_output=True, text=True, check=True,
    ).stdout


def rows(db, sql):
    conn = sqlite3.connect(db)
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


def test_no_lead_lost_and_messages_unchanged(prod_copy):
    before = rows(prod_copy, "SELECT id, message FROM leads ORDER BY id")
    run(prod_copy)
    assert rows(prod_copy, "SELECT id, message FROM leads ORDER BY id") == before


def test_backup_is_made_first(prod_copy):
    run(prod_copy)
    backups = list(prod_copy.parent.glob("working.db.backup-*"))
    assert len(backups) == 1
    assert rows(backups[0], "SELECT COUNT(*) FROM leads") == rows(SNAPSHOT, "SELECT COUNT(*) FROM leads")


def test_dry_run_changes_nothing(prod_copy):
    before = prod_copy.read_bytes()
    out = run(prod_copy, "--dry-run")
    assert "DRY RUN" in out
    assert prod_copy.read_bytes() == before


def test_retry_duplicates_marked_not_deleted(prod_copy):
    run(prod_copy)
    # Every submission_id now has exactly one visible lead.
    assert rows(
        prod_copy,
        "SELECT submission_id FROM leads WHERE submission_id IS NOT NULL AND duplicate_of IS NULL "
        "GROUP BY submission_id HAVING COUNT(*) > 1",
    ) == []
    assert rows(prod_copy, "SELECT COUNT(*) FROM leads WHERE duplicate_of IS NOT NULL")[0][0] > 0


def test_missed_emergency_raised_and_flagged(prod_copy):
    # Lead 62: Tue Nov 10, 7:33pm Austin. Pipe burst, water through the light fixture, tagged routine.
    assert rows(prod_copy, "SELECT urgency FROM leads WHERE id = 62") == [("routine",)]
    run(prod_copy)
    assert rows(prod_copy, "SELECT urgency, needs_review FROM leads WHERE id = 62") == [("emergency", 1)]


def test_after_hours_recomputed_in_austin_time(prod_copy):
    # Lead 2 was created 13:32 UTC on a Monday = 7:32am Austin, before opening.
    run(prod_copy)
    assert rows(prod_copy, "SELECT after_hours FROM leads WHERE id = 2") == [(1,)]


def test_every_change_is_logged(prod_copy):
    run(prod_copy)
    assert rows(prod_copy, "SELECT COUNT(*) FROM lead_changes")[0][0] > 0
    assert rows(prod_copy, "SELECT old_value FROM lead_changes WHERE lead_id = 62 AND field = 'urgency'") == [
        ("routine",)
    ]


def test_second_run_changes_nothing(prod_copy):
    run(prod_copy)
    after_first = rows(prod_copy, "SELECT * FROM leads ORDER BY id")
    assert "Already applied" in run(prod_copy)
    assert rows(prod_copy, "SELECT * FROM leads ORDER BY id") == after_first


def test_failure_rolls_back(prod_copy, monkeypatch):
    import app.migrations

    def boom(conn):
        raise RuntimeError("disk full")

    monkeypatch.setattr(app.migrations, "_fix_urgency", boom)
    before = rows(prod_copy, "SELECT * FROM leads ORDER BY id")
    conn = sqlite3.connect(prod_copy, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("BEGIN")
    with pytest.raises(RuntimeError):
        repair_data(conn)
    conn.execute("ROLLBACK")
    conn.close()
    assert rows(prod_copy, "SELECT * FROM leads ORDER BY id") == before
    assert "duplicate_of" not in [c[1] for c in rows(prod_copy, "PRAGMA table_info(leads)")]


def test_service_starts_on_unmigrated_prod_db(prod_copy, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from app import config

    test_settings = config.Settings(
        db_path=str(prod_copy), sms_outbox_path=str(tmp_path / "out.jsonl"), mock_llm_latency=0
    )
    for module in ("app.config", "app.db", "app.llm", "app.sms", "app.hours", "app.main"):
        monkeypatch.setattr(f"{module}.settings", test_settings, raising=False)
    from app.main import app

    with TestClient(app) as client:
        assert len(client.get("/leads?limit=500").json()) == 150
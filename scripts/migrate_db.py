"""Apply the data fixes to a live Brightline database, safely.

    python scripts/migrate_db.py data/working.db --dry-run   # show what would change
    python scripts/migrate_db.py data/working.db             # back up, then apply

1. Makes a full backup next to the database first.
2. Applies every change in one transaction: all or nothing.
3. Checks that no lead was lost and no message changed, or rolls back.
4. Prints the missed emergencies someone should follow up on.
Running it a second time changes nothing.
"""

import argparse
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.hours import from_db_timestamp, local_time  # noqa: E402
from app.migrations import DATA_VERSION, repair_data  # noqa: E402


def backup(conn: sqlite3.Connection, db_path: str) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = f"{db_path}.backup-{stamp}"
    target = sqlite3.connect(dest)
    with target:
        conn.backup(target)  # consistent copy, safe while the service is running
    target.close()
    return dest


def snapshot(conn) -> dict:
    return {row[0]: row[1] for row in conn.execute("SELECT id, message FROM leads")}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("db")
    parser.add_argument("--dry-run", action="store_true", help="show the changes, then roll back")
    args = parser.parse_args()
    if not Path(args.db).exists():
        print(f"No database at {args.db}")
        return 1

    conn = sqlite3.connect(args.db, isolation_level=None)
    conn.row_factory = sqlite3.Row
    if conn.execute("PRAGMA user_version").fetchone()[0] >= DATA_VERSION:
        print("Already applied, nothing to do.")
        return 0
    if not args.dry_run:
        print("Backup:", backup(conn, args.db))

    before = snapshot(conn)
    conn.execute("BEGIN IMMEDIATE")
    try:
        report = repair_data(conn)
        if snapshot(conn) != before:
            raise RuntimeError("a lead or message changed: rolling back")
        # Read the follow-up list inside the transaction, so it works for a dry run too.
        follow_up = conn.execute(
            f"SELECT * FROM leads WHERE id IN ({','.join('?' * len(report['raised_to_emergency']))}) "
            "AND duplicate_of IS NULL ORDER BY id",
            report["raised_to_emergency"],
        ).fetchall()
    except Exception:
        conn.execute("ROLLBACK")
        raise
    conn.execute("ROLLBACK" if args.dry_run else "COMMIT")

    print(f"{'DRY RUN, nothing saved. ' if args.dry_run else ''}Leads before and after: {len(before)}")
    print(f"Duplicate rows marked (kept, hidden from /leads): {len(report['duplicates'])}")
    print(f"after_hours corrected: {report['after_hours_fixed']}")
    print(f"Raised to emergency and flagged needs_review: {len(report['raised_to_emergency'])} rows")
    print(f"Customers to follow up on ({len(follow_up)}, duplicates left out):")
    for lead in follow_up:
        when = local_time(from_db_timestamp(lead["created_at"])).strftime("%a %b %d %I:%M %p")
        print(f"  #{lead['id']:<4} {when}  {lead['name']}  {lead['phone']}  {lead['message']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
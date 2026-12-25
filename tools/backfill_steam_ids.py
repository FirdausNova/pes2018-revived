"""Back up a PES 2018 Revived SQLite DB and backfill unambiguous single-account SteamIDs.

Usage:
  python tools/backfill_steam_ids.py --db pes18_revived.db [--dry-run]
"""

from __future__ import annotations

import argparse
import datetime
import logging
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pes18_server.database import Database


def backup_sqlite_db(db_path: Path) -> Path:
    """Create an atomic SQLite online backup alongside `db_path` (ending in `.db`)."""
    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d_%H%M%S")
    backup_path = db_path.with_name(f"{db_path.stem}.backup_{ts}{db_path.suffix}")
    src = sqlite3.connect(str(db_path))
    dst = sqlite3.connect(str(backup_path))
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return backup_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Back up DB and backfill unambiguous accounts.steam_id values.")
    parser.add_argument("--db", default="pes18_revived.db", help="Path to SQLite database file")
    parser.add_argument("--dry-run", action="store_true", help="Report planned changes without modifying the database")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    db_path = Path(args.db)
    if not db_path.is_file():
        print(f"Database not found: {db_path}", file=sys.stderr)
        return 1

    if not args.dry_run:
        backup_path = backup_sqlite_db(db_path)
        print(f"Backed up {db_path} -> {backup_path}")

    db = Database(db_path)
    try:
        report = db.backfill_unambiguous_steam_ids(dry_run=args.dry_run)
    finally:
        db.close()

    mode = "DRY-RUN" if args.dry_run else "APPLIED"
    print(f"[{mode}] updated={len(report['updated'])} skipped_ambiguous={len(report['skipped_ambiguous'])} skipped_claimed={len(report['skipped_claimed'])}")
    for item in report["updated"]:
        print(f"  CHANGED account_id={item['account_id']} username={item['username']} steam_id={item['steam_id']}")
    for item in report["skipped_ambiguous"]:
        print(f"  SKIPPED_AMBIGUOUS steam_id={item['steam_id']} account_ids={item['account_ids']}")
    for item in report["skipped_claimed"]:
        print(f"  SKIPPED_CLAIMED steam_id={item['steam_id']} claimed_by={item['claimed_by']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

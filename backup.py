#!/usr/bin/env python3
"""
Backup.

Your entire customer list, order history and revenue record is one SQLite
file. If the laptop is stolen, the disk dies, or a power cut corrupts it
mid-write, the business loses every customer number and every figure you
would need to know whether you are actually making money.

This is not a hypothetical for a business run off one machine in Juja.

Run it daily:
    python3 backup.py

Or automatically at 11pm every night:
    crontab -e
    0 23 * * * cd /path/to/jkuat-print && /usr/bin/python3 backup.py

Two things are written:
  1. A timestamped .db copy, made with SQLite's own backup API so it is
     safe even if the bot is writing at that moment.
  2. A CSV of every order, because a CSV opens on any phone, any laptop,
     anywhere, with no Python and no SQLite. If everything else is gone
     you can still see who owes you money.

Copy the backups folder to a flash drive or Google Drive once a week.
A backup that lives on the same disk as the original is not a backup.
"""

from __future__ import annotations

import csv
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DB = ROOT / "data" / "orders.db"
BACKUP_DIR = ROOT / "data" / "backups"
KEEP = 30          # keep 30 days of database copies


def backup_db() -> Path | None:
    """
    Copy the database safely using SQLite's backup API.

    A plain file copy of a database that is being written to can produce a
    corrupt file. The backup API takes a consistent snapshot even under
    concurrent writes, which matters because the bot may be inserting an
    order at the exact moment cron fires.
    """
    if not DB.exists():
        print("No database yet. Nothing to back up.")
        return None

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    dest = BACKUP_DIR / f"orders_{stamp}.db"

    src = sqlite3.connect(DB)
    dst = sqlite3.connect(dest)
    with dst:
        src.backup(dst)
    src.close()
    dst.close()

    print(f"Database backed up: {dest.name} ({dest.stat().st_size / 1024:.0f} KB)")
    return dest


def export_csv() -> Path | None:
    """
    Plain CSV of every order.

    This is the copy that saves you when nothing else works. It opens in
    Excel, Google Sheets, or a phone. No Python required.
    """
    if not DB.exists():
        return None

    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    dest = BACKUP_DIR / "orders_latest.csv"

    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT * FROM orders ORDER BY id").fetchall()

    if not rows:
        conn.close()
        print("No orders yet.")
        return None

    with open(dest, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(list(rows[0].keys()) + ["net"])
        for r in rows:
            w.writerow(list(r) + [round(r["revenue"] - r["cost"], 2)])

    # Customers too. This is your most valuable asset and the hardest
    # thing to rebuild if you lose it.
    cust_dest = BACKUP_DIR / "customers_latest.csv"
    crows = conn.execute(
        "SELECT * FROM customers ORDER BY total_spent DESC"
    ).fetchall()
    if crows:
        with open(cust_dest, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(list(crows[0].keys()))
            w.writerows([list(r) for r in crows])
        print(f"Customers exported: {len(crows)} -> {cust_dest.name}")

    conn.close()
    print(f"Orders exported: {len(rows)} -> {dest.name}")
    return dest


def prune() -> None:
    """Keep the last KEEP database copies, delete older ones."""
    if not BACKUP_DIR.exists():
        return
    backups = sorted(BACKUP_DIR.glob("orders_*.db"))
    for old in backups[:-KEEP]:
        old.unlink()
        print(f"Removed old backup: {old.name}")


def verify(path: Path) -> bool:
    """Open the backup and count the orders. A backup you never tested
    is not a backup, it is a hope."""
    try:
        conn = sqlite3.connect(path)
        n = conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0]
        conn.close()
        print(f"Verified: backup contains {n} orders.")
        return True
    except Exception as e:
        print(f"WARNING: backup failed to verify: {e}")
        return False


def main() -> None:
    print(f"Backup run: {datetime.now():%Y-%m-%d %H:%M}")
    db_copy = backup_db()
    export_csv()
    if db_copy:
        verify(db_copy)
    prune()
    print(f"\nBackups in: {BACKUP_DIR}")
    print("Copy this folder to a flash drive or Google Drive weekly.")
    print("A backup on the same disk as the original is not a backup.")


if __name__ == "__main__":
    main()

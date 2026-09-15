"""
Order storage and business analytics.

SQLite because it is one file, needs no server, survives a power cut, and you
can copy it to a flash drive as a backup. For a shop doing under 500 orders a
day this will never be the bottleneck.

The analytics functions at the bottom are the point. Any shop can print. The
one that knows its margin per service, its repeat rate, and which rep actually
sends business is the one that survives.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterator, Optional
import re

from .models import Order, OrderStatus

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "orders.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    customer_phone  TEXT NOT NULL,
    customer_name   TEXT DEFAULT '',
    course          TEXT DEFAULT '',
    rep_referral    TEXT DEFAULT '',
    filename        TEXT DEFAULT '',
    pages           INTEGER DEFAULT 0,
    description     TEXT DEFAULT '',
    revenue         REAL DEFAULT 0,
    cost            REAL DEFAULT 0,
    status          TEXT DEFAULT 'quoted',
    payment_method  TEXT DEFAULT '',
    created_at      TEXT NOT NULL,
    ready_at        TEXT,
    delivered_at    TEXT,
    lat             REAL,
    lng             REAL
);

CREATE TABLE IF NOT EXISTS customers (
    phone        TEXT PRIMARY KEY,
    name         TEXT DEFAULT '',
    course       TEXT DEFAULT '',
    rep_referral TEXT DEFAULT '',
    first_seen   TEXT NOT NULL,
    last_seen    TEXT NOT NULL,
    order_count  INTEGER DEFAULT 0,
    total_spent  REAL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS reps (
    name         TEXT PRIMARY KEY,
    phone        TEXT DEFAULT '',
    course       TEXT DEFAULT '',
    year         TEXT DEFAULT '',
    joined       TEXT NOT NULL,
    commission_owed REAL DEFAULT 0,
    commission_paid REAL DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_orders_phone   ON orders(customer_phone);
CREATE INDEX IF NOT EXISTS idx_orders_status  ON orders(status);
CREATE INDEX IF NOT EXISTS idx_orders_created ON orders(created_at);
CREATE INDEX IF NOT EXISTS idx_orders_rep     ON orders(rep_referral);
"""


class Database:
    def __init__(self, path: str | Path = DB_PATH):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    @contextmanager
    def conn(self) -> Iterator[sqlite3.Connection]:
        c = sqlite3.connect(self.path)
        c.row_factory = sqlite3.Row
        try:
            yield c
            c.commit()
        finally:
            c.close()

    def _init_schema(self) -> None:
        with self.conn() as c:
            c.executescript(SCHEMA)
            c.execute("PRAGMA journal_mode=WAL")

    # ------------------------------------------------------------------
    # Orders
    # ------------------------------------------------------------------
    def add_order(self, order: Order) -> int:
        # Sanitize the filename to prevent path traversal
        safe_name = re.sub(r'[^\w.\-]', '_', Path(order.filename).name) if order.filename else ''
        with self.conn() as c:
            cur = c.execute(
                """INSERT INTO orders
                   (customer_phone, customer_name, course, rep_referral, filename,
                    pages, description, revenue, cost, status, payment_method, created_at, lat, lng)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (order.customer_phone, order.customer_name, order.course,
                 order.rep_referral, safe_name, order.pages, order.description,
                 order.revenue, order.cost, order.status.value,
                 order.payment_method, order.created_at, order.lat, order.lng),
            )
            oid = cur.lastrowid
            self._touch_customer(c, order)
            return oid

    def update_location(self, order_id: int, lat: float, lng: float) -> None:
        with self.conn() as c:
            c.execute("UPDATE orders SET lat = ?, lng = ? WHERE id = ?", (lat, lng, order_id))

    def _touch_customer(self, c: sqlite3.Connection, order: Order) -> None:
        now = datetime.now().isoformat()
        row = c.execute("SELECT phone FROM customers WHERE phone=?",
                        (order.customer_phone,)).fetchone()
        if row:
            c.execute(
                """UPDATE customers
                   SET last_seen=?, order_count=order_count+1,
                       total_spent=total_spent+?,
                       name=COALESCE(NULLIF(?,''), name),
                       course=COALESCE(NULLIF(?,''), course)
                   WHERE phone=?""",
                (now, order.revenue, order.customer_name, order.course,
                 order.customer_phone),
            )
        else:
            c.execute(
                """INSERT INTO customers
                   (phone, name, course, rep_referral, first_seen, last_seen,
                    order_count, total_spent)
                   VALUES (?,?,?,?,?,?,1,?)""",
                (order.customer_phone, order.customer_name, order.course,
                 order.rep_referral, now, now, order.revenue),
            )

    def set_status(self, order_id: int, status: OrderStatus) -> None:
        now = datetime.now().isoformat()
        field = {OrderStatus.READY: "ready_at",
                 OrderStatus.DELIVERED: "delivered_at"}.get(status)
        with self.conn() as c:
            if field:
                c.execute(f"UPDATE orders SET status=?, {field}=? WHERE id=?",
                          (status.value, now, order_id))
            else:
                c.execute("UPDATE orders SET status=? WHERE id=?",
                          (status.value, order_id))

    def get_order(self, order_id: int) -> Optional[dict]:
        with self.conn() as c:
            row = c.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
            return dict(row) if row else None

    def queue(self) -> list[dict]:
        """Everything not yet delivered. This is your work list."""
        with self.conn() as c:
            rows = c.execute(
                """SELECT * FROM orders
                   WHERE status IN ('confirmed','printing','ready','out_for_delivery')
                   ORDER BY created_at ASC"""
            ).fetchall()
            return [dict(r) for r in rows]

    def customer_orders(self, phone: str, limit: int = 5) -> list[dict]:
        with self.conn() as c:
            rows = c.execute(
                "SELECT * FROM orders WHERE customer_phone=? ORDER BY id DESC LIMIT ?",
                (phone, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def unpaid(self) -> list[dict]:
        with self.conn() as c:
            rows = c.execute(
                """SELECT * FROM orders
                   WHERE status IN ('delivered','ready') AND status != 'paid'
                   ORDER BY created_at ASC"""
            ).fetchall()
            return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Reps
    # ------------------------------------------------------------------
    def add_rep(self, name: str, phone: str = "", course: str = "", year: str = "") -> None:
        with self.conn() as c:
            c.execute(
                """INSERT OR IGNORE INTO reps (name, phone, course, year, joined)
                   VALUES (?,?,?,?,?)""",
                (name, phone, course, year, datetime.now().isoformat()),
            )

    def accrue_commission(self, rep: str, amount: float) -> None:
        with self.conn() as c:
            c.execute("UPDATE reps SET commission_owed=commission_owed+? WHERE name=?",
                      (amount, rep))

    def rep_performance(self) -> list[dict]:
        """Which reps actually send business. Drop the ones who do not."""
        with self.conn() as c:
            rows = c.execute(
                """SELECT r.name, r.course, r.commission_owed, r.commission_paid,
                          COUNT(o.id) AS orders,
                          COALESCE(SUM(o.revenue),0) AS revenue
                   FROM reps r
                   LEFT JOIN orders o ON o.rep_referral = r.name
                   GROUP BY r.name
                   ORDER BY revenue DESC"""
            ).fetchall()
            return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Analytics - the five numbers that matter
    # ------------------------------------------------------------------
    def stats(self, days: int = 7) -> dict:
        since = (datetime.now() - timedelta(days=days)).isoformat()
        with self.conn() as c:
            row = c.execute(
                """SELECT COUNT(*) AS orders,
                          COALESCE(SUM(revenue),0) AS revenue,
                          COALESCE(SUM(cost),0)    AS cost,
                          COALESCE(AVG(revenue),0) AS avg_order,
                          COALESCE(SUM(pages),0)   AS pages
                   FROM orders
                   WHERE created_at >= ? AND status != 'cancelled'""",
                (since,),
            ).fetchone()
            s = dict(row)

            s["net"] = round(s["revenue"] - s["cost"], 2)
            s["margin_pct"] = round(s["net"] / s["revenue"] * 100, 1) if s["revenue"] else 0.0
            s["orders_per_day"] = round(s["orders"] / days, 1)
            s["net_per_day"] = round(s["net"] / days, 2)
            s["days"] = days

            # Repeat rate. Below 40% by week six means quality or speed,
            # not marketing.
            rep = c.execute(
                """SELECT
                     COUNT(*) AS total,
                     SUM(CASE WHEN order_count > 1 THEN 1 ELSE 0 END) AS repeat
                   FROM customers WHERE last_seen >= ?""",
                (since,),
            ).fetchone()
            total = rep["total"] or 0
            s["repeat_pct"] = round((rep["repeat"] or 0) / total * 100, 1) if total else 0.0
            s["customers"] = total

            # Average turnaround actually achieved, not promised
            t = c.execute(
                """SELECT AVG((julianday(ready_at) - julianday(created_at)) * 1440) AS mins
                   FROM orders
                   WHERE ready_at IS NOT NULL AND created_at >= ?""",
                (since,),
            ).fetchone()
            s["avg_turnaround_mins"] = round(t["mins"], 1) if t["mins"] else None

            return s

    def daily_series(self, days: int = 30) -> list[dict]:
        since = (datetime.now() - timedelta(days=days)).isoformat()
        with self.conn() as c:
            rows = c.execute(
                """SELECT DATE(created_at) AS day,
                          COUNT(*) AS orders,
                          COALESCE(SUM(revenue),0) AS revenue,
                          COALESCE(SUM(revenue-cost),0) AS net
                   FROM orders
                   WHERE created_at >= ? AND status != 'cancelled'
                   GROUP BY day ORDER BY day""",
                (since,),
            ).fetchall()
            return [dict(r) for r in rows]

    def top_customers(self, limit: int = 10) -> list[dict]:
        with self.conn() as c:
            rows = c.execute(
                """SELECT phone, name, course, order_count, total_spent
                   FROM customers ORDER BY total_spent DESC LIMIT ?""",
                (limit,),
            ).fetchall()
            return [dict(r) for r in rows]

    def dormant_customers(self, days: int = 21, limit: int = 30) -> list[dict]:
        """
        People who bought before and have gone quiet. One friendly message
        to this list is the cheapest revenue you will ever generate.
        """
        cutoff = (datetime.now() - timedelta(days=days)).isoformat()
        with self.conn() as c:
            rows = c.execute(
                """SELECT phone, name, course, order_count, total_spent, last_seen
                   FROM customers
                   WHERE last_seen < ? AND order_count >= 1
                   ORDER BY total_spent DESC LIMIT ?""",
                (cutoff, limit),
            ).fetchall()
            return [dict(r) for r in rows]

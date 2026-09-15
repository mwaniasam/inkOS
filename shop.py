#!/usr/bin/env python3
"""
Shop operations dashboard.

This is the thing you actually look at while working. Run it in a terminal
next to the printer.

    python3 shop.py today        the five numbers that matter
    python3 shop.py queue        what needs printing right now
    python3 shop.py ready 14     mark order 14 ready
    python3 shop.py paid 14      mark order 14 paid
    python3 shop.py week         weekly review
    python3 shop.py reps         which reps actually send business
    python3 shop.py dormant      customers gone quiet, worth a message
    python3 shop.py quote f.pdf --copies 40 --binding spiral
    python3 shop.py surge on     exam week, stretch turnaround promises
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from core.analyzer import analyse
from core.db import Database
from core.messages import quote_message
from core.models import OrderStatus
from core.pricing import Pricer
from core.notifier import notify_customer

G, Y, R, B, DIM, END = "\033[92m", "\033[93m", "\033[91m", "\033[94m", "\033[2m", "\033[0m"


def rule(title: str = "") -> None:
    if title:
        print(f"\n{B}{title}{END}")
    print(DIM + "-" * 58 + END)


def cmd_today(db: Database) -> None:
    s = db.stats(days=1)
    rule(f"TODAY  {datetime.now():%a %d %b %Y}")
    print(f"  Orders          {s['orders']}")
    print(f"  Revenue         KSh {s['revenue']:,.0f}")
    print(f"  Consumables     KSh {s['cost']:,.0f}")
    net_col = G if s["net"] > 0 else R
    print(f"  {net_col}Net             KSh {s['net']:,.0f}  ({s['margin_pct']}%){END}")
    print(f"  Pages printed   {s['pages']:,}")
    if s["avg_turnaround_mins"]:
        print(f"  Avg turnaround  {s['avg_turnaround_mins']:.0f} min")

    q = db.queue()
    if q:
        print(f"\n  {Y}{len(q)} job(s) in the queue{END}")

    unpaid = db.unpaid()
    if unpaid:
        owed = sum(o["revenue"] for o in unpaid)
        print(f"  {R}KSh {owed:,.0f} unpaid across {len(unpaid)} order(s){END}")


def cmd_week(db: Database) -> None:
    s = db.stats(days=7)
    rule("THIS WEEK")
    print(f"  Orders            {s['orders']}  ({s['orders_per_day']}/day)")
    print(f"  Revenue           KSh {s['revenue']:,.0f}")
    print(f"  Net               KSh {s['net']:,.0f}  ({s['margin_pct']}%)")
    print(f"  Net per day       KSh {s['net_per_day']:,.0f}")
    print(f"  Avg order value   KSh {s['avg_order']:,.0f}")
    print(f"  Customers         {s['customers']}")

    rp = s["repeat_pct"]
    col = G if rp >= 40 else (Y if rp >= 25 else R)
    print(f"  {col}Repeat rate       {rp}%{END}")
    if rp < 40:
        print(f"  {DIM}Below 40% means quality or speed, not marketing.{END}")

    print(f"\n{DIM}  Projected month at this rate: "
          f"KSh {s['net_per_day'] * 30:,.0f}{END}")

    series = db.daily_series(days=7)
    if series:
        peak = max(series, key=lambda d: d["net"])
        print(f"{DIM}  Best day: {peak['day']} (KSh {peak['net']:,.0f} net){END}")


def cmd_queue(db: Database) -> None:
    jobs = db.queue()
    rule(f"QUEUE  ({len(jobs)} job(s))")
    if not jobs:
        print(f"  {G}All clear.{END}")
        return
    for o in jobs:
        created = datetime.fromisoformat(o["created_at"])
        waited = int((datetime.now() - created).total_seconds() / 60)
        col = R if waited > 120 else (Y if waited > 45 else G)
        print(f"  {col}#{o['id']:<4}{END} {o['status']:<10} "
              f"{(o['customer_name'] or o['customer_phone'])[:18]:<18} "
              f"{o['pages']:>4}pp  KSh {o['revenue']:>7,.0f}  {col}{waited}m{END}")


def cmd_reps(db: Database) -> None:
    rows = db.rep_performance()
    rule("COURSE REPS")
    if not rows:
        print(f"  {Y}No reps yet. This is your highest-leverage move.{END}")
        print(f"  {DIM}10 reps = access to ~1,000 students, zero ad spend.{END}")
        return
    for r in rows:
        owed = r["commission_owed"] - r["commission_paid"]
        col = G if r["revenue"] > 5000 else DIM
        print(f"  {col}{r['name'][:22]:<22}{END} {r['course'][:12]:<12} "
              f"{r['orders']:>3} orders  KSh {r['revenue']:>8,.0f}  "
              f"owed KSh {owed:,.0f}")


def cmd_dormant(db: Database) -> None:
    rows = db.dormant_customers(days=21)
    rule(f"GONE QUIET  ({len(rows)} customers, 21+ days)")
    if not rows:
        print(f"  {G}Nobody has drifted off.{END}")
        return
    for r in rows[:15]:
        last = datetime.fromisoformat(r["last_seen"])
        days = (datetime.now() - last).days
        print(f"  {r['phone']:<14} {(r['name'] or '')[:18]:<18} "
              f"{r['order_count']:>2} orders  KSh {r['total_spent']:>7,.0f}  "
              f"{DIM}{days}d ago{END}")
    print(f"\n{DIM}  One friendly message to this list is the cheapest "
          f"revenue you will ever make.{END}")


def cmd_top(db: Database) -> None:
    rule("TOP CUSTOMERS")
    for r in db.top_customers(10):
        print(f"  {(r['name'] or r['phone'])[:22]:<22} {r['course'][:14]:<14} "
              f"{r['order_count']:>3} orders  KSh {r['total_spent']:>8,.0f}")


def cmd_quote(args) -> None:
    pricer = Pricer()
    doc = analyse(args.file)
    if args.copies >= pricer.cfg["class_bundle"]["min_copies"]:
        q = pricer.class_bundle(doc, copies=args.copies,
                                binding=args.binding or "spiral", rep_name=args.rep)
    else:
        q = pricer.quote(doc, copies=args.copies, duplex=args.duplex,
                         binding=args.binding or None, delivery_zone=args.zone,
                         force_mono=args.mono)

    print(quote_message(q, pricer.cfg))
    rule("INTERNAL")
    print(f"  Cost      KSh {q.cost:,.2f}")
    print(f"  Margin    KSh {q.margin:,.2f}  ({q.margin_pct:.1f}%)")
    print(f"  Time      {q.turnaround_minutes} min")
    for n in q.notes:
        if n.startswith("Rep commission"):
            print(f"  {n}")


def cmd_surge(pricer: Pricer, on: bool) -> None:
    """
    Exam week. Turnaround promises stretch so you stop overpromising when
    there are 40 jobs ahead of the next one.
    """
    import yaml
    cfg = pricer.cfg
    cfg["surge"]["active"] = on
    with open(pricer.config_path, "w") as f:
        yaml.safe_dump(cfg, f, sort_keys=False, default_flow_style=False)
    state = f"{R}ON{END}" if on else f"{G}OFF{END}"
    print(f"Surge mode {state}. Turnaround promises "
          f"{'stretched' if on else 'back to normal'}.")

def cmd_print(db: Database, order_id: int) -> None:
    """Send order document to CUPS printer."""
    order = db.get_order(order_id)
    if not order:
        print(f"{R}Order #{order_id} not found.{END}")
        return
    if not order["filename"]:
        print(f"{R}Order #{order_id} has no file.{END}")
        return
        
    try:
        import cups
    except ImportError:
        print(f"{R}pycups not installed.{END}")
        print(f"To fix: sudo apt-get install libcups2-dev && pip install pycups")
        return
        
    conn = cups.Connection()
    printers = conn.getPrinters()
    if not printers:
        print(f"{R}No CUPS printers found on this system.{END}")
        return
        
    printer_name = list(printers.keys())[0] # Default to first printer
    path = Path("data/incoming") / order["filename"]
    if not path.exists():
        print(f"{R}File {path} not found on disk.{END}")
        return
        
    try:
        print(f"Sending {order['filename']} to {printer_name}...")
        job_id = conn.printFile(printer_name, str(path), f"Order {order_id}", {})
        print(f"{G}Sent to printer {printer_name}. Job ID: {job_id}{END}")
        db.set_status(order_id, OrderStatus.PRINTING)
    except Exception as e:
        print(f"{R}Failed to print: {e}{END}")



def main() -> None:
    ap = argparse.ArgumentParser(description="Print shop operations")
    sub = ap.add_subparsers(dest="cmd", required=True)

    for name in ("today", "week", "queue", "reps", "dormant", "top"):
        sub.add_parser(name)

    for name in ("ready", "paid", "printing", "delivered", "cancel"):
        p = sub.add_parser(name)
        p.add_argument("order_id", type=int)

    pq = sub.add_parser("quote")
    pq.add_argument("file")
    pq.add_argument("--copies", type=int, default=1)
    pq.add_argument("--binding", default="")
    pq.add_argument("--zone", default="collect")
    pq.add_argument("--duplex", action="store_true")
    pq.add_argument("--mono", action="store_true",
                    help="print colour pages in black and white")
    pq.add_argument("--rep", default="")

    pr = sub.add_parser("addrep")
    pr.add_argument("name")
    pr.add_argument("--phone", default="")
    pr.add_argument("--course", default="")
    pr.add_argument("--year", default="")

    ps = sub.add_parser("surge")
    ps.add_argument("state", choices=["on", "off"])

    pprint = sub.add_parser("print")
    pprint.add_argument("order_id", type=int)

    a = ap.parse_args()
    db = Database()

    handlers = {
        "today": lambda: cmd_today(db), "week": lambda: cmd_week(db),
        "queue": lambda: cmd_queue(db), "reps": lambda: cmd_reps(db),
        "dormant": lambda: cmd_dormant(db), "top": lambda: cmd_top(db),
    }
    if a.cmd in handlers:
        handlers[a.cmd]()
        return

    status_map = {
        "ready": OrderStatus.READY, "paid": OrderStatus.PAID,
        "printing": OrderStatus.PRINTING, "delivered": OrderStatus.DELIVERED,
        "cancel": OrderStatus.CANCELLED,
    }
    if a.cmd in status_map:
        db.set_status(a.order_id, status_map[a.cmd])
        order = db.get_order(a.order_id)
        phone = order["customer_phone"] if order else None
        
        if phone and a.cmd == "delivered":
            notify_customer(phone, f"Your order #{a.order_id} has been delivered. Thank you for using inklessHQ!")
        elif phone and a.cmd == "ready":
            notify_customer(phone, f"Your order #{a.order_id} is ready for collection.")
        
        print(f"{G}Order #{a.order_id} -> {status_map[a.cmd].value}{END}")
        return

    if a.cmd == "quote":
        cmd_quote(a)
    elif a.cmd == "addrep":
        db.add_rep(a.name, a.phone, a.course, a.year)
        print(f"{G}Rep added: {a.name}{END}")
    elif a.cmd == "surge":
        cmd_surge(Pricer(), a.state == "on")
    elif a.cmd == "print":
        cmd_print(db, a.order_id)


if __name__ == "__main__":
    main()

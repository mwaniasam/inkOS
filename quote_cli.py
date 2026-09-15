#!/usr/bin/env python3
"""
JSON bridge between the WhatsApp bot and the Python core.

The Node bot shells out to this and reads JSON from stdout. Keeping one
pricing engine in Python and calling it from everywhere means you never have
prices drifting between the bot and your own tooling.

Every command prints exactly one JSON object. Errors print JSON too, never a
traceback, so the bot always has something sensible to send the customer.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from core.analyzer import analyse
from core.db import Database
from core.messages import (
    confirmation_message, price_list, quote_message, welcome_message,
)
from core.models import Order, OrderStatus
from core.pricing import Pricer
import re


def _safe(name: str) -> str:
    """Strip path traversal characters from user-supplied names."""
    return re.sub(r'[^\w.\-]', '_', name) if name else 'anonymous'


def out(obj: dict) -> None:
    print(json.dumps(obj, ensure_ascii=False))
    sys.exit(0)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("command")
    ap.add_argument("path", nargs="?", default="")
    ap.add_argument("--copies", type=int, default=1)
    ap.add_argument("--binding", default="")
    ap.add_argument("--zone", default="collect")
    ap.add_argument("--duplex", action="store_true")
    ap.add_argument("--mono", action="store_true")
    ap.add_argument("--name", default="")
    ap.add_argument("--phone", default="")
    ap.add_argument("--filename", default="")
    ap.add_argument("--pages", type=int, default=0)
    ap.add_argument("--revenue", type=float, default=0.0)
    ap.add_argument("--cost", type=float, default=0.0)
    ap.add_argument("--rep", default="")
    ap.add_argument("--lat", type=float, default=None)
    ap.add_argument("--lng", type=float, default=None)
    a = ap.parse_args()

    pricer = Pricer()
    cfg = pricer.cfg

    # ------------------------------------------------------------------
    if a.command == "quote":
        t0 = time.time()
        doc = analyse(a.path)

        if a.copies >= cfg["class_bundle"]["min_copies"]:
            q = pricer.class_bundle(doc, copies=a.copies,
                                    binding=a.binding or "spiral", rep_name=a.rep)
        else:
            q = pricer.quote(doc, copies=a.copies, duplex=a.duplex,
                             binding=a.binding or None, delivery_zone=a.zone,
                             force_mono=a.mono)
                             
        msg = quote_message(q, cfg, a.name)
        if a.zone != "collect":
            msg += "\n\n⚠️ *Delivery Note*: Without a precise WhatsApp location pin, deliveries to this zone may be delayed. Please share your exact location via WhatsApp for faster delivery!"

        out({
            "ok": q.total > 0,
            "message": msg,
            "total": q.total,
            "cost": q.cost,
            "margin": round(q.margin, 2),
            "pages": doc.total_pages,
            "mono": doc.mono_pages,
            "colour": doc.colour_pages,
            "turnaround_minutes": q.turnaround_minutes,
            "elapsed_ms": int((time.time() - t0) * 1000),
        })

    # ------------------------------------------------------------------
    elif a.command == "confirm":
        db = Database()
        order = Order(
            customer_phone=a.phone, customer_name=a.name, filename=a.filename,
            pages=a.pages, revenue=a.revenue, cost=a.cost, rep_referral=a.rep,
            status=OrderStatus.CONFIRMED,
        )
        oid = db.add_order(order)

        if a.rep:
            pct = cfg["class_bundle"]["rep_commission_pct"]
            db.add_rep(a.rep)
            db.accrue_commission(a.rep, a.revenue * pct / 100)

        from core.models import Quote
        q = Quote(doc=None, total=a.revenue,
                  turnaround_minutes=pricer.turnaround(a.pages, 0))
        out({"ok": True, "order_id": oid,
             "message": confirmation_message(oid, q, cfg)})

    # ------------------------------------------------------------------
    elif a.command == "status":
        db = Database()
        orders = db.customer_orders(a.phone, limit=3)
        if not orders:
            out({"ok": True,
                 "message": "You have no orders with me yet. Send a file to get started."})

        lines = ["*Your recent orders*", ""]
        for o in orders:
            lines.append(f"#{o['id']}  {o['filename'] or 'order'}")
            lines.append(f"   {o['status'].upper()}  -  KSh {o['revenue']:,.0f}")
        out({"ok": True, "message": "\n".join(lines)})

    # ------------------------------------------------------------------
    elif a.command == "prices":
        out({"ok": True, "message": price_list(cfg)})

    elif a.command == "welcome":
        out({"ok": True, "message": welcome_message(cfg)})

    elif a.command == "cv_intake":
        from ai.cv_pipeline import Intake
        s = cfg["services"]
        msg = (
            f"*CV and cover letter*\n\n"
            f"CV (1 page)  KSh {s['cv_1page']['price']}\n"
            f"CV (2 pages)  KSh {s['cv_2page']['price']}\n"
            f"CV + cover letter  KSh {s['cv_bundle']['price']}\n"
            f"Attachment pack (CV + 3 letters, printed and bound)  "
            f"KSh {s['attachment_pack']['price']}\n\n"
            + Intake.prompt_text()
        )
        out({"ok": True, "message": msg})

    elif a.command == "passport_help":
        from ai.passport import guidance_message
        out({"ok": True, "message": guidance_message()})

    elif a.command == "passport_process":
        from ai.passport import process
        Path("data/passports").mkdir(parents=True, exist_ok=True)
        safe_name = _safe(a.name or a.phone)
        res = process(a.path, f"data/passports/{safe_name}_{int(time.time())}.jpg", count=6)
        if not res.get("ok"):
            out({"ok": False, "message": res.get("error", "Could not process that photo.")})
        else:
            out({
                "ok": True,
                "message": f"Here is your passport sheet ready for printing. Total cost: KSh {cfg['services']['passport_photos']['price']}",
                "file": res["path"]
            })

    elif a.command == "cv_generate":
        from ai.cv_pipeline import Intake, generate_cv, to_docx
        i = Intake(phone=a.phone, name=a.name)
        lines = [x.strip() for x in a.filename.split('\n')]
        for line in lines:
            if line.startswith("1."): i.name = line[2:].strip()
            elif line.startswith("2."): i.email = line[2:].strip()
            elif line.startswith("3."): i.course = line[2:].strip()
            elif line.startswith("4."): i.target_role = line[2:].strip()
            elif line.startswith("5."): i.skills = [line[2:].strip()]
            elif line.startswith("6."): i.experience = [line[2:].strip()]

        try:
            cv_text = generate_cv(i, pages=1)
            path = f"data/cv/{_safe(a.phone)}_{int(time.time())}.docx"
            Path("data/cv").mkdir(parents=True, exist_ok=True)
            to_docx(cv_text, path, name=i.name)
            out({
                "ok": True,
                "message": f"Your CV is ready! Please review it. Cost: KSh {cfg['services']['cv_1page']['price']}",
                "file": path
            })
        except Exception as e:
            out({"ok": False, "message": "Failed to generate CV. Is Ollama running? Error: " + str(e)})

    elif a.command == "cyber_intake":
        s = cfg["services"]
        cyber_keys = [
            'kra_pin', 'kra_returns', 'ecitizen_passport', 'good_conduct',
            'driving_license', 'helb_application', 'kuccps_revision',
            'typing', 'scanning', 'formatting', 'proofreading',
        ]
        msg = "*Cyber Cafe Services*\n\n"
        for k in cyber_keys:
            if k in s:
                msg += f"\u2022 {s[k]['label']} - KSh {s[k]['price']}\n"
        msg += "\nReply with the service you need and attach any required documents (like ID front and back)."
        out({"ok": True, "message": msg})

    elif a.command == "location":
        db = Database()
        orders = db.customer_orders(a.phone, limit=1)
        if not orders:
            out({"ok": False, "message": "You have no active orders to attach this location to. Send a document to start an order!"})
        
        order = orders[0]
        if order["status"] in ("delivered", "paid", "cancelled"):
            out({"ok": False, "message": "Your last order is already completed. Send a new document to start a fresh order!"})
        
        oid = order["id"]
        db.update_location(oid, a.lat, a.lng)
        out({"ok": True, "message": "Location received. Our rider will use this exact spot for your delivery."})

    else:
        out({"ok": False, "message": f"Unknown command: {a.command}"})


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        # Never leak a traceback to a customer.
        print(json.dumps({
            "ok": False,
            "message": "I could not process that. Send it again or message me directly.",
            "error": str(e),
            "trace": traceback.format_exc()[-500:],
        }))
        sys.exit(0)

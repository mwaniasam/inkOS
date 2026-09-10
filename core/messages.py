"""
Message formatting.

The quote message is your entire first impression. It arrives before any human
has looked at the file. It must be readable on a cracked phone screen in a
lecture hall, and it must answer the three questions a student actually has:

    how much, how long, how do I pay

Everything else is noise. Keep it short. WhatsApp bold is *asterisks*.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from .models import Quote


def _money(x: float, cur: str = "KSh") -> str:
    return f"{cur} {x:,.0f}" if x == int(x) else f"{cur} {x:,.2f}"


def _duration(minutes: int) -> str:
    if minutes < 60:
        return f"{minutes} minutes"
    hours = minutes / 60
    if hours < 2:
        return f"about {int(hours)} hour {int(minutes % 60)} minutes".replace(" 0 minutes", "")
    return f"about {hours:.1f} hours"


def _ready_time(minutes: int) -> str:
    t = datetime.now() + timedelta(minutes=minutes)
    return t.strftime("%-I:%M%p").lower()


def _colour_summary(pages: list[int]) -> str:
    """Turn [3, 4, 5, 12] into '3-5, 12'. Students always ask which pages."""
    if not pages:
        return ""
    runs, start, prev = [], pages[0], pages[0]
    for p in pages[1:]:
        if p == prev + 1:
            prev = p
            continue
        runs.append((start, prev))
        start = prev = p
    runs.append((start, prev))
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in runs)


def quote_message(q: Quote, cfg: dict, customer_name: str = "") -> str:
    """The message the bot sends back within seconds of receiving a file."""
    biz = cfg["business"]
    cur = biz.get("currency", "KSh")

    if not q.items:
        problem = q.notes[0] if q.notes else "I could not read that file."
        return (
            f"{problem}\n\n"
            "Send a PDF, Word document, or a clear photo and I will quote it right away."
        )

    greeting = f"Hi {customer_name.split()[0]}!\n\n" if customer_name else ""
    lines = [greeting.rstrip() + ("\n" if greeting else "")]

    if q.doc:
        lines.append(f"*{q.doc.filename}*")
        detail = f"{q.doc.total_pages} pages"
        if q.doc.colour_pages:
            spread = _colour_summary(q.doc.colour_page_numbers)
            detail += f"  ({q.doc.mono_pages} B&W, {q.doc.colour_pages} colour: pg {spread})"
        lines.append(detail)
        lines.append("")

    for item in q.items:
        if item.subtotal < 0:
            lines.append(f"  {item.label}   -{_money(abs(item.subtotal), cur)}")
        else:
            lines.append(f"  {item.label}")
            lines.append(f"     {item.quantity:g} x {item.unit_price:g} = "
                         f"{_money(item.subtotal, cur)}")

    lines.append("")
    lines.append(f"*TOTAL: {_money(q.total, cur)}*")
    lines.append(f"Ready in {_duration(q.turnaround_minutes)} (about {_ready_time(q.turnaround_minutes)})")

    if q.duplex_saving and q.duplex_saving > 0:
        lines.append("")
        lines.append(
            f"Print double-sided and save {_money(q.duplex_saving, cur)}. "
            "Reply *DUPLEX* if you want that."
        )

    if q.mono_saving and q.mono_saving > 0:
        lines.append("")
        lines.append(
            f"Print the colour pages in black instead and save "
            f"{_money(q.mono_saving, cur)}. Reply *BLACK* for that."
        )

    for note in q.notes:
        if note.startswith("Rep commission") or note.startswith("PRICING ERROR"):
            continue        # internal only, never shown to the customer
        lines.append("")
        lines.append(note)

    lines.append("")
    lines.append("Reply *YES* to confirm and I will start printing.")

    if biz.get("till"):
        lines.append(f"Pay: Buy Goods Till *{biz['till']}* (no charge to you)")
    elif biz.get("pochi"):
        lines.append(f"Pay: Pochi *{biz['pochi']}*")

    return "\n".join(lines).strip()


def confirmation_message(order_id: int, q: Quote, cfg: dict) -> str:
    biz = cfg["business"]
    cur = biz.get("currency", "KSh")
    pay = (f"Buy Goods Till *{biz['till']}*" if biz.get("till")
           else f"Pochi *{biz.get('pochi', '')}*")
    return (
        f"Order *#{order_id}* confirmed.\n\n"
        f"Total: *{_money(q.total, cur)}*\n"
        f"Ready by {_ready_time(q.turnaround_minutes)}\n\n"
        f"Pay: {pay}\n"
        f"I will message you the moment it is done."
    )


def ready_message(order_id: int, total: float, cfg: dict, delivering: bool = False) -> str:
    biz = cfg["business"]
    cur = biz.get("currency", "KSh")
    action = ("On my way to you now." if delivering
              else "Ready for collection whenever you are.")
    return (
        f"Order *#{order_id}* is done.\n"
        f"{action}\n\n"
        f"Balance: *{_money(total, cur)}*"
    )


def price_list(cfg: dict) -> str:
    """Reply to /price. Short enough to actually be read."""
    biz = cfg["business"]
    cur = biz.get("currency", "KSh")
    p = cfg["printing"]
    s = cfg["services"]

    lines = [
        f"*{biz['name']} prices*\n",
        f"B&W  {cur} {p['mono']['tiers'][-1]['price']:g}/page",
        f"  50+ pages  {cur} {p['mono']['tiers'][1]['price']:g}",
        f"  200+ pages {cur} {p['mono']['tiers'][0]['price']:g}",
        f"Double-sided  {p['duplex']['discount_pct']}% off single-sided",
        f"Colour {cur} {p['colour']['tiers'][-1]['price']:g}/page\n",
        f"Spiral binding {cur} 80 - 220",
        f"Lamination A4 {cur} {cfg['lamination']['A4']}\n",
        f"CV {cur} {s['cv_1page']['price']}",
        f"CV + cover letter {cur} {s['cv_bundle']['price']}",
        f"Passport photos {cur} {s['passport_photos']['price']}\n",
    ]

    # Cyber cafe services
    cyber_keys = ['kra_pin', 'kra_returns', 'ecitizen_passport', 'good_conduct',
                  'driving_license', 'helb_application', 'kuccps_revision',
                  'typing', 'scanning', 'formatting', 'proofreading']
    cyber = [s[k] for k in cyber_keys if k in s]
    if cyber:
        lines.append("*Cyber services*")
        for svc in cyber:
            lines.append(f"  {svc['label']}  {cur} {svc['price']}")
        lines.append("")

    lines.append(f"Hostel delivery {cur} 50, free over {cur} {cfg['delivery']['free_above']}")
    lines.append(f"Open {biz['hours']}\n")
    lines.append("*Just send your file and I will price it exactly.*")

    return "\n".join(lines)


def welcome_message(cfg: dict) -> str:
    biz = cfg["business"]
    return (
        f"Welcome to *{biz['name']}*.\n\n"
        "Send me your file (PDF, Word or photo) and you get an exact price "
        "in a few seconds, any time of day.\n\n"
        "*PRICE* for the price list\n"
        "*STATUS* to check your order\n"
        "*CV* for CV and cover letter help\n\n"
        f"Open {biz['hours']}. Delivery to hostels."
    )

"""
Pricing engine.

Turns a DocInfo into a Quote. Every price comes from config.yaml, never from
code, so you change prices by editing one file at 11pm without touching Python.

Two numbers come out of every quote:
  total  - what the customer pays
  cost   - what it actually costs you

You never show cost. But you track it on every single job, because "we were
busy all week and made nothing" is the most common way a print shop dies, and
it only happens to people who do not measure margin per order.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Optional

import yaml

from .models import DocInfo, LineItem, Quote

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.yaml"


class Pricer:
    def __init__(self, config_path: str | Path = CONFIG_PATH):
        self.config_path = Path(config_path)
        self.cfg = self._load()

    def _load(self) -> dict:
        with open(self.config_path) as f:
            return yaml.safe_load(f)

    def reload(self) -> None:
        """Call after editing config.yaml. No restart needed."""
        self.cfg = self._load()

    # ------------------------------------------------------------------
    # Tier lookup
    # ------------------------------------------------------------------
    def _rate(self, kind: str, pages: int) -> tuple[float, str]:
        """
        Find the per-page rate for mono or colour at this volume.
        Tiers are listed high-to-low in config, first match wins.
        """
        tiers = self.cfg["printing"][kind]["tiers"]
        for tier in tiers:
            if pages >= tier["min_pages"]:
                return float(tier["price"]), tier["label"]
        return float(tiers[-1]["price"]), tiers[-1]["label"]

    def _line_price(self, kind: str, pages: int) -> tuple[float, float, str]:
        """
        Total price for `pages` at the best rate available, plus the effective
        per-page rate and the tier label.

        Why this is not just pages * rate:

        Naive tier lookup is NOT monotonic. At KSh 5/page standard and
        KSh 4/page from 50 pages, a 49-page job costs KSh 245 while a 50-page
        job costs KSh 200. The student with less work pays more. They notice,
        they screenshot it, and it circulates.

        The fix is the supermarket rule: you never pay more than the next
        bundle up would cost. We price at every tier the customer could reach
        and charge the lowest. Guarantees the total never decreases as pages
        increase, which is exactly what test_bulk_is_never_more_expensive
        checks.
        """
        if pages <= 0:
            return 0.0, 0.0, ""

        tiers = self.cfg["printing"][kind]["tiers"]
        best_total = None
        best_label = ""

        for tier in tiers:
            price = float(tier["price"])
            threshold = int(tier["min_pages"])
            # Either they already qualify, or they are charged as if they had
            # bought the minimum for this tier. Whichever is cheaper wins.
            billable = pages if pages >= threshold else threshold
            total = billable * price
            if best_total is None or total < best_total:
                best_total = total
                best_label = tier["label"]

        effective = best_total / pages
        return round(best_total, 2), round(effective, 4), best_label

    def _binding_price(self, style: str, pages: int) -> Optional[float]:
        tiers = self.cfg["binding"].get(style)
        if not tiers:
            return None
        for tier in tiers["tiers"]:
            if pages <= tier["max_pages"]:
                return float(tier["price"])
        return None   # too thick to bind, tell the customer to split it

    # ------------------------------------------------------------------
    # Turnaround
    # ------------------------------------------------------------------
    def turnaround(self, mono: int, colour: int, bindings: int = 0) -> int:
        """
        Honest minutes. Promising 30 and delivering in 90 loses a customer
        forever. Promising 90 and delivering in 40 earns a referral.
        """
        cap = self.cfg["capacity"]
        minutes = cap["setup_minutes"]
        minutes += mono / max(cap["laser_ppm"], 1)
        minutes += colour / max(cap["inkjet_colour_ppm"], 1)
        minutes += bindings * cap["binding_minutes_each"]

        surge = self.cfg.get("surge", {})
        if surge.get("active"):
            minutes *= float(surge.get("multiplier", 1.0))

        return max(int(math.ceil(minutes)), cap["min_promise_minutes"])

    # ------------------------------------------------------------------
    # Main quote
    # ------------------------------------------------------------------
    def quote(
        self,
        doc: DocInfo,
        copies: int = 1,
        duplex: bool = False,
        binding: Optional[str] = None,
        laminate_pages: int = 0,
        delivery_zone: str = "collect",
        force_mono: bool = False,
    ) -> Quote:
        q = Quote(doc=doc)

        if not doc.ok:
            q.notes.append(doc.error or "Could not read that file.")
            return q

        costs = self.cfg["costs"]

        # force_mono: the student says "just print it all in black".
        # They say this constantly, because colour is double the price and
        # most of the time the colour is a logo they do not care about.
        #
        # Without this the bot quotes colour rate, the student replies
        # "can you do it all black", and you are back to typing prices by
        # hand. Which is the thing the bot exists to stop.
        if force_mono:
            mono = doc.total_pages * copies
            colour = 0
        else:
            mono = doc.mono_pages * copies
            colour = doc.colour_pages * copies

        # ---------------- printing ----------------
        duplex_cfg = self.cfg["printing"]["duplex"]
        duplex_available = (
            duplex_cfg.get("enabled")
            and doc.total_pages >= duplex_cfg.get("min_pages", 20)
        )

        # Single-sided price is always computed first, because duplex is
        # defined as a discount off it.
        mono_total, mono_rate, mono_label = self._line_price("mono", mono)
        colour_total, colour_rate, colour_label = self._line_price("colour", colour)
        single_total = mono_total + colour_total

        if duplex and duplex_available:
            sheets = math.ceil(doc.total_pages / 2) * copies
            pct = float(duplex_cfg["discount_pct"])
            sub = round(single_total * (1 - pct / 100), 2)
            # Half the paper, same toner. This is why the discount is
            # affordable and why it improves your margin rather than eroding it.
            cost = (sheets * costs["paper_per_sheet"]
                    + mono * costs["toner_per_mono_page"]
                    + colour * costs["ink_per_colour_page"])
            q.items.append(LineItem(
                label=(f"Double-sided printing, {pct:.0f}% off "
                       f"({doc.total_pages} pages on {sheets} sheets)"),
                quantity=sheets, unit_price=round(sub / sheets, 2),
                subtotal=sub, cost=cost,
            ))
        else:
            if mono:
                cost = mono * (costs["paper_per_sheet"] + costs["toner_per_mono_page"])
                q.items.append(LineItem(
                    label=f"B&W printing ({mono_label})",
                    quantity=mono, unit_price=mono_rate,
                    subtotal=mono_total, cost=cost,
                ))
            if colour:
                cost = colour * (costs["paper_per_sheet"] + costs["ink_per_colour_page"])
                q.items.append(LineItem(
                    label=f"Colour printing ({colour_label})",
                    quantity=colour, unit_price=colour_rate,
                    subtotal=colour_total, cost=cost,
                ))

            # Show them what duplex would have saved. This upsells itself.
            if duplex_available and single_total > 0:
                pct = float(duplex_cfg["discount_pct"])
                q.duplex_saving = round(single_total * pct / 100, 2)

            # Show what printing the colour pages in black would save.
            # Most "colour" in a student report is a logo or a header they
            # do not care about, and offering this before they ask makes you
            # look cheaper than the shop that just quotes colour rate.
            if colour and not force_mono:
                all_mono, _, _ = self._line_price("mono", mono + colour)
                saving = single_total - all_mono
                if saving > 0:
                    q.mono_saving = round(saving, 2)

        # ---------------- binding ----------------
        if binding:
            price = self._binding_price(binding, doc.total_pages)
            if price is None:
                q.notes.append(
                    f"{doc.total_pages} pages is too thick for {binding} binding. "
                    "Split it into two volumes."
                )
            else:
                q.items.append(LineItem(
                    label=f"{binding.title()} binding x{copies}",
                    quantity=copies, unit_price=price, subtotal=price * copies,
                    cost=costs["coil_per_binding"] * copies,
                ))

        # ---------------- lamination ----------------
        if laminate_pages:
            price = float(self.cfg["lamination"]["A4"])
            q.items.append(LineItem(
                label="Lamination (A4)", quantity=laminate_pages,
                unit_price=price, subtotal=price * laminate_pages,
                cost=costs["pouch_per_lamination"] * laminate_pages,
            ))

        # ---------------- subtotal before delivery ----------------
        subtotal = sum(i.subtotal for i in q.items)

        # ---------------- delivery ----------------
        zones = self.cfg["delivery"]["zones"]
        zone = zones.get(delivery_zone, zones["collect"])
        fee = float(zone["price"])
        free_above = float(self.cfg["delivery"]["free_above"])

        if fee > 0 and subtotal >= free_above:
            q.notes.append(f"Free delivery to {zone['label']} (order over {free_above:.0f})")
        elif fee > 0:
            q.items.append(LineItem(
                label=f"Delivery - {zone['label']}", quantity=1,
                unit_price=fee, subtotal=fee, cost=0.0,
            ))
            short = free_above - subtotal
            if short > 0:
                q.notes.append(
                    f"Add {short:.0f} more and delivery is free."
                )

        # ---------------- totals ----------------
        q.total = round(sum(i.subtotal for i in q.items), 2)
        q.cost = round(sum(i.cost for i in q.items) + costs["electricity_per_order"], 2)
        q.turnaround_minutes = self.turnaround(mono, colour, copies if binding else 0)

        # Guard rail: never quote below cost. If this fires, your config is wrong.
        if q.total < q.cost:
            q.notes.append("PRICING ERROR: quote is below cost. Check config.yaml.")

        return q

    # ------------------------------------------------------------------
    # Class bundle - the highest-leverage product you sell
    # ------------------------------------------------------------------
    def class_bundle(
        self,
        doc: DocInfo,
        copies: int,
        binding: Optional[str] = "spiral",
        rep_name: str = "",
    ) -> Quote:
        """
        One course rep, one folder, N copies, one delivery, one payment.

        Priced with an extra discount on top of the bulk tier because your
        cost per copy genuinely falls: one setup, one delivery trip, one
        conversation instead of N.
        """
        cfg = self.cfg["class_bundle"]
        if copies < cfg["min_copies"]:
            q = self.quote(doc, copies=copies, binding=binding)
            q.notes.append(
                f"Class bundle rate starts at {cfg['min_copies']} copies. "
                f"This is priced as a normal order."
            )
            return q

        q = self.quote(doc, copies=copies, binding=binding)

        discount_pct = float(cfg["extra_discount_pct"])
        discount = round(q.total * discount_pct / 100, 2)

        q.items.append(LineItem(
            label=f"Class bundle discount ({discount_pct:.0f}% off, {copies} copies)",
            quantity=1, unit_price=-discount, subtotal=-discount, cost=0.0,
        ))
        q.total = round(q.total - discount, 2)

        commission = round(q.total * float(cfg["rep_commission_pct"]) / 100, 2)
        q.notes.append(f"Rep commission payable: {commission:.0f}")
        if rep_name:
            q.notes.append(f"Rep: {rep_name}")

        # One setup and one delivery for the whole batch, so real turnaround
        # is far better than copies x single-job time.
        q.turnaround_minutes = self.turnaround(
            doc.mono_pages * copies, doc.colour_pages * copies, copies
        )
        return q

    # ------------------------------------------------------------------
    # Flat services
    # ------------------------------------------------------------------
    def service_quote(self, keys: list[str], delivery_zone: str = "collect") -> Quote:
        """Price CVs, formatting, passport photos and other flat-rate work."""
        q = Quote(doc=None)
        minutes = 0
        for key in keys:
            svc = self.cfg["services"].get(key)
            if not svc:
                q.notes.append(f"Unknown service: {key}")
                continue
            q.items.append(LineItem(
                label=svc["label"], quantity=1,
                unit_price=float(svc["price"]), subtotal=float(svc["price"]),
                cost=0.0,
            ))
            minutes += int(svc.get("minutes", 20))

        subtotal = sum(i.subtotal for i in q.items)
        zones = self.cfg["delivery"]["zones"]
        zone = zones.get(delivery_zone, zones["collect"])
        if zone["price"] > 0 and subtotal < float(self.cfg["delivery"]["free_above"]):
            q.items.append(LineItem(
                label=f"Delivery - {zone['label']}", quantity=1,
                unit_price=float(zone["price"]), subtotal=float(zone["price"]),
            ))

        q.total = round(sum(i.subtotal for i in q.items), 2)
        q.cost = 0.0
        q.turnaround_minutes = max(minutes, self.cfg["capacity"]["min_promise_minutes"])
        return q

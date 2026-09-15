"""
Tests for the money-critical paths.

Run:  python3 -m pytest tests/ -v

These exist because a pricing bug does not crash. It quietly undercharges
every customer for a month and you only notice when the toner budget will
not close. Every test below encodes a way that can happen.
"""

import sys
from pathlib import Path

import pymupdf
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.analyzer import analyse
from core.messages import _colour_summary, quote_message
from core.models import DocInfo, PageInfo, PageType
from core.pricing import Pricer


@pytest.fixture(scope="module")
def pricer():
    return Pricer()


def make_doc(mono: int, colour: int = 0, name: str = "test.pdf") -> DocInfo:
    """Build a DocInfo without touching disk."""
    pages = [PageInfo(i, PageType.MONO, 0.0) for i in range(1, mono + 1)]
    pages += [PageInfo(mono + i, PageType.COLOUR, 0.5) for i in range(1, colour + 1)]
    return DocInfo(filename=name, total_pages=mono + colour, pages=pages)


@pytest.fixture(scope="module")
def real_pdf(tmp_path_factory):
    """A 60-page PDF with colour on pages 5, 6 and 22."""
    path = tmp_path_factory.mktemp("fx") / "report.pdf"
    doc = pymupdf.open()
    for i in range(1, 61):
        page = doc.new_page()
        page.insert_text((72, 100), f"Page {i}\n" + "Body text. " * 10, fontsize=11)
        if i in (5, 6, 22):
            page.draw_rect(pymupdf.Rect(72, 200, 400, 380),
                           color=(0.9, 0.2, 0.1), fill=(0.2, 0.4, 0.9))
    doc.save(path)
    doc.close()
    return path


# ----------------------------------------------------------------------
# Colour detection
# ----------------------------------------------------------------------
class TestColourDetection:
    def test_finds_exactly_the_colour_pages(self, real_pdf):
        d = analyse(real_pdf)
        assert d.total_pages == 60
        assert d.colour_page_numbers == [5, 6, 22]
        assert d.mono_pages == 57

    def test_text_pages_are_not_flagged_colour(self, real_pdf):
        """Anti-aliased black text must never read as colour. This is the
        bug that silently overcharges every customer."""
        d = analyse(real_pdf)
        for p in d.pages:
            if p.index not in (5, 6, 22):
                assert p.page_type == PageType.MONO, f"page {p.index} misread as colour"

    def test_missing_file(self):
        d = analyse("/nonexistent/file.pdf")
        assert not d.ok and "not found" in d.error.lower()

    def test_unsupported_type(self, tmp_path):
        f = tmp_path / "x.zip"
        f.write_bytes(b"PK\x03\x04nonsense")
        d = analyse(f)
        assert not d.ok and "unsupported" in d.error.lower()

    def test_empty_file(self, tmp_path):
        f = tmp_path / "empty.pdf"
        f.write_bytes(b"")
        d = analyse(f)
        assert not d.ok


# ----------------------------------------------------------------------
# Pricing tiers
# ----------------------------------------------------------------------
class TestTiers:
    def test_standard_rate_under_50(self, pricer):
        q = pricer.quote(make_doc(30))
        assert q.total == 30 * 5.0

    def test_bulk_50_boundary_never_penalises_smaller_job(self, pricer):
        """
        Just under a tier threshold you pay the threshold price, never more.

        Naive tiering charges 49 pages KSh 245 and 50 pages KSh 200. The
        student with less work pays more, notices, and screenshots it.
        Capping at the next bundle up fixes it.
        """
        assert pricer.quote(make_doc(49)).total == 50 * 4.5   # capped, not 245
        assert pricer.quote(make_doc(50)).total == 50 * 4.5
        assert pricer.quote(make_doc(51)).total == 51 * 4.5

    def test_bulk_200_boundary(self, pricer):
        assert pricer.quote(make_doc(199)).total == 200 * 4.0  # capped
        assert pricer.quote(make_doc(200)).total == 200 * 4.0
        assert pricer.quote(make_doc(201)).total == 201 * 4.0

    def test_bulk_is_never_more_expensive(self, pricer):
        """A larger order must never cost more in total than a smaller one.
        Badly ordered tiers in config would break this."""
        totals = [pricer.quote(make_doc(n)).total for n in range(1, 260)]
        assert totals == sorted(totals), "total price decreased as pages increased"

    def test_mixed_document_splits_correctly(self, pricer):
        q = pricer.quote(make_doc(57, 3))
        # 60 total pages, so mono qualifies at 50+ tier, colour at standard
        assert q.total == 57 * 4.5 + 3 * 10.0


# ----------------------------------------------------------------------
# Duplex
# ----------------------------------------------------------------------
class TestDuplex:
    @pytest.mark.parametrize("pages", [20, 60, 100, 250, 500, 1000])
    def test_duplex_always_cheaper_for_customer(self, pricer, pages):
        """
        A flat per-sheet duplex rate breaks at the bulk tiers: at KSh 3.50/page
        a flat KSh 8/sheet is MORE expensive than single-sided. You would be
        advertising a saving that is actually a penalty. A percentage discount
        cannot do that.
        """
        single = pricer.quote(make_doc(pages)).total
        duplex = pricer.quote(make_doc(pages), duplex=True).total
        assert duplex < single, f"{pages}pp: duplex {duplex} not cheaper than {single}"

    @pytest.mark.parametrize("pages", [20, 60, 100, 250, 500, 1000])
    def test_duplex_also_improves_your_margin(self, pricer, pages):
        """
        The discount is affordable because duplex halves your paper use.
        If this ever fails, the discount_pct in config has been raised too
        far and you are paying customers to choose duplex.
        """
        single = pricer.quote(make_doc(pages))
        duplex = pricer.quote(make_doc(pages), duplex=True)
        assert duplex.margin >= single.margin, (
            f"{pages}pp: duplex margin {duplex.margin:.0f} "
            f"below single {single.margin:.0f}"
        )

    def test_odd_pages_round_up_sheets(self, pricer):
        """61 pages needs 31 sheets, not 30.5. Affects your paper cost."""
        q = pricer.quote(make_doc(61), duplex=True)
        assert q.items[0].quantity == 31

    def test_duplex_not_offered_below_threshold(self, pricer):
        q = pricer.quote(make_doc(10), duplex=True)
        assert q.total == 10 * 5.0     # falls back to single-sided

    def test_duplex_saving_is_shown_and_positive(self, pricer):
        q = pricer.quote(make_doc(100))
        assert q.duplex_saving > 0


# ----------------------------------------------------------------------
# Binding, delivery, bundles
# ----------------------------------------------------------------------
class TestExtras:
    def test_binding_tier(self, pricer):
        assert pricer.quote(make_doc(40), binding="spiral").total == 40 * 5 + 80
        assert pricer.quote(make_doc(100), binding="spiral").total == 100 * 4.5 + 120

    def test_too_thick_to_bind_warns(self, pricer):
        q = pricer.quote(make_doc(900), binding="spiral")
        assert any("too thick" in n for n in q.notes)

    def test_delivery_free_above_threshold(self, pricer):
        q = pricer.quote(make_doc(200), delivery_zone="hostels")
        assert not any("Delivery" in i.label for i in q.items)

    def test_delivery_charged_below_threshold(self, pricer):
        q = pricer.quote(make_doc(20), delivery_zone="hostels")
        assert any("Delivery" in i.label for i in q.items)


class TestClassBundle:
    def test_discount_applied(self, pricer):
        doc = make_doc(57, 3)
        plain = pricer.quote(doc, copies=40, binding="spiral")
        bundle = pricer.class_bundle(doc, copies=40, binding="spiral")
        assert bundle.total < plain.total
        assert abs(bundle.total - plain.total * 0.9) < 1

    def test_below_minimum_falls_back(self, pricer):
        q = pricer.class_bundle(make_doc(50), copies=5)
        assert any("starts at" in n for n in q.notes)

    def test_commission_is_internal_only(self, pricer):
        q = pricer.class_bundle(make_doc(50), copies=40, rep_name="Wanjiru")
        msg = quote_message(q, pricer.cfg)
        assert "commission" not in msg.lower(), "commission leaked to customer"


# ----------------------------------------------------------------------
# The invariant that matters most
# ----------------------------------------------------------------------
class TestMargin:
    @pytest.mark.parametrize("pages", [1, 10, 49, 50, 100, 199, 200, 500, 1000])
    def test_never_quote_below_cost(self, pricer, pages):
        """If this ever fails, config.yaml has a tier priced under cost and
        you are paying customers to print."""
        for duplex in (False, True):
            q = pricer.quote(make_doc(pages), duplex=duplex)
            assert q.total >= q.cost, f"{pages}pp duplex={duplex}: {q.total} < {q.cost}"

    def test_bulk_tier_still_profitable(self, pricer):
        q = pricer.quote(make_doc(500))
        assert q.margin_pct > 25, f"bulk margin only {q.margin_pct:.1f}%"

    def test_class_bundle_still_profitable_after_commission(self, pricer):
        q = pricer.class_bundle(make_doc(57, 3), copies=40, binding="spiral")
        commission = q.total * 0.15
        assert q.margin - commission > 0


# ----------------------------------------------------------------------
# Turnaround honesty
# ----------------------------------------------------------------------
class TestTurnaround:
    def test_never_below_minimum_promise(self, pricer):
        assert pricer.turnaround(1, 0) >= pricer.cfg["capacity"]["min_promise_minutes"]

    def test_scales_with_volume(self, pricer):
        assert pricer.turnaround(2000, 0) > pricer.turnaround(50, 0)

    def test_colour_is_slower_than_mono(self, pricer):
        assert pricer.turnaround(0, 100) > pricer.turnaround(100, 0)


# ----------------------------------------------------------------------
# Message formatting
# ----------------------------------------------------------------------
class TestMessages:
    def test_colour_ranges_collapse(self):
        assert _colour_summary([3, 4, 5, 12]) == "3-5, 12"
        assert _colour_summary([7]) == "7"
        assert _colour_summary([1, 3, 5]) == "1, 3, 5"

    def test_cost_never_leaks_to_customer(self, pricer):
        q = pricer.quote(make_doc(100), binding="spiral")
        msg = quote_message(q, pricer.cfg, "Brian")
        assert str(int(q.cost)) not in msg.replace(str(int(q.total)), "")

    def test_bad_file_gives_human_message(self, pricer):
        bad = DocInfo(filename="x.zip", total_pages=0, error="Unsupported file type: .zip")
        msg = quote_message(pricer.quote(bad), pricer.cfg)
        assert "Unsupported" in msg or "could not read" in msg.lower()

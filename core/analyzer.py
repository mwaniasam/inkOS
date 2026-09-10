"""
Document analysis.

The commercially important function here is per-page colour detection.

Why it matters: a 60-page project report usually has 3 colour pages (a chart,
a logo, one photo) and 57 pages of black text. Every other shop near campus
either charges colour rate for all 60 (student overpays, they lose the job) or
mono rate for all 60 (shop eats the ink cost). You charge 57 mono + 3 colour.

You are cheaper than the first and you earn more than the second. That is the
whole trick and it only works because a machine counts the pages, not a person.

How detection works:
  1. Render each page to a small RGB bitmap (low DPI is enough, we only need
     to know if colour exists, not read it).
  2. A pixel is "coloured" if its R, G and B channels differ by more than
     CHANNEL_TOLERANCE. Pure black, white and grey all have R == G == B.
  3. If the fraction of coloured pixels exceeds MIN_COLOUR_RATIO, the page
     is billed as colour.

The tolerance exists because anti-aliased text edges and JPEG artifacts produce
pixels that are very slightly off-grey. Without tolerance every page reads as
colour and you overcharge everyone.
"""

from __future__ import annotations

import os
from pathlib import Path

import pymupdf

from .models import DocInfo, PageInfo, PageType

# Render DPI for detection. 50 is plenty. Higher is slower with no benefit
# because we are asking a yes/no question, not reading the page.
DETECT_DPI = 50

# How far R, G, B may drift apart before we call a pixel coloured.
# 0 would flag anti-aliasing. 60 would miss pale highlighter. 25 is the
# sweet spot found by testing against real student documents.
CHANNEL_TOLERANCE = 25

# Fraction of the page that must be coloured before you charge colour rate.
# 0.0015 is roughly a small logo. Below that it is almost certainly a stray
# artifact and charging colour would be unfair.
MIN_COLOUR_RATIO = 0.0015

SUPPORTED = {".pdf", ".png", ".jpg", ".jpeg", ".docx", ".doc", ".pptx", ".txt"}


def _analyse_pixmap(pix: pymupdf.Pixmap) -> tuple[float, bool]:
    """
    Return (colour_ratio, has_images) for one rendered page.

    Walks the raw RGB byte buffer. Uses a stride so very large pages do not
    slow the queue down during exam week. Sampling every 3rd pixel changes
    the ratio by well under the threshold and runs about 3x faster.
    """
    if pix.n < 3:
        # Greyscale colourspace, cannot contain colour by definition
        return 0.0, False

    data = pix.samples
    n = pix.n              # bytes per pixel (3 = RGB, 4 = RGBA)
    total = pix.width * pix.height
    if total == 0:
        return 0.0, False

    stride = 3 * n         # sample every 3rd pixel
    coloured = 0
    sampled = 0

    for i in range(0, len(data) - n + 1, stride):
        r, g, b = data[i], data[i + 1], data[i + 2]
        # max spread between any two channels
        if max(r, g, b) - min(r, g, b) > CHANNEL_TOLERANCE:
            coloured += 1
        sampled += 1

    ratio = coloured / sampled if sampled else 0.0
    return ratio, False


def analyse_pdf(path: str | Path) -> DocInfo:
    """Analyse a PDF, page by page."""
    path = Path(path)
    try:
        doc = pymupdf.open(path)
    except Exception as e:
        return DocInfo(filename=path.name, total_pages=0, error=f"Cannot open file: {e}")

    pages: list[PageInfo] = []
    try:
        for i, page in enumerate(doc, start=1):
            pix = page.get_pixmap(dpi=DETECT_DPI, colorspace=pymupdf.csRGB)
            ratio, _ = _analyse_pixmap(pix)
            has_images = bool(page.get_images(full=False))
            ptype = PageType.COLOUR if ratio >= MIN_COLOUR_RATIO else PageType.MONO
            pages.append(
                PageInfo(index=i, page_type=ptype, colour_ratio=round(ratio, 5),
                         has_images=has_images)
            )
    except Exception as e:
        doc.close()
        return DocInfo(filename=path.name, total_pages=0, error=f"Read error: {e}")

    total = doc.page_count
    doc.close()
    return DocInfo(filename=path.name, total_pages=total, pages=pages)


def analyse_image(path: str | Path) -> DocInfo:
    """A single image counts as one page."""
    path = Path(path)
    try:
        doc = pymupdf.open(path)
        pix = doc[0].get_pixmap(dpi=DETECT_DPI, colorspace=pymupdf.csRGB)
        ratio, _ = _analyse_pixmap(pix)
        doc.close()
    except Exception as e:
        return DocInfo(filename=path.name, total_pages=0, error=f"Cannot read image: {e}")

    ptype = PageType.COLOUR if ratio >= MIN_COLOUR_RATIO else PageType.MONO
    return DocInfo(
        filename=path.name, total_pages=1,
        pages=[PageInfo(index=1, page_type=ptype, colour_ratio=round(ratio, 5),
                        has_images=True)],
    )


def analyse_office(path: str | Path) -> DocInfo:
    """
    DOCX / PPTX. Converted to PDF first via LibreOffice, then analysed
    normally. Install once with:  sudo apt install libreoffice-writer

    Students send .docx constantly, so this path matters more than it looks.
    """
    import subprocess
    import tempfile

    path = Path(path)
    with tempfile.TemporaryDirectory() as tmp:
        try:
            subprocess.run(
                ["libreoffice", "--headless", "--convert-to", "pdf",
                 "--outdir", tmp, str(path)],
                check=True, capture_output=True, timeout=120,
            )
        except FileNotFoundError:
            return DocInfo(filename=path.name, total_pages=0,
                           error="LibreOffice not installed (sudo apt install libreoffice-writer)")
        except subprocess.TimeoutExpired:
            return DocInfo(filename=path.name, total_pages=0, error="Conversion timed out")
        except subprocess.CalledProcessError as e:
            return DocInfo(filename=path.name, total_pages=0,
                           error=f"Conversion failed: {e.stderr.decode()[:120]}")

        pdfs = list(Path(tmp).glob("*.pdf"))
        if not pdfs:
            return DocInfo(filename=path.name, total_pages=0, error="Conversion produced no PDF")

        info = analyse_pdf(pdfs[0])
        info.filename = path.name     # keep the name the student sent
        return info


def analyse(path: str | Path) -> DocInfo:
    """
    Entry point. Routes any supported file to the right analyser.

    This is what the WhatsApp bot calls the moment a file lands.
    """
    path = Path(path)

    if not path.exists():
        return DocInfo(filename=path.name, total_pages=0, error="File not found")

    if path.stat().st_size == 0:
        return DocInfo(filename=path.name, total_pages=0, error="File is empty")

    ext = path.suffix.lower()

    if ext == ".pdf":
        return analyse_pdf(path)
    if ext in {".png", ".jpg", ".jpeg"}:
        return analyse_image(path)
    if ext in {".docx", ".doc", ".pptx", ".ppt", ".odt", ".txt"}:
        return analyse_office(path)

    return DocInfo(filename=path.name, total_pages=0,
                   error=f"Unsupported file type: {ext}. Send PDF, Word, or an image.")


def analyse_many(paths: list[str | Path]) -> list[DocInfo]:
    """Students often send 5 files at once. Handle the batch."""
    return [analyse(p) for p in paths]

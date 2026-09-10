"""
Passport photo pipeline.

Turns a phone snapshot into a print-ready A4 sheet of 6 or 8 passport photos.

Manual, this is 10 minutes in an editor. Automated, it is under 20 seconds.
At KSh 250 per set that is the best margin per minute of anything you sell,
and during ID, HELB and attachment season the queue is constant.

Setup:
    pip install rembg opencv-python pillow onnxruntime-gpu

onnxruntime-gpu uses your CUDA 12.8 install. On CPU rembg takes about 3
seconds per image, on your GPU it is well under one.

Kenyan passport photo standard used here:
    35mm x 45mm, plain white background, head roughly 70-80% of frame height,
    face centred, neutral expression, no shadow behind the subject.
"""

from __future__ import annotations

import io
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

# ----------------------------------------------------------------------
# Geometry
# ----------------------------------------------------------------------
PHOTO_MM = (35, 45)          # Kenyan passport photo
PRINT_DPI = 300
MM_PER_INCH = 25.4

PHOTO_PX = (
    int(PHOTO_MM[0] / MM_PER_INCH * PRINT_DPI),   # 413
    int(PHOTO_MM[1] / MM_PER_INCH * PRINT_DPI),   # 531
)

A4_PX = (int(210 / MM_PER_INCH * PRINT_DPI), int(297 / MM_PER_INCH * PRINT_DPI))

# Fraction of the photo height the head should occupy
HEAD_RATIO = 0.72
# Where the eyes sit vertically in the final crop
EYE_LINE = 0.42


def remove_background(img: np.ndarray) -> np.ndarray:
    """
    Strip the background and composite onto pure white.

    Falls back to returning the original if rembg is not installed, so the
    pipeline still runs (you just crop a photo taken against a white wall).
    """
    try:
        from rembg import remove
    except ImportError:
        print("rembg not installed, skipping background removal. "
              "pip install rembg onnxruntime-gpu")
        return img

    ok, buf = cv2.imencode(".png", img)
    if not ok:
        return img

    out = remove(buf.tobytes())
    fg = Image.open(io.BytesIO(out)).convert("RGBA")

    white = Image.new("RGBA", fg.size, (255, 255, 255, 255))
    white.paste(fg, (0, 0), fg)

    return cv2.cvtColor(np.array(white.convert("RGB")), cv2.COLOR_RGB2BGR)


def detect_face(img: np.ndarray) -> tuple[int, int, int, int] | None:
    """
    Find the largest face. Haar cascade ships with OpenCV so there is nothing
    extra to install and it is fast enough for a queue.
    """
    cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"
    cascade = cv2.CascadeClassifier(cascade_path)
    grey = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    grey = cv2.equalizeHist(grey)

    faces = cascade.detectMultiScale(grey, scaleFactor=1.1, minNeighbors=5,
                                     minSize=(80, 80))
    if len(faces) == 0:
        return None
    # Largest by area
    return max(faces, key=lambda f: f[2] * f[3])


def crop_to_passport(img: np.ndarray) -> np.ndarray | None:
    """
    Crop around the detected face so the head fills the correct proportion
    and the eyes land on the standard line.
    """
    face = detect_face(img)
    if face is None:
        return None

    x, y, w, h = face
    # Haar boxes the face, not the whole head. Scale up for hair and chin.
    head_h = h * 1.5
    target_h = head_h / HEAD_RATIO
    target_w = target_h * (PHOTO_MM[0] / PHOTO_MM[1])

    cx = x + w / 2
    eye_y = y + h * 0.4        # eyes sit around 40% down a Haar face box

    left = int(cx - target_w / 2)
    top = int(eye_y - target_h * EYE_LINE)
    right = int(left + target_w)
    bottom = int(top + target_h)

    # Pad with white if the crop runs off the edge of the photo
    ph, pw = img.shape[:2]
    pad_l, pad_t = max(0, -left), max(0, -top)
    pad_r, pad_b = max(0, right - pw), max(0, bottom - ph)

    if any((pad_l, pad_t, pad_r, pad_b)):
        img = cv2.copyMakeBorder(img, pad_t, pad_b, pad_l, pad_r,
                                 cv2.BORDER_CONSTANT, value=(255, 255, 255))
        left += pad_l; right += pad_l
        top += pad_t;  bottom += pad_t

    crop = img[top:bottom, left:right]
    if crop.size == 0:
        return None

    return cv2.resize(crop, PHOTO_PX, interpolation=cv2.INTER_LANCZOS4)


def build_sheet(photo: np.ndarray, count: int = 6, gap_mm: int = 4,
                cut_marks: bool = True) -> np.ndarray:
    """
    Tile the photo onto an A4 sheet with cutting guides.

    6-up is the standard sell. 8-up fits and gives you an upsell:
    "8 instead of 6 for KSh 300".
    """
    sheet = np.full((A4_PX[1], A4_PX[0], 3), 255, dtype=np.uint8)

    cols, rows = (3, 2) if count <= 6 else (4, 2)
    gap = int(gap_mm / MM_PER_INCH * PRINT_DPI)

    grid_w = cols * PHOTO_PX[0] + (cols - 1) * gap
    grid_h = rows * PHOTO_PX[1] + (rows - 1) * gap
    ox = (A4_PX[0] - grid_w) // 2
    oy = (A4_PX[1] - grid_h) // 2

    placed = 0
    for r in range(rows):
        for c in range(cols):
            if placed >= count:
                break
            x = ox + c * (PHOTO_PX[0] + gap)
            y = oy + r * (PHOTO_PX[1] + gap)
            sheet[y:y + PHOTO_PX[1], x:x + PHOTO_PX[0]] = photo

            if cut_marks:
                cv2.rectangle(sheet, (x - 1, y - 1),
                              (x + PHOTO_PX[0], y + PHOTO_PX[1]),
                              (190, 190, 190), 1)
            placed += 1

    return sheet


def process(input_path: str | Path, output_path: str | Path,
            count: int = 6, strip_bg: bool = True) -> dict:
    """
    Full pipeline. This is what the WhatsApp bot calls.

    Returns a dict so the bot can tell the student what went wrong in plain
    language instead of failing silently.
    """
    img = cv2.imread(str(input_path))
    if img is None:
        return {"ok": False, "error": "Could not read that image. Send a JPG or PNG."}

    # Downscale huge phone photos. 2000px is plenty for a 35mm print.
    h, w = img.shape[:2]
    if max(h, w) > 2000:
        scale = 2000 / max(h, w)
        img = cv2.resize(img, (int(w * scale), int(h * scale)),
                         interpolation=cv2.INTER_AREA)

    if strip_bg:
        img = remove_background(img)

    photo = crop_to_passport(img)
    if photo is None:
        return {
            "ok": False,
            "error": ("I could not find a face in that photo. Take it straight on, "
                      "good light, whole head and shoulders in frame."),
        }

    sheet = build_sheet(photo, count=count)

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    Image.fromarray(cv2.cvtColor(sheet, cv2.COLOR_BGR2RGB)).save(
        out, dpi=(PRINT_DPI, PRINT_DPI), quality=95
    )

    return {"ok": True, "path": str(out), "count": count,
            "size_mm": PHOTO_MM, "dpi": PRINT_DPI}


def guidance_message() -> str:
    """Send this before they take the photo. Halves your reject rate."""
    return (
        "*For passport photos, send me one photo like this:*\n\n"
        "- Face the camera straight on\n"
        "- Plain wall behind you, any colour is fine, I remove it\n"
        "- Good light on your face, not behind you\n"
        "- Head and shoulders in frame\n"
        "- Neutral expression, no hat, no sunglasses\n\n"
        "Set of 6 is KSh 250, set of 8 is KSh 300. Ready in 5 minutes."
    )

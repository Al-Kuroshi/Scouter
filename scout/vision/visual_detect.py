"""Finds form controls from a screenshot: the fallback when the page's code doesn't reveal them.

Shapes come from OpenCV, text from one OCR pass over the whole image (RapidOCR, see ocr.py):

  rectangle, light inside, wide     -> text field    (placeholder text inside it is read by OCR)
  ... with a chevron at its right   -> dropdown      (or OCR placeholder "Select…", "Choose…")
  ... with MM/DD in it              -> date field
  rectangle filled with colour      -> button        (its text is read by OCR)
  outlined rectangle, centred text  -> button
  small circle next to text         -> radio         (filled centre = selected)
  small square next to text         -> checkbox      (marks inside = ticked)

Each candidate also gets its nearby text: the label to its right (radio / checkbox) or the question
above or to the left of it (fields). Letters that look like circles or boxes are rejected because they
sit inside an OCR text line. Candidates that overlap an element DOM discovery already found are dropped
(they're known already), so the result is only what the page's code didn't reveal.

    python -m scout detect screenshot.png          # prints what it finds (no DOM filter)
"""
import re
import sys

import numpy as np
from PIL import Image

from scout.vision import ocr

FILE_WORDS = re.compile(r"^(choose files?|browse|upload file)\b", re.I)   # a file input's own button
NO_FILE = re.compile(r"^no files? (chosen|selected)", re.I)   # the status half of a file input
DROPDOWN_WORDS = re.compile(r"^(select|choose|pick|please select|--)", re.I)
DATE_WORDS = re.compile(r"\b(mm|dd)\s*[/\-.]\s*(dd|mm)\b", re.I)


def _cv():
    import cv2
    return cv2


# ------------------------------------------------------------------ geometry helpers

def _iou(a, b):
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    ix = max(0, min(ax1, bx1) - max(ax0, bx0))
    iy = max(0, min(ay1, by1) - max(ay0, by0))
    inter = ix * iy
    union = (ax1 - ax0) * (ay1 - ay0) + (bx1 - bx0) * (by1 - by0) - inter
    return inter / union if union else 0


def _inside(inner, outer, pad=2):
    return inner[0] >= outer[0] - pad and inner[1] >= outer[1] - pad and inner[2] <= outer[2] + pad and inner[3] <= outer[3] + pad


def _area(b):
    return max(0, b[2] - b[0]) * max(0, b[3] - b[1])


def _covered(box, known):
    """True if DOM discovery already has an element here. A much bigger element that merely contains the
    shape (a whole <canvas>, a clickable container) doesn't count: it doesn't say what the shape is."""
    for k in known:
        if _iou(box, k) > 0.3:
            return True
        if _inside(box, k, 4) and _area(k) <= 4 * _area(box):
            return True
        if _inside(k, box, 4) and _iou(box, k) > 0.15:
            return True
    return False


# ------------------------------------------------------------------ shape finding

def _rectangles(gray):
    cv2 = _cv()
    edges = cv2.Canny(gray, 25, 90)
    edges = cv2.dilate(edges, np.ones((2, 2), np.uint8), iterations=1)
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    rects = []
    H, W = gray.shape
    for c in contours:
        x, y, w, h = cv2.boundingRect(c)
        if w < 10 or h < 10 or h > 400 or w > 0.95 * W:
            continue
        peri = cv2.arcLength(c, True)
        approx = cv2.approxPolyDP(c, 0.02 * peri, True)
        area = cv2.contourArea(c)
        if len(approx) < 4 or area < 0.7 * w * h:
            continue
        if len(approx) > 10 and not (w <= 32 and h <= 32):       # many corners: only small round shapes
            continue
        circ = 4 * np.pi * area / (peri * peri) if peri else 0     # 1.0 for a circle, ~0.78 for a square
        rects.append(((x, y, x + w, y + h), circ))
    rects += [(b, 0.78) for b in _line_boxes(gray)]           # faint borders the edge pass misses
    # keep one box per outline (the stroke gives an inner and an outer contour)
    rects.sort(key=lambda r: -(r[0][2] - r[0][0]) * (r[0][3] - r[0][1]))
    out = []
    for r, ext in rects:
        if not any(_iou(r, o) > 0.7 for o, _ in out):
            out.append((r, ext))
    return out


def _line_boxes(gray):
    """Boxes drawn with thin, possibly faint lines (form fields with light-grey borders): keep only horizontal
    and vertical strokes (morphological opening), then find closed rectangles among them."""
    cv2 = _cv()
    bw = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 15, 6)
    horiz = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (36, 1)))
    vert = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, 12)))
    grid = cv2.dilate(cv2.add(horiz, vert), np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(grid, cv2.RETR_TREE, cv2.CHAIN_APPROX_SIMPLE)
    H, W = gray.shape
    out = []
    for c in contours:
        x, y, w, h = cv2.boundingRect(c)
        if w < 40 or h < 16 or h > 400 or w > 0.95 * W:
            continue
        # a real box has strokes along most of all four sides
        top = horiz[max(0, y - 1):y + 3, x:x + w].any(axis=0).mean()
        bot = horiz[max(0, y + h - 4):y + h + 1, x:x + w].any(axis=0).mean()
        lef = vert[y:y + h, max(0, x - 1):x + 3].any(axis=1).mean()
        rig = vert[y:y + h, max(0, x + w - 4):x + w + 1].any(axis=1).mean()
        if min(top, bot) >= 0.6 and min(lef, rig) >= 0.45:
            out.append((x, y, x + w, y + h))
    return out


def _is_round(gray, box):
    """Circle or square? Sample the shape's outline just inside each corner: a square's border runs there, a
    circle's has curved away (at 12% in from a corner a circle's ring is well below the box's top edge). Works
    for hollow shapes, where corner fill can't tell them apart."""
    x0, y0, x1, y1 = box
    ring = np.concatenate([gray[max(0, y0 - 3):y0, x0:x1].ravel(), gray[y1:y1 + 3, x0:x1].ravel()])
    bg = float(np.median(ring)) if ring.size else 255.0
    patch = gray[y0:y1, x0:x1]
    thr = min(35.0, 0.5 * (bg - float(patch.min()))) if patch.size else 35.0   # faint outlines (#dee2e6) count too
    if thr < 8:
        return False
    dark_px = patch < bg - thr                               # shrink to the drawn outline (edge boxes run 1-2 px wide)
    rs, cs = np.where(dark_px.any(axis=1))[0], np.where(dark_px.any(axis=0))[0]
    if len(rs) >= 6 and len(cs) >= 6:
        y0, y1, x0, x1 = y0 + rs[0], y0 + rs[-1] + 1, x0 + cs[0], x0 + cs[-1] + 1
    w, h = x1 - x0, y1 - y0
    rows = (0,) if h < 18 else (0, 1)
    dx, dy = max(1, int(round(0.12 * w))), max(1, int(round(0.12 * h)))
    dark = 0
    for yy in [y0 + r for r in rows] + [y1 - 1 - r for r in rows]:
        for xx in (x0 + dx, x1 - 1 - dx):
            dark += gray[yy, max(0, xx - 1):xx + 2].min() < bg - thr
    for xx in [x0 + r for r in rows] + [x1 - 1 - r for r in rows]:
        for yy in (y0 + dy, y1 - 1 - dy):
            dark += gray[max(0, yy - 1):yy + 2, xx].min() < bg - thr
    total = 8 * len(rows)
    return dark <= 0.35 * total


def _circles(gray):
    cv2 = _cv()
    blur = cv2.medianBlur(gray, 3)
    found = cv2.HoughCircles(blur, cv2.HOUGH_GRADIENT, dp=1, minDist=12, param1=90, param2=16, minRadius=5, maxRadius=15)
    out = []
    if found is None:
        return out
    for x, y, r in np.round(found[0]).astype(int):
        # a real radio has a visible ring: most pixels on the circle's edge are darker than the background
        ring = [gray[int(y + r * np.sin(t)), int(x + r * np.cos(t))] for t in np.linspace(0, 2 * np.pi, 24)
                if 0 <= int(y + r * np.sin(t)) < gray.shape[0] and 0 <= int(x + r * np.cos(t)) < gray.shape[1]]
        bg = float(np.median(gray[max(0, y - r - 4):y + r + 5, max(0, x - r - 4):x + r + 5]))
        if not ring or np.mean([p < bg - 25 for p in ring]) < 0.6:
            continue
        out.append((int(x - r), int(y - r), int(x + r), int(y + r)))
    return out


# ------------------------------------------------------------------ classification

def _stats(rgb, gray, box):
    x0, y0, x1, y1 = box
    inner = gray[y0 + 3:y1 - 3, x0 + 3:x1 - 3]
    ring = np.concatenate([gray[max(0, y0 - 5):y0 - 1, x0:x1].ravel(), gray[y1 + 1:y1 + 5, x0:x1].ravel()]) \
        if y0 > 5 and y1 + 5 < gray.shape[0] else gray[y0:y1, x0:x1].ravel()
    col = rgb[y0 + 3:y1 - 3, x0 + 3:x1 - 3].reshape(-1, 3).astype(int)
    sat = float(np.mean(col.max(1) - col.min(1))) if len(col) else 0
    return {
        "inner_mean": float(inner.mean()) if inner.size else 255, "inner_std": float(inner.std()) if inner.size else 0,
        "outside_mean": float(ring.mean()) if ring.size else 255, "saturation": sat,
    }


def _chevron(gray, box, text_boxes=()):
    """A small dark mark in the rightmost part of a field, and nothing else there: a dropdown arrow.
    Text reaching into that zone means it's the text's own letters, not an arrow."""
    x0, y0, x1, y1 = box
    h = y1 - y0
    zx = max(x0, x1 - max(h, 28))
    if any(tb[2] > zx + 4 and tb[0] < x1 and tb[1] < y1 and tb[3] > y0 and tb[2] - tb[0] > 0.6 * (x1 - zx) for tb in text_boxes):
        return False
    zone = gray[y0 + 4:y1 - 4, zx:x1 - 4]
    if zone.size == 0:
        return False
    dark = zone < np.median(zone) - 60
    frac = dark.mean()
    return 0.01 < frac < 0.25 and dark[:, :].any(axis=0).sum() <= 20


def _text_in_box(tb, box, pad=4):
    """A text line belongs to a box when its centre is inside and it doesn't stick out sideways (OCR's line
    box is often a few pixels taller than a thin button)."""
    cx, cy = (tb[0] + tb[2]) / 2, (tb[1] + tb[3]) / 2
    return box[0] <= cx <= box[2] and box[1] <= cy <= box[3] and tb[0] >= box[0] - pad and tb[2] <= box[2] + pad


def _texts_in(lines, box, image=None, any_lines=None):
    """Text inside a box. When OCR merged the text of neighbouring boxes into one line ("Tab one Tab two"),
    read this box on its own."""
    inside = [t for t, _, b in lines if _text_in_box(b, box)]
    if inside or image is None:
        return inside
    overlaps = [b for _, _, b in (any_lines or lines) if _area(b) and (min(b[2], box[2]) - max(b[0], box[0])) > 0.3 * (box[2] - box[0])
                and min(b[3], box[3]) - max(b[1], box[1]) > 0.5 * (box[3] - box[1])]
    if not overlaps:
        return []
    return _read_box(image, box)


def _read_box(image, box, min_score=0.7):
    """Recognition-only OCR of what's inside a box, trimmed tight to the ink."""
    x0, y0, x1, y1 = box[0] + 3, box[1] + 3, box[2] - 3, box[3] - 3
    g = np.asarray(image.convert("L"))[y0:y1, x0:x1]
    if g.size == 0:
        return []
    ink = np.abs(g.astype(int) - int(np.median(g))) > 40           # trim to the text itself: recognition reads tight
    rs, cs = np.where(ink.any(axis=1))[0], np.where(ink.any(axis=0))[0]
    if len(rs) < 3 or len(cs) < 3:
        return []
    crop = image.crop((x0 + max(0, cs[0] - 3), y0 + max(0, rs[0] - 3), x0 + min(g.shape[1], cs[-1] + 4), y0 + min(g.shape[0], rs[-1] + 4)))
    text = ocr.read_crop(crop, min_score=min_score)
    return [text] if text else []


def _text_is_grey(gray, lines, box):
    """Placeholder text is light grey; button and value text is dark (or white on a coloured button)."""
    tb = next((b for t, _, b in lines if _text_in_box(b, box)), None)
    if tb is None:
        return False
    x0, y0, x1, y1 = (int(v) for v in tb)
    region = gray[max(0, y0):y1, max(0, x0):x1]
    if region.size == 0:
        return False
    bgv = float(np.median(region))
    mask = region < bgv - 25
    ink = region[mask]
    # placeholder grey (#999, #757575) stays light even at its darkest pixel; small dark text is antialiased,
    # so most of its pixels are mid-grey, but its darkest few are dark
    if not (ink.size and bgv > 200 and float(np.percentile(ink, 3)) > 100):
        return False
    if _IMAGE is not None:                                 # blue link-style text is light too, but it's coloured
        rgb = np.asarray(_IMAGE.convert("RGB"), dtype=np.int16)[max(0, y0):y1, max(0, x0):x1][mask]
        if float(np.median(rgb.max(axis=1) - rgb.min(axis=1))) > 60:
            return False
    return True


def _text_colour(tb):
    """How coloured a line of text is (0 = black or grey, ~150+ = link blue): median channel spread of its ink."""
    if _IMAGE is None:
        return 0.0
    x0, y0, x1, y1 = (int(v) for v in tb)
    g = _GRAY[max(0, y0):y1, max(0, x0):x1]
    if g.size == 0:
        return 0.0
    mask = g < float(np.median(g)) - 40
    if mask.sum() < 5:
        return 0.0
    core = mask & (g <= np.percentile(g[mask], 30))          # letter cores: edges carry subpixel colour fringes
    rgb = np.asarray(_IMAGE.convert("RGB"), dtype=np.int16)[max(0, y0):y1, max(0, x0):x1][core]
    return float(np.median(rgb.max(axis=1) - rgb.min(axis=1)))


def _text_right(lines, box, max_gap=60):
    cy = (box[1] + box[3]) / 2
    cands = [(abs(b[0] - box[2]), t) for t, _, b in lines if b[1] - 6 <= cy <= b[3] + 6 and -8 <= b[0] - box[2] <= max_gap
             and b[2] > box[2] + 4]
    return min(cands)[1] if cands else None


O_LIKE = re.compile(r"^[oO0\u25cb\u25cf@]")


def _side_label(lines, box):
    """Label of a radio or checkbox: text just to its right, or, when OCR's text box swallowed the
    shape, the text of a box that starts at the shape (as long as that text doesn't begin with a
    letter the shape could be, like "O")."""
    right = _text_right(lines, box)
    if right:
        return right
    cy = (box[1] + box[3]) / 2
    for t, _, b in lines:
        if b[1] - 4 <= cy <= b[3] + 4 and b[0] - 8 <= box[0] <= b[0] + 8 and b[2] > box[2] + 10 and not O_LIKE.match(t):
            return t
    return None


_IMAGE = None                 # the image being analysed (set by detect)
_GRAY = None


def _is_letter(box, lines):
    """Part of a word? A shape inside an OCR text line is a letter if other ink sits right against it: letters
    in a word are 1-3 px apart, while a radio or checkbox has a clear gap on both sides (before its label).
    (Size alone can't tell: native radios and checkboxes are smaller than the text beside them.)"""
    for t, _, b in lines:
        if not _inside(box, b, 2):
            continue
        if _IMAGE is None:
            return (box[3] - box[1]) < 0.7 * (b[3] - b[1])
        g = _GRAY
        x0, y0, x1, y1 = box
        # background from the whole text line (a patch around a letter's hole is mostly the letter itself)
        bg = float(np.median(g[max(0, int(b[1])):int(b[3]) + 1, max(0, int(b[0])):int(b[2]) + 1]))
        dark_px = g[y0:y1, x0:x1] < bg - 60                  # the shape's real edges (edge boxes run 1-2 px wide)
        cs = np.where(dark_px.any(axis=0))[0]
        if len(cs) >= 3:
            x0, x1 = x0 + cs[0], x0 + cs[-1] + 1
        rows = g[y0 + 1:y1 - 1]
        if rows.size == 0:
            return True
        ink = lambda xa, xb: bool((rows[:, max(0, xa):max(0, xb)] < bg - 60).any()) if xb > xa else False
        line_h = b[3] - b[1]
        at_start = x0 <= b[0] + 8                            # OCR's line began at the control (it swallowed it)
        word_gap = max(4, int(0.25 * line_h))                 # otherwise a control follows a word-sized gap
        clear_left = at_start or not ink(x0 - word_gap, x0)
        clear_right = not ink(x1, x1 + max(5, int(0.3 * (y1 - y0))))   # next letter; a label sits further off
        return not (clear_left and clear_right)
    return False


def _label_in_line(lines, box, shapes):
    """When OCR merged "○ Yes  ○ No" into one line, give each shape the words that follow it, up to the next
    shape. The text's width is spread over the gaps between shapes (the shapes themselves aren't text)."""
    cy = (box[1] + box[3]) / 2
    for t, _, b in lines:
        if not (b[1] - 4 <= cy <= b[3] + 4 and b[0] - 8 <= box[2] and box[0] <= b[2]):
            continue
        row = sorted({s for s in shapes if b[1] - 4 <= (s[1] + s[3]) / 2 <= b[3] + 4 and b[0] - 8 <= s[0] <= b[2]} | {box})
        if len(row) < 2:
            return None                                   # only one control on this line: use the whole text
        if _IMAGE is not None:                            # read the gap after this shape on its own (OCR may have
            i = row.index(box)                            # run the words together: "NewsletterSmallLarge")
            gx0 = box[2] + 2
            gx1 = (row[i + 1][0] - 2) if i + 1 < len(row) else int(b[2]) + 2
            if gx1 - gx0 > 8:
                t_gap = ocr.read_crop(_IMAGE.crop((gx0, int(b[1]), gx1, int(b[3]))), min_score=0.6)
                if t_gap and re.search(r"[A-Za-z]{2}", t_gap):
                    return t_gap
        gaps = [(r[2], (row[i + 1][0] if i + 1 < len(row) else b[2])) for i, r in enumerate(row)]
        text_w = sum(max(0, g1 - g0) for g0, g1 in gaps) or 1
        words = t.split(" ")
        per = text_w / max(len(t), 1)
        slot, used, assigned = 0, 0.0, {i: [] for i in range(len(row))}
        for w in words:
            need = (len(w) + 1) * per
            while slot < len(gaps) - 1 and used + need / 2 > gaps[slot][1] - gaps[slot][0]:
                slot, used = slot + 1, 0.0
            assigned[slot].append(w)
            used += need
        mine = assigned[row.index(box)]
        return " ".join(mine) or None
    return None


_BOXES = []                   # rectangles on the current image: text inside one belongs to that box, not a label
_SMALL = []                   # small shapes on the current image (checkbox/radio candidates)


def _question_for(lines, box):
    """The field's question: text just above it (it may touch the box), preferring text aligned with the field's
    left edge; otherwise text just to its left on the same line (forms with labels beside the field). Text that
    sits inside another box (a neighbouring field's placeholder, a button's caption) is never the question."""
    lines = [l for l in lines if not any(r != box and _text_in_box(l[2], r) for r in _BOXES)]
    # an option's own text ("○ Male", "☐ Sports") isn't the question for the field below the options
    option = lambda b: any(-8 <= b[0] - s[2] <= 30 and b[1] - 4 <= (s[1] + s[3]) / 2 <= b[3] + 4 for s in _SMALL)
    lines = [l for l in lines if not option(l[2])]
    above = [(max(0, box[1] - b[3]) + 0.3 * abs(b[0] - box[0]), t) for t, _, b in lines
             if -8 <= box[1] - b[3] <= 45 and b[1] < box[1] - 2 and b[0] < box[2] and b[2] > box[0] - 10
             and abs(b[0] - box[0]) < 120]
    cy = (box[1] + box[3]) / 2
    left = [(box[0] - b[2], t) for t, _, b in lines if b[1] - 6 <= cy <= b[3] + 6 and -4 <= box[0] - b[2] <= 250]
    best_above = min(above) if above else None
    aligned = best_above and any(t == best_above[1] and abs(b[0] - box[0]) <= 24 for t, _, b in lines)
    if best_above and best_above[0] <= 30 and (aligned or not left):
        return best_above[1]
    if left:
        return min(left)[1]
    return best_above[1] if best_above else None


def _radio_like(gray, box):
    """A radio is a ring with an empty centre, or a ring around a solid dot with a clear gap between them. An
    icon in a circle (a tick, an "i", a glyph) has ink in that gap."""
    x0, y0, x1, y1 = box
    r = (min(x1 - x0, y1 - y0)) / 2
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    yy, xx = np.mgrid[int(y0):int(y1), int(x0):int(x1)]
    d = np.hypot(xx - cx + 0.5, yy - cy + 0.5)
    patch = gray[int(y0):int(y1), int(x0):int(x1)].astype(float)
    if patch.shape != d.shape or patch.size == 0:
        return True
    bg = float(np.median(patch[d > r * 1.05])) if (d > r * 1.05).any() else 255.0
    ink = patch < bg - 50
    core = d <= 0.35 * r
    core_ink = float(ink[core].mean()) if core.any() else 0
    outline = (d > 0.7 * r) & (d <= 1.0 * r)
    thr = min(50.0, 0.5 * (bg - float(patch.min())))     # faint outlines (#adb5bd, #dee2e6) still count
    if thr < 10 or not outline.any() or float((patch < bg - thr)[outline].mean()) < 0.2:
        return False                                 # no visible ring (a shape in a picture, same brightness as it)
    if core_ink < 0.15:
        return True                                  # empty centre: an unselected radio
    # selected: a solid dot, then a clear ring before the outline (the dot's size varies by design)
    for lo in (0.45, 0.55, 0.62):
        band = (d > lo * r) & (d < (lo + 0.1) * r)
        if band.any() and float(ink[band].mean()) < 0.25:
            return core_ink > 0.6
    return False


def _tick_or_fill(gray, box, bg):
    """A ticked checkbox holds one big mark (a tick spanning most of the box) or is filled solid. Icons hold small
    separate specks (a speech bubble's dots, an "i")."""
    cv2 = _cv()
    x0, y0, x1, y1 = box
    dark_px = gray[y0:y1, x0:x1] < bg - 60                  # the drawn outline's real edges, then look inside it
    rs, cs = np.where(dark_px.any(axis=1))[0], np.where(dark_px.any(axis=0))[0]
    if len(rs) >= 6 and len(cs) >= 6:
        y0, y1, x0, x1 = y0 + rs[0], y0 + rs[-1] + 1, x0 + cs[0], x0 + cs[-1] + 1
    inner = gray[y0 + 3:y1 - 3, x0 + 3:x1 - 3]
    if inner.size == 0:
        return False
    ink = (inner < bg - 60).astype(np.uint8)
    if ink.mean() > 0.5:
        return True                                     # filled (a coloured checked box, usually with a light tick)
    n, _, stats, _ = cv2.connectedComponentsWithStats(ink, connectivity=8)
    if n <= 1:
        return False
    big = max(stats[1:], key=lambda st_: st_[cv2.CC_STAT_AREA])
    return big[cv2.CC_STAT_WIDTH] >= 0.45 * inner.shape[1] and big[cv2.CC_STAT_HEIGHT] >= 0.4 * inner.shape[0]


def _radio(gray, box, label, cues):
    x0, y0, x1, y1 = box
    r = max(2, (x1 - x0) // 2)
    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
    centre = gray[cy - r // 3:cy + r // 3 + 1, cx - r // 3:cx + r // 3 + 1]
    around = float(np.median(gray[max(0, y0 - 4):y1 + 5, max(0, x0 - 4):x1 + 5]))
    selected = bool(centre.size) and float(centre.mean()) < around - 50
    return {"kind": "radio", "box": box, "text": None, "label": label, "state": {"checked": selected},
            "cues": cues, "confidence": 0.7}


def question_above(lines, box):
    """The question for a group of radios or a field: the nearest text line just above it."""
    above = [(box[1] - b[3], t) for t, _, b in lines
             if 0 <= box[1] - b[3] <= 50 and b[0] < box[2] + 40 and b[2] > box[0] - 10 and abs(b[0] - box[0]) < 160]
    return min(above)[1] if above else None


LABEL_SCORE = 0.85            # OCR confidence needed before text is trusted as a label (icons read as garble)

IMAGES_JS = """() => [...document.querySelectorAll('img,svg,picture,video,object,embed')].map(e => {
    const r = e.getBoundingClientRect();
    return [r.left + scrollX, r.top + scrollY, r.right + scrollX, r.bottom + scrollY];
}).filter(b => b[2] - b[0] > 4 && b[3] - b[1] > 4)"""


def _fill_button(rgb, tb):
    """Borderless buttons and tabs: a short text line sitting on a flat patch of colour (a pale pill on white, a
    white chip on grey) with clean straight edges and padding all round. Walks out from the text through the
    fill colour until the colour changes, then checks each edge is a straight line. Returns the box or None."""
    H, W = rgb.shape[:2]
    x0, y0, x1, y1 = (int(round(v)) for v in tb)
    h = y1 - y0
    cy = (y0 + y1) // 2
    if h < 10 or x0 < 4 or x1 > W - 5 or y0 < 3 or y1 > H - 4:
        return None
    px = lambda x, y: rgb[y, x].astype(int)
    diff = lambda a, b: int(np.abs(a - b).sum())
    fill = px(x0 - 2, cy)
    if diff(fill, px(min(W - 1, x1 + 2), cy)) > 10:
        return None                                         # not the same colour both sides of the text

    def walk(x, y, dx, dy, limit):
        for n in range(limit):
            if not (0 <= x < W and 0 <= y < H):
                return None
            if diff(px(x, y), fill) > 10:
                return x, y, n
            x, y = x + dx, y + dy
        return None

    l, r = walk(x0 - 2, cy, -1, 0, 3 * h), walk(x1 + 2, cy, 1, 0, 3 * h)
    if not l or not r:
        return None
    L, R = l[0] + 1, r[0]
    col = (L + x0) // 2 if x0 - L >= 4 else L + 2
    u, d = walk(col, cy, 0, -1, h + 30), walk(col, cy, 0, 1, h + 30)
    if not u or not d:
        return None
    T, B = u[1] + 1, d[1]
    w, bh = R - L, B - T
    if not (bh >= max(18, h - 4) and bh <= 70 and 30 <= w <= 400 and x0 - L >= 6 and R - x1 >= 6):
        return None
    # the first pixel past the fill on each side (L-1, R, T-1, B) is an edge: the start of a different
    # background, or a thin outline around a patch the same colour as the page (a faint-bordered button)
    outside = [px(L - 1, cy), px(R, cy), px(col, T - 1), px(col, B)]
    if min(diff(o, fill) for o in outside) < 12:
        return None                                         # the colour must change on every side
    # straight edges: along each side (away from rounded corners) inside is fill, the edge pixel is not
    for t in np.linspace(0.25, 0.75, 5):
        yy, xx = int(T + t * bh), int(L + t * w)
        if (diff(px(L + 1, yy), fill) > 12 or diff(px(L - 1, yy), fill) < 12 or
                diff(px(R - 2, yy), fill) > 12 or diff(px(R, yy), fill) < 12 or
                diff(px(xx, T - 1), fill) < 12 or diff(px(xx, B), fill) < 12):
            return None
    return (L, T, R + 1, B + 1)


def detect(image, known=(), ocr_lines=None, max_candidates=60, images=()):
    """Controls in a screenshot that DOM discovery didn't find.
    image: PIL image (full page). known: [(x0, y0, x1, y1)] boxes of elements already found.
    images: boxes of <img>/<svg>/<video> on the page (logos and illustrations are not controls; a <canvas>
    is not listed, since canvas-drawn forms are exactly what this is for).
    Returns [{kind, bbox:{x,y,width,height}, text, label, state, cues, confidence}]."""
    rgb = np.asarray(image.convert("RGB"))
    gray = np.asarray(image.convert("L"))
    global _IMAGE, _GRAY
    _IMAGE = image
    _GRAY = np.asarray(image.convert("L"))
    all_lines = ocr_lines if ocr_lines is not None else ocr.read_lines(image, min_score=0.5)
    letters_lines = all_lines                              # any text, for rejecting letters
    lines = [l for l in all_lines if l[1] >= LABEL_SCORE]   # confident text only, for labels
    text_boxes = [b for _, _, b in lines]
    known = list(known)
    cands = []
    unlabeled = []                                          # empty boxes with no question

    shapes = _rectangles(gray)
    global _BOXES
    _BOXES = [b for b, _ in shapes if (b[2] - b[0]) >= 40 and (b[3] - b[1]) >= 16]
    small = [b for b, _ in shapes if 10 <= b[2] - b[0] <= 32 and 10 <= b[3] - b[1] <= 32 and not _is_letter(b, letters_lines)]
    global _SMALL
    _SMALL = small
    for box, extent in shapes:
        x0, y0, x1, y1 = box
        w, h = x1 - x0, y1 - y0
        st = _stats(rgb, gray, box)
        inside = _texts_in(lines, box, image, letters_lines)
        text = " ".join(inside).strip() or None
        filled = abs(st["inner_mean"] - st["outside_mean"]) > 45 or st["saturation"] > 60
        far = np.concatenate([gray[max(0, y0 - 9):max(0, y0 - 5), x0:x1].ravel(), gray[y1 + 5:y1 + 9, x0:x1].ravel()])
        shaded = filled or (h > 6 and far.size > 0 and          # a light grey face, against the page beyond its border
                            float(np.median(gray[y0 + 2:y1 - 2, x0 + 2:x1 - 2])) < float(np.median(far)) - 6)
        after = [(t, b) for t, _, b in letters_lines if (0 <= b[0] - x1 <= 14 or (b[0] <= x0 + 6 and b[2] > x1 + 20))
                 and b[1] - 4 <= (y0 + y1) / 2 <= b[3] + 4]          # text starts right after it: its icon
        icon_of_text = bool(after)
        empty_or_ticked = lambda: (float((gray[y0 + 3:y1 - 3, x0 + 3:x1 - 3] < st["outside_mean"] - 60).mean()) <= 0.08
                                   or _tick_or_fill(gray, box, st["outside_mean"])
                                   or (_is_round(gray, box) and _radio_like(gray, box)))
        if icon_of_text and 12 <= w <= 40 and 12 <= h <= 40 and st["outside_mean"] >= 120 and not empty_or_ticked():
            t, tb = after[0]
            t = re.sub(r"^\W{1,2}\s*", "", t)                    # OCR often reads the icon as "*" or "@"
            if 1 <= len(t.split()) <= 4 and _text_colour(tb) > 60 and not any(_text_in_box(tb, r) for r in _BOXES):
                # an icon, then short coloured (link-blue) text: an icon button ("💬 Share Feedback")
                cands.append({"kind": "button", "box": (x0, min(y0, int(tb[1])), int(tb[2]), max(y1, int(tb[3]))),
                              "text": t, "label": t, "state": {}, "cues": ["icon + coloured text"], "confidence": 0.5})
                continue
        if 16 <= w <= 40 and 16 <= h <= 40 and shaded and st["saturation"] < 60 and st["outside_mean"] >= 120 \
                and not icon_of_text and not _is_letter(box, letters_lines) and (text or (text := " ".join(_read_box(image, box, 0.85))) or None) \
                and len(text) <= 3:
            cands.append({"kind": "button", "box": box, "text": text, "label": text, "state": {},
                          "cues": ["small filled box", "text inside"], "confidence": 0.5})    # a "?" / "+" button
            continue
        if 10 <= w <= 32 and 10 <= h <= 32 and 0.75 <= w / h <= 1.33:
            # small square or circle: a checkbox or radio, unless it's a letter inside a word
            if _is_letter(box, letters_lines):
                continue
            if st["outside_mean"] < 120:
                continue                                    # on a dark bar: a menu icon, not a form option
            label = _label_in_line(lines, box, small) or _side_label(lines, box)
            if not label:
                continue
            if _is_round(gray, box):                            # round: a radio (unless it's an icon in a circle)
                if _radio_like(gray, box):
                    cands.append(_radio(gray, box, label, ["circle", "text beside it"]))
                continue
            ticked = float((gray[y0 + 3:y1 - 3, x0 + 3:x1 - 3] < st["outside_mean"] - 60).mean()) > 0.08
            if ticked and not _tick_or_fill(gray, box, st["outside_mean"]):
                continue                                    # marks inside that are neither a tick nor a fill: an icon
            cands.append({"kind": "checkbox", "box": box, "text": None, "label": label,
                          "state": {"checked": ticked}, "cues": ["small square", "text beside it"], "confidence": 0.7})
            continue
        if h < 18 or w < 40:
            continue
        if any(b[0] < x0 - 12 and b[2] > x1 + 12 and min(b[3], y1) - max(b[1], y0) > 0.6 * h for _, _, b in letters_lines):
            continue                                        # a line of text runs through and past it: letters, not a box
        if filled and h <= 70 and w <= 460 and text:
            cands.append({"kind": "button", "box": box, "text": text, "label": text, "state": {},
                          "cues": ["filled rectangle", "text inside"], "confidence": 0.75})
            continue
        grey_text = _text_is_grey(gray, lines, box)
        if h <= 48 and w <= 320 and text and not grey_text and not DROPDOWN_WORDS.match(text) and not DATE_WORDS.search(text):
            tb = next((b for t, _, b in lines if _text_in_box(b, box)), None)
            est = tb or (x0 + (w - len(text) * 7.5) / 2, y0, x0 + (w + len(text) * 7.5) / 2, y1)
            if abs((est[0] + est[2]) / 2 - (x0 + x1) / 2) < 0.15 * w and (est[2] - est[0]) >= 0.35 * w:
                cands.append({"kind": "button", "box": box, "text": text, "label": text, "state": {},
                              "cues": ["small rectangle", "centred text"], "confidence": 0.6})
                continue
        if h <= 48 and w <= 200 and text and grey_text and len(text.split()) <= 2 \
                and not DROPDOWN_WORDS.match(text) and not DATE_WORDS.search(text):
            # grey text centred in a small box: a disabled button (a placeholder sits at a field's left)
            tb = next((b for t, _, b in lines if _text_in_box(b, box)), None)
            if tb and abs((tb[0] + tb[2]) / 2 - (x0 + x1) / 2) < 0.1 * w and tb[0] - x0 >= 12:
                cands.append({"kind": "button", "box": box, "text": text, "label": text, "state": {"disabled": True},
                              "cues": ["small rectangle", "centred grey text (disabled)"], "confidence": 0.5})
                continue
        if h > 70 and w >= 150:
            # a tall box: a text area if it's empty inside (or holds one line of placeholder) and has a question
            dark_frac = float((gray[y0 + 4:y1 - 4, x0 + 4:x1 - 4] < st["outside_mean"] - 60).mean()) if h > 8 else 1
            label = _question_for(lines, box)
            if label and dark_frac < 0.02 and len(inside) <= 1:
                cands.append({"kind": "text_field", "box": box, "text": text, "label": label, "state": {},
                              "cues": ["tall empty rectangle (text area)"], "confidence": 0.55})
            continue
        if h <= 60 and w <= 700 and text and not grey_text and len(text.split()) <= 4 \
                and not DROPDOWN_WORDS.match(text) and not DATE_WORDS.search(text):
            tb = next((b for t, _, b in lines if _text_in_box(b, box)), None)
            if tb is not None:
                gap_l, gap_r = tb[0] - x0, x1 - tb[2]
                if gap_l > (4 if w < 130 else max(16, 0.2 * w)) and abs(gap_l - gap_r) < max(6, 0.12 * w):   # a word in the middle: a button
                    cands.append({"kind": "button", "box": box, "text": text, "label": text, "state": {},
                                  "cues": ["rectangle", "short centred text"], "confidence": 0.6})
                    continue
        if w / h >= 2.2 and h <= 70:
            centred = False
            if text:
                tb = next((b for t, _, b in lines if _text_in_box(b, box)), None)
                centred = bool(tb) and abs((tb[0] + tb[2]) / 2 - (x0 + x1) / 2) < 0.12 * w and w <= 300
            if centred and not DROPDOWN_WORDS.match(text or "") and not DATE_WORDS.search(text or ""):
                cands.append({"kind": "button", "box": box, "text": text, "label": text, "state": {},
                              "cues": ["outlined rectangle", "centred text"], "confidence": 0.6})
                continue
            if text and len(text.split()) >= 8 and not grey_text:
                continue                                    # a bordered box holding a sentence: an info banner
            if NO_FILE.match(text or ""):
                continue                                    # "No file chosen": its "Choose File" button is the control
            if FILE_WORDS.match(text or ""):
                cands.append({"kind": "button", "box": box, "text": text, "label": _question_for(lines, box) or text,
                              "state": {"file_input": True}, "cues": ["'Choose File' box (file upload)"], "confidence": 0.6})
                continue
            kind, cues = "text_field", ["empty or placeholder rectangle"]
            chev = _chevron(gray, box, text_boxes)
            if chev or DROPDOWN_WORDS.match(text or ""):
                kind, cues = "dropdown", cues + (["chevron at right"] if chev else ["'select/choose' placeholder"])
            elif DATE_WORDS.search(text or ""):
                kind, cues = "date_field", cues + ["MM/DD placeholder"]
            label = _question_for(lines, box)
            if not label and not text:
                unlabeled.append({"kind": kind, "box": box, "text": None, "label": None, "state": {},
                                  "cues": cues + ["no label (in a row of fields)"], "confidence": 0.45})
                continue                                    # kept only if it sits in a row with other fields
            state = {}
            fill = float(np.median(gray[y0 + 3:y1 - 3, x0 + 3:x1 - 3])) if h > 8 else 255
            if fill < st["outside_mean"] - 8 and st["saturation"] < 20 and (grey_text or not text):
                state, cues = {"disabled": True}, cues + ["grey fill (disabled)"]
            cands.append({"kind": kind, "box": box, "text": text, "label": label, "state": state,
                          "cues": cues, "confidence": 0.65})

    # an empty unlabelled box beside other fields on the same row is one more field of that form (a
    # "City [    ] State [  ] Zip [     ]" row where one label was missed)
    fields = [c for c in cands if c["kind"] in ("text_field", "dropdown", "date_field")]
    for u in unlabeled:
        cy = (u["box"][1] + u["box"][3]) / 2
        if any(abs((f["box"][1] + f["box"][3]) / 2 - cy) < 6 and min(abs(f["box"][0] - u["box"][2]), abs(u["box"][0] - f["box"][2])) < 60
               for f in fields) and not any(_iou(u["box"], c["box"]) > 0.3 for c in cands):
            cands.append(u)

    for t, _, tb in lines:                                  # borderless buttons: text on a pale pill
        if len(t.split()) > 4 or DROPDOWN_WORDS.match(t) or any(_text_in_box(tb, c["box"]) for c in cands):
            continue
        box = _fill_button(rgb, tb)
        if box and not any(_iou(box, c["box"]) > 0.3 for c in cands):
            t = re.sub(r"^\W{1,2}\s*", "", t) or t               # an icon read as "*" / "@"
            grey = _text_is_grey(gray, [(t, 1.0, tb)], (box[0], min(box[1], int(tb[1])), box[2], max(box[3], int(tb[3]) + 1)))
            cands.append({"kind": "button", "box": box, "text": t, "label": t, "state": {"disabled": True} if grey else {},
                          "cues": ["flat patch or thin outline around text (borderless button)"] + (["grey text (disabled)"] if grey else []),
                          "confidence": 0.55})

    for box in _circles(gray):                              # circles the contour pass missed
        if _is_letter(box, letters_lines) or any(_iou(box, c["box"]) > 0.3 for c in cands):
            continue
        label = _label_in_line(lines, box, small) or _side_label(lines, box)
        if label and _radio_like(gray, box):
            cands.append(_radio(gray, box, label, ["circle (Hough)", "text beside it"]))

    # a box that contains other found controls is their container (a group outline), not a control itself
    held = lambda c: [o for o in cands if o is not c and _inside(o["box"], c["box"], 2) and _area(o["box"]) < 0.8 * _area(c["box"])
                      and o["kind"] in ("button", "text_field", "dropdown", "date_field")]
    containers = [c for c in cands if len(held(c)) >= 2]          # an outline around several controls (a Yes/No pair)
    cands = [c for c in cands if c not in containers]
    # a single smaller box inside a control is a duplicate (an inner edge): keep the outer one
    cands = [c for c in cands if not any(o is not c and o["kind"] == c["kind"] and _inside(c["box"], o["box"], 2)
                                         and _area(c["box"]) < 0.8 * _area(o["box"]) for o in cands)]
    # drop what DOM discovery already has; drop small shapes that are really content of a found field or
    # button (a glyph inside a date box); drop boxes nested inside another candidate of the same kind
    big = [c["box"] for c in cands if c["kind"] in ("text_field", "dropdown", "date_field", "button")]
    # coloured (filled) boxes: anything small inside one is that button's icon, not a checkbox or radio
    filled_boxes = [b for b, _ in shapes if (b[2] - b[0]) > 60 and (b[3] - b[1]) <= 80
                    and (lambda st: abs(st["inner_mean"] - st["outside_mean"]) > 45 or st["saturation"] > 60)(_stats(rgb, gray, b))]
    out = []
    for c in sorted(cands, key=lambda c: (c["box"][1], c["box"][0])):
        if _covered(c["box"], known):
            continue
        if any(_area(c["box"]) and _iou(c["box"], im) * (_area(c["box"]) + _area(im)) / (1 + _iou(c["box"], im)) > 0.5 * _area(c["box"])
               for im in images):
            continue                                        # sits on a logo, icon or illustration
        if c["kind"] in ("radio", "checkbox") and any(_inside(c["box"], b, 2) for b in big + filled_boxes):
            continue
        if c["kind"] in ("radio", "checkbox") and len(re.findall(r"[A-Za-z]", c["label"] or "")) < 2:
            continue                                        # "03-111-276-278" beside a phone icon is not an option
        if any((o["kind"] == c["kind"] or {o["kind"], c["kind"]} <= {"radio", "checkbox"}) and _inside(c["box"], o["box"], 3)
               for o in out):
            continue
        out.append(c)
    # radios that share a line or column with other radios form a group (the question is found once)
    for c in out:
        x0, y0, x1, y1 = c.pop("box")
        c["bbox"] = {"x": int(x0), "y": int(y0), "width": int(x1 - x0), "height": int(y1 - y0)}
    return out[:max_candidates]


def radio_groups(cands, lines=()):
    """Groups visually found radios that sit on one line (or one column) into questions."""
    radios = [c for c in cands if c["kind"] == "radio"]
    groups = []
    for r in radios:
        cy, cx = r["bbox"]["y"] + r["bbox"]["height"] / 2, r["bbox"]["x"]
        g = next((g for g in groups if abs(g["cy"] - cy) < 10 or abs(g["cx"] - cx) < 6), None)
        if g:
            g["items"].append(r)
        else:
            groups.append({"cy": cy, "cx": cx, "items": [r]})
    return [g["items"] for g in groups]


if __name__ == "__main__":
    img = Image.open(sys.argv[1])
    for c in detect(img):
        print(f"{c['kind']:10} {c['bbox']}  text={c['text']!r}  label={c['label']!r}  state={c['state']}  cues={c['cues']}")

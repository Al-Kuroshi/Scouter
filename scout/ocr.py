"""Reads text off screenshots with RapidOCR (PP-OCRv5 English models, ONNX Runtime, CPU).

Used when the page doesn't expose a usable label: icon buttons with no aria-label, fields whose
label is an auto-generated id, list items drawn without DOM text, questions not linked to a field.
The model loads lazily on first use (~4 s) and each small crop takes well under a second.
"""
import re

import numpy as np
from PIL import Image

_engine = None
_failed = False


def _get_engine():
    global _engine, _failed
    if _engine is None and not _failed:
        try:
            from rapidocr import LangRec, ModelType, OCRVersion, RapidOCR
            _engine = RapidOCR(params={
                "Rec.lang_type": LangRec.EN,
                "Rec.ocr_version": OCRVersion.PPOCRV5,
                "Rec.model_type": ModelType.MOBILE,
                "Global.log_level": "error",
            })
        except Exception as e:                           # missing package or model download failed
            print(f"  OCR unavailable ({e}); continuing without it")
            _failed = True
    return _engine


def read_lines(img, min_score=0.6):
    """Text lines in reading order: [(text, score, (x0, y0, x1, y1))], coordinates in img pixels."""
    eng = _get_engine()
    if eng is None or img is None or img.width < 4 or img.height < 4:
        return []
    scale = 1
    if img.height < 40:                                  # small crops read better upscaled
        scale = max(1, int(round(40 / img.height)))
        img = img.resize((img.width * scale, img.height * scale), Image.LANCZOS)
    try:
        res = eng(np.asarray(img.convert("RGB")), use_det=True, use_cls=True, use_rec=True)   # explicit: a crop read
    except Exception:                                                                        # may have left rec-only on
        return []
    lines = []
    for box, text, score in zip(res.boxes if res.boxes is not None else [], res.txts or [], res.scores or []):
        text = re.sub(r"\s+", " ", text or "").strip()
        if not text or float(score) < min_score:
            continue
        xs, ys = [p[0] / scale for p in box], [p[1] / scale for p in box]
        lines.append((text, round(float(score), 3), (min(xs), min(ys), max(xs), max(ys))))
    lines.sort(key=lambda l: (round(l[2][1] / 10), l[2][0]))
    return lines


def read_crop(img, min_score=0.6):
    """Text of a crop that is already a single line (a button, a field): recognition only, no text detection
    or rotation pass, so it takes a fraction of read_lines' time."""
    eng = _get_engine()
    if eng is None or img is None or img.width < 4 or img.height < 4:
        return ""
    if img.height < 32:
        s = 32 / img.height
        img = img.resize((max(4, int(img.width * s)), 32), Image.LANCZOS)
    try:
        res = eng(np.asarray(img.convert("RGB")), use_det=False, use_cls=False, use_rec=True)
    except Exception:
        return ""
    txts, scores = list(res.txts or []), list(res.scores or [])
    out = [re.sub(r"\s+", " ", t).strip() for t, sc in zip(txts, scores) if t and float(sc) >= min_score]
    return " ".join(out).strip()


def read_text(img, min_score=0.6):
    return " ".join(t for t, _, _ in read_lines(img, min_score)).strip()


WEAK_LABEL = re.compile(r"^(|:?r\w{0,4}:?|[\w-]*\d{3,}[\w-]*|(radio|input|checkbox|select|field|mui)[-_].*)$", re.I)


def is_weak_label(label, source):
    return source in ("none", "id", "name") or bool(WEAK_LABEL.match((label or "").strip()))


def question_above(full_image, bbox, max_up=90):
    """OCR the strip just above a field (where a form's question usually sits); last line wins."""
    x, y, w = bbox["x"], bbox["y"], bbox["width"]
    top = max(0, y - max_up)
    if y - top < 12:
        return None
    strip = full_image.crop((max(0, x - 8), top, min(full_image.width, x + max(w, 300)), y))
    lines = read_lines(strip)
    if not lines:
        return None
    return lines[-1][0]

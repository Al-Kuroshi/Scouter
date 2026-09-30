"""Image helpers: pixel diff, crops, annotated overviews and the HTML report."""
import html
import io
import json
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

TYPE_COLOURS = {
    "visual": (217, 119, 6),          # found in the screenshot (OpenCV + OCR), not in the page's code
    "link": (37, 99, 235),
    "button": (220, 38, 38),
    "disclosure": (234, 88, 12),
    "text_input": (22, 163, 74),
    "textarea": (22, 163, 74),
    "select": (147, 51, 234),
    "combobox": (147, 51, 234),
    "checkbox": (13, 148, 136),
    "radio": (13, 148, 136),
    "tab": (202, 138, 4),
    "clickable": (219, 39, 119),
}
DEFAULT_COLOUR = (100, 116, 139)


def _font(size=13):
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def load(png_bytes):
    return Image.open(io.BytesIO(png_bytes)).convert("RGB")


def pixel_diff(before_png, after_png, threshold=24):
    """Fraction of pixels that changed, and the bounding box of the change."""
    a = np.asarray(load(before_png), dtype=np.int16)
    b = np.asarray(load(after_png), dtype=np.int16)
    if a.shape != b.shape:
        return 1.0, None
    mask = np.abs(a - b).max(axis=2) > threshold
    if not mask.any():
        return 0.0, None
    ys, xs = np.nonzero(mask)
    region = {"x": int(xs.min()), "y": int(ys.min()),
              "width": int(xs.max() - xs.min() + 1), "height": int(ys.max() - ys.min() + 1)}
    return round(float(mask.mean()), 5), region


def region_diff(before_png, after_png, box, threshold=24):
    """Fraction of changed pixels inside one element's box (viewport coordinates)."""
    a, b = load(before_png), load(after_png)
    if a.size != b.size:
        return None
    x0, y0 = max(0, box["x"]), max(0, box["y"])
    x1, y1 = min(a.width, box["x"] + box["width"]), min(a.height, box["y"] + box["height"])
    if x1 - x0 < 2 or y1 - y0 < 2:
        return None
    ra = np.asarray(a.crop((x0, y0, x1, y1)), dtype=np.int16)
    rb = np.asarray(b.crop((x0, y0, x1, y1)), dtype=np.int16)
    return round(float((np.abs(ra - rb).max(axis=2) > threshold).mean()), 4)


def crop(image, bbox, pad=4):
    x0 = max(0, bbox["x"] - pad)
    y0 = max(0, bbox["y"] - pad)
    x1 = min(image.width, bbox["x"] + bbox["width"] + pad)
    y1 = min(image.height, bbox["y"] + bbox["height"] + pad)
    if x1 - x0 < 2 or y1 - y0 < 2:
        return None
    return image.crop((x0, y0, x1, y1))


def mark(png_bytes, box, out_path):
    """Saves a copy of a viewport screenshot with the element outlined."""
    img = load(png_bytes)
    if box:
        d = ImageDraw.Draw(img)
        x, y, w, h = box["x"], box["y"], box["width"], box["height"]
        for i in range(3):
            d.rectangle([x - 3 - i, y - 3 - i, x + w + 3 + i, y + h + 3 + i], outline=(255, 0, 80))
    img.save(out_path)


def outline(png_bytes, boxes, out_path):
    """Saves a screenshot with several coloured outlines: boxes = [(box, (r, g, b)), ...]."""
    img = load(png_bytes)
    d = ImageDraw.Draw(img)
    for box, colour in boxes:
        x, y, w, h = box["x"], box["y"], box["width"], box["height"]
        for i in range(3):
            d.rectangle([x - 3 - i, y - 3 - i, x + w + 3 + i, y + h + 3 + i], outline=colour)
    img.save(out_path)


def annotate(full_page, elements, out_path):
    """Full-page screenshot with a numbered box on every discovered element."""
    img = full_page.copy()
    d = ImageDraw.Draw(img, "RGBA")
    font = _font()
    for el in elements:
        b = el.get("bbox")
        if not b:
            continue
        colour = TYPE_COLOURS.get(el["object_type"], DEFAULT_COLOUR)
        x, y, w, h = b["x"], b["y"], b["width"], b["height"]
        d.rectangle([x, y, x + w, y + h], outline=colour + (255,), width=2, fill=colour + (28,))
        tag = el["element_id"]
        tw = d.textlength(tag, font=font) + 6
        ty = y - 16 if y >= 16 else y
        d.rectangle([x, ty, x + tw, ty + 16], fill=colour + (230,))
        d.text((x + 3, ty + 1), tag, fill=(255, 255, 255), font=font)
    img.save(out_path)


def write_report(run_dir, page):
    """Static HTML page for browsing every element and its before/after images."""
    run_dir = Path(run_dir)
    esc = html.escape

    def img(src, cls="thumb"):
        return f'<a href="{esc(src)}"><img class="{cls}" src="{esc(src)}" loading="lazy"></a>' if src else ""

    rows = []
    for el in page["elements"]:
        inters = el.get("interactions") or []
        if not inters:
            rows.append(
                f"<tr><td><b>{esc(el['element_id'])}</b></td><td>{img(el.get('crop'), 'crop')}</td>"
                f"<td>{esc(el['object_type'])}</td><td>{esc(el.get('label') or '')}</td>"
                f"<td colspan=4 class=muted>{esc(el.get('skip_reason') or ('revealed by ' + el['revealed_by'] if el.get('revealed_by') else 'not interacted'))}</td></tr>")
            continue
        for it in inters:
            detail = it.get("outcome_detail") or {}
            extra = detail.get("destination_url") or detail.get("dialog_message") or ""
            rows.append(
                f"<tr><td><b>{esc(el['element_id'])}</b></td><td>{img(el.get('crop'), 'crop')}</td>"
                f"<td>{esc(el['object_type'])}</td><td>{esc(el.get('label') or '')}</td>"
                f"<td>{esc(it['action'])}{' = ' + esc(str(it['input_value'])) if it.get('input_value') is not None else ''}</td>"
                f"<td><span class='o o-{esc(it['outcome'])}'>{esc(it['outcome'])}</span><div class=muted>{esc(str(extra))[:120]}</div></td>"
                f"<td>{img(it.get('before_marked') or it.get('before'))}</td><td>{img(it.get('after'))}</td></tr>")

    s = page["summary"]
    doc = f"""<!doctype html><html><head><meta charset="utf-8"><title>Scout report</title>
<style>
:root {{ --bg:#fff; --fg:#111; --muted:#666; --line:#e5e5e5; --chip:#f1f5f9; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#111; --fg:#eee; --muted:#999; --line:#333; --chip:#1e293b; }} }}
body {{ font: 14px system-ui, sans-serif; margin: 16px; background: var(--bg); color: var(--fg); }}
table {{ border-collapse: collapse; width: 100%; }}
td, th {{ border-bottom: 1px solid var(--line); padding: 6px; vertical-align: top; text-align: left; }}
.thumb {{ width: 260px; border: 1px solid var(--line); }}
.crop {{ max-width: 160px; max-height: 80px; }}
.muted {{ color: var(--muted); font-size: 12px; }}
.o {{ background: var(--chip); padding: 2px 6px; border-radius: 4px; font-family: monospace; }}
.stats span {{ margin-right: 16px; }}
</style></head><body>
<h1>Scout report</h1>
<p><a href="{esc(page['final_url'])}">{esc(page['final_url'])}</a> · {esc(page['captured_at'])}</p>
<p class="stats"><span>{s['elements']} elements</span><span>{s['interactions']} interactions</span>
<span>{s['skipped']} skipped</span><span>{s['errors']} errors</span><span>{s['revealed']} revealed</span></p>
<p class="muted">By type: {esc(json.dumps(s['by_type']))}<br>By outcome: {esc(json.dumps(s['by_outcome']))}</p>
<p>{img(page.get('annotated_screenshot'), 'thumb')} {img(page.get('full_page_screenshot'), 'thumb')}</p>
<table><tr><th>ID</th><th>Element</th><th>Type</th><th>Label</th><th>Action</th><th>Outcome</th><th>Before</th><th>After</th></tr>
{''.join(rows)}
</table></body></html>"""
    (run_dir / "report.html").write_text(doc, encoding="utf-8")

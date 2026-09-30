#!/usr/bin/env python3
"""Benchmark for the visual detector (visual_detect.py): how well do OpenCV shapes + OCR find the controls a page has?

Ground truth comes from the browser itself on normal pages: every visible field, dropdown, date field,
checkbox, radio and button in the viewport, with its box, kind and label (a hidden custom-styled checkbox or
radio is placed on its visible label). The detector only sees the screenshot, so where it agrees with the
browser on normal pages, it can be trusted on pages where the browser's code reveals nothing.

    python -m scout bench capture <url> [<url> …] [--name NAME] [--screens 4]   save screenshots + truth
    python -m scout bench score [--set NAME] [--details]                          score the detector on them

Each capture is benchmarks/visual/<name>/<nn>.png + <nn>.json. Scores: recall per kind (truth controls found),
precision (detections that are real controls), kind accuracy and label accuracy on the matches.
"""
import argparse
import asyncio
import json
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

from PIL import Image

from scout import paths

BENCH = paths.BENCHMARKS

TRUTH_JS = r"""() => {
  const out = [], vw = innerWidth, vh = innerHeight;
  const norm = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const vis = (e) => !e.checkVisibility || e.checkVisibility({ visibilityProperty: true, opacityProperty: true });
  const onTop = (e, r) => {
    const cx = Math.min(vw - 1, Math.max(0, (r.left + r.right) / 2)), cy = Math.min(vh - 1, Math.max(0, (r.top + r.bottom) / 2));
    const t = document.elementFromPoint(cx, cy);
    return t && (t === e || e.contains(t) || t.contains(e) || (e.labels && [...e.labels].some((l) => l.contains(t) || t.contains(l))));
  };
  const labelOf = (e) => {
    const aria = norm(e.getAttribute('aria-label')); if (aria) return aria;
    const lb = e.getAttribute('aria-labelledby');
    if (lb) { const t = norm(lb.split(/\s+/).map((id) => (document.getElementById(id) || {}).innerText || '').join(' ')); if (t) return t; }
    if (e.labels && e.labels.length) { const t = norm([...e.labels].map((l) => l.innerText).join(' ')); if (t) return t; }
    if (['BUTTON', 'A'].includes(e.tagName) || ['button', 'tab', 'link'].includes(e.getAttribute('role'))) return norm(e.innerText).slice(0, 80);
    return norm(e.getAttribute('placeholder')) || norm(e.getAttribute('title')) || '';
  };
  const sel = 'input:not([type=hidden]),select,textarea,button,a[href],[role=button],[role=checkbox],[role=radio],' +
              '[role=combobox],[role=switch],[role=tab],[contenteditable=true],[aria-pressed]';
  for (const e of document.querySelectorAll(sel)) {
    if (e.closest('[data-scout-ignore]')) continue;
    const t = (e.getAttribute('type') || '').toLowerCase(), role = (e.getAttribute('role') || '').toLowerCase(), tag = e.tagName.toLowerCase();
    let kind = 'button';
    if (tag === 'select' || role === 'combobox' || role === 'listbox' || e.getAttribute('aria-haspopup') === 'listbox') kind = 'dropdown';
    else if (t === 'checkbox' || role === 'checkbox' || role === 'switch') kind = 'checkbox';
    else if (t === 'radio' || role === 'radio') kind = 'radio';
    else if (['date', 'datetime-local', 'month'].includes(t)) kind = 'date_field';
    else if (tag === 'textarea' || e.isContentEditable || (tag === 'input' && !['button', 'submit', 'reset', 'image', 'file', 'range', 'color'].includes(t))) kind = 'text_field';
    else if (tag === 'a' && role !== 'button') kind = 'link';
    else if (tag === 'input' && ['range', 'color'].includes(t)) kind = 'other';
    let el = e, r = e.getBoundingClientRect();
    if ((kind === 'checkbox' || kind === 'radio') && (!vis(e) || r.width < 4)) {
      // a custom control: the input is invisible and a styled box is drawn instead. Use the nearest visible
      // small wrapper (the drawn box), else its label
      let a = e.parentElement, found = null;
      for (let d = 0; a && d < 3 && !found; a = a.parentElement, d++) {
        const ar = a.getBoundingClientRect();
        if (vis(a) && ar.width >= 8 && ar.width <= 60 && ar.height >= 8 && ar.height <= 60) found = a;
      }
      if (found) { el = found; r = found.getBoundingClientRect(); }
      else if (e.labels && e.labels[0]) { el = e.labels[0]; r = el.getBoundingClientRect(); }
    }
    if (r.width < 4 || r.height < 4 || r.bottom < 0 || r.top > vh || r.right < 0 || r.left > vw) continue;
    if (!vis(el) || !onTop(el, r)) continue;
    // other acceptable labels: placeholder, and the nearest text before the control (a label not linked in code)
    const alts = [norm(e.getAttribute('placeholder'))];
    for (let a = e, d = 0; a && d < 4 && alts.length < 3; a = a.parentElement, d++) {
      let sib = a.previousElementSibling;
      while (sib && !norm(sib.innerText)) sib = sib.previousElementSibling;
      if (sib && norm(sib.innerText).length <= 80) { alts.push(norm(sib.innerText)); break; }
    }
    out.push({ kind, box: [r.left, r.top, r.right, r.bottom].map(Math.round), label: labelOf(e), alts: alts.filter(Boolean), tag, type: t,
               checked: 'checked' in e ? !!e.checked : e.getAttribute('aria-checked') === 'true' });
  }
  // custom clickables: the outermost element with a pointer cursor that isn't already listed (divs with click code)
  const listed = out.map((o) => o.box);
  const inside = (b, o) => b[0] >= o[0] - 2 && b[1] >= o[1] - 2 && b[2] <= o[2] + 2 && b[3] <= o[3] + 2;
  let n = 0;
  for (const e of document.body ? document.body.querySelectorAll('div,span,li,label,p,img,svg,i') : []) {
    if (n > 300 || e.closest('[data-scout-ignore]')) break;
    const cs = getComputedStyle(e);
    if (cs.cursor !== 'pointer' || (e.parentElement && getComputedStyle(e.parentElement).cursor === 'pointer')) continue;
    const r = e.getBoundingClientRect();
    if (r.width < 8 || r.height < 8 || r.bottom < 0 || r.top > vh || r.right < 0 || r.left > vw || r.width * r.height > 0.25 * vw * vh) continue;
    const b = [r.left, r.top, r.right, r.bottom].map(Math.round);
    if (listed.some((o) => inside(b, o) || inside(o, b)) || !vis(e) || !onTop(e, r)) continue;
    out.push({ kind: 'clickable', box: b, label: norm(e.innerText).slice(0, 80), alts: [], tag: e.tagName.toLowerCase(), type: '' });
    listed.push(b); n++;
  }
  return out;
}"""

SCROLL_JS = """(step) => {
  const panel = document.querySelector('[data-scout-scroller]');
  const winScrolls = document.documentElement.scrollHeight > innerHeight + 50;
  const el = winScrolls || !panel ? document.scrollingElement : panel;
  if (step === 'top') { el.scrollTo({top: 0, behavior: 'instant'}); return {done: false}; }
  const before = el.scrollTop, page = (winScrolls || !panel ? innerHeight : panel.clientHeight) * 0.8;
  el.scrollTo({top: before + page, behavior: 'instant'});
  return {done: el.scrollTop <= before + 2};
}"""


async def capture_page(page, out_dir, prefix, screens=4):
    """Saves up to `screens` viewport screenshots of the current page, each with its ground truth."""
    from scout.page import page_scout as scout_mod
    from scout.vision import visual_detect
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        await page.evaluate(scout_mod.JS["scroller"])
    except Exception:
        pass
    await page.evaluate(SCROLL_JS, "top")
    await page.wait_for_timeout(500)
    saved = 0
    for i in range(screens):
        png = out_dir / f"{prefix}{i:02d}.png"
        await page.screenshot(path=str(png))
        truth = await page.evaluate(TRUTH_JS)
        try:                                   # logos and pictures: detect() is told about them in live use
            sx, sy = await page.evaluate("() => [scrollX, scrollY]")
            images = [[b[0] - sx, b[1] - sy, b[2] - sx, b[3] - sy] for b in await page.evaluate(visual_detect.IMAGES_JS)]
        except Exception:
            images = []
        (out_dir / f"{prefix}{i:02d}.json").write_text(json.dumps({"url": page.url, "truth": truth, "images": images}, indent=1))
        saved += 1
        if (await page.evaluate(SCROLL_JS, "down"))["done"]:
            break
        await page.wait_for_timeout(600)
    await page.evaluate(SCROLL_JS, "top")
    return saved


async def capture(urls, name, screens):
    from scout.page import page_scout  # noqa: F401  (sets LD_LIBRARY_PATH for Chromium)
    from playwright.async_api import async_playwright
    out = BENCH / name
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={"width": 1280, "height": 800})
        for i, u in enumerate(urls):
            u = u if re.match(r"^[a-z]+:", u) else "file://" + str(Path(u).resolve())
            try:
                await pg.goto(u, wait_until="load", timeout=45000)
                await pg.wait_for_timeout(2500)
            except Exception as e:
                print(f"  skip {u}: {e}")
                continue
            n = await capture_page(pg, out, f"p{i:02d}_", screens)
            print(f"  {u}: {n} screen(s)")
        await b.close()


# ------------------------------------------------------------------ scoring

KINDS = ["text_field", "dropdown", "date_field", "checkbox", "radio", "button"]
# (detected, truth) pairs that count as the right kind: a date box is a text field; a button-looking shape over a link
# or custom clickable is fine. (A dropdown read as a plain text field is NOT counted right.)
COMPATIBLE = {("button", "link"), ("button", "clickable"), ("date_field", "text_field"), ("text_field", "date_field"),
              ("dropdown", "date_field")}


def _match(c, t):
    cx0, cy0, cx1, cy1 = c
    tx0, ty0, tx1, ty1 = t
    ix = max(0, min(cx1, tx1) - max(cx0, tx0))
    iy = max(0, min(cy1, ty1) - max(cy0, ty0))
    inter = ix * iy
    union = (cx1 - cx0) * (cy1 - cy0) + (tx1 - tx0) * (ty1 - ty0) - inter
    iou = inter / union if union else 0
    ccx, ccy = (cx0 + cx1) / 2, (cy0 + cy1) / 2
    centre_in = tx0 - 4 <= ccx <= tx1 + 4 and ty0 - 4 <= ccy <= ty1 + 4
    tcx, tcy = (tx0 + tx1) / 2, (ty0 + ty1) / 2
    truth_in = cx0 - 4 <= tcx <= cx1 + 4 and cy0 - 4 <= tcy <= cy1 + 4 and (tx1 - tx0) * (ty1 - ty0) < 0.5 * (cx1 - cx0) * (cy1 - cy0)
    return iou if iou >= 0.3 else (0.3 if centre_in else (0.25 if truth_in else 0))


def _tokens(s):
    return set(re.findall(r"[a-z0-9]+", (s or "").lower())) - {"the", "a", "an", "of", "or", "and", "to", "your"}


def label_ok(cand, truth):
    ct, tt = _tokens(cand), _tokens(truth)
    if not tt:
        return None                          # truth has no label: can't judge
    if not ct:
        return False
    return len(ct & tt) / len(tt) >= 0.5 or len(ct & tt) / len(ct) >= 0.8


def score(name=None, details=False):
    from scout.vision import ocr, visual_detect
    sets = [BENCH / name] if name else sorted(p for p in BENCH.iterdir() if p.is_dir())
    tot = defaultdict(Counter)
    per_set = {}
    t0 = time.time()
    for d in sets:
        sc = defaultdict(Counter)
        for js in sorted(j for j in d.glob("*.json") if not j.name.endswith(".ocr.json")):
            img = Image.open(js.with_suffix(".png"))
            W, H = img.size
            clipped = lambda t: t["box"][0] < -2 or t["box"][1] < -2 or t["box"][2] > W + 2 or t["box"][3] > H + 2
            # a control cut off at the screen edge is scored on the screen where it's whole
            truth = [t for t in json.loads(js.read_text())["truth"] if t["kind"] != "other" and not clipped(t)]
            fields = [t["box"] for t in truth if t["kind"] in ("text_field", "dropdown", "date_field")]
            def part_of_field(t):
                if t["kind"] not in ("button", "clickable", "link"):
                    return False
                b = t["box"]
                for f in fields:
                    if f == b:
                        continue
                    if b[0] >= f[0] - 2 and b[1] >= f[1] - 2 and b[2] <= f[2] + 2 and b[3] <= f[3] + 2:
                        return True
                    cy = (b[1] + b[3]) / 2          # a small ▼ / × / calendar button just past the input's right edge
                    if b[2] - b[0] <= 44 and b[3] - b[1] <= 44 and f[1] - 4 <= cy <= f[3] + 4 and f[0] <= b[0] <= f[2] + 48:
                        return True
                return False
            truth = [t for t in truth if not part_of_field(t)]      # a field's own ▼ / calendar / × button
            cache = js.with_suffix(".ocr.json")               # OCR is deterministic: read each screen once
            if cache.exists():
                lines = [(t, sc_, tuple(bx)) for t, sc_, bx in json.loads(cache.read_text())]
            else:
                lines = ocr.read_lines(img, min_score=0.5)
                cache.write_text(json.dumps([(t, float(sc_), [float(v) for v in bx]) for t, sc_, bx in lines]))
            images = [tuple(b) for b in json.loads(js.read_text()).get("images", [])]   # as live use passes them
            cands = visual_detect.detect(img, (), ocr_lines=lines, images=images)
            used_t = set()
            for c in cands:
                b = c["bbox"]
                cb = (b["x"], b["y"], b["x"] + b["width"], b["y"] + b["height"])
                best = max(((i, _match(cb, t["box"])) for i, t in enumerate(truth) if i not in used_t),
                           key=lambda x: x[1], default=(None, 0))
                if best[1] > 0:
                    i = best[0]
                    used_t.add(i)
                    t = truth[i]
                    sc["_precision"]["tp"] += 1
                    kind_ok = c["kind"] == t["kind"] or (c["kind"], t["kind"]) in COMPATIBLE
                    if t["kind"] in KINDS:                  # a link or custom clickable can look like anything
                        sc["_kind"]["ok" if kind_ok else "bad"] += 1
                    else:
                        kind_ok = True
                    cl = c["label"] or c["text"]
                    labs = [label_ok(cl, x) for x in [t["label"]] + t.get("alts", []) + ([c["text"]] if c["text"] and t["label"] and label_ok(c["text"], t["label"]) else [])]
                    lab = True if any(l is True for l in labs) else (False if any(l is False for l in labs) else None)
                    if lab is not None:
                        sc["_label"]["ok" if lab else "bad"] += 1
                    if details and (not kind_ok or lab is False):
                        print(f"  {js.stem}: {c['kind']:10} {c['label']!r:40} vs truth {t['kind']:10} {t['label']!r}")
                else:
                    sc["_precision"]["fp"] += 1
                    if details:
                        print(f"  {js.stem}: FALSE {c['kind']:10} {c['label'] or c['text']!r} at {cb}")
            for i, t in enumerate(truth):
                if t["kind"] in ("link", "clickable"):
                    continue                       # found or not, links and custom clickables aren't scored for recall
                sc[t["kind"]]["found" if i in used_t else "missed"] += 1
                if details and i not in used_t:
                    print(f"  {js.stem}: MISSED {t['kind']:10} {t['label']!r} at {t['box']}")
        per_set[d.name] = sc
        for k, v in sc.items():
            tot[k].update(v)
    print(f"\nscored {sum(len([j for j in d.glob('*.json') if not j.name.endswith('.ocr.json')]) for d in sets)} screens in {time.time() - t0:.1f}s\n")
    print(f"{'set':22} {'recall':>8} {'precision':>10} {'kind':>6} {'label':>6}")
    for n, sc in list(per_set.items()) + [("ALL", tot)]:
        found = sum(sc[k]["found"] for k in KINDS)
        truth_n = found + sum(sc[k]["missed"] for k in KINDS)
        p = sc["_precision"]
        pct = lambda a, b: f"{100 * a / b:5.1f}%" if b else "   - "
        print(f"{n:22} {pct(found, truth_n):>8} {pct(p['tp'], p['tp'] + p['fp']):>10} "
              f"{pct(sc['_kind']['ok'], sc['_kind']['ok'] + sc['_kind']['bad']):>6} "
              f"{pct(sc['_label']['ok'], sc['_label']['ok'] + sc['_label']['bad']):>6}")
    print("\nrecall by kind (ALL):  " + "  ".join(
        f"{k} {tot[k]['found']}/{tot[k]['found'] + tot[k]['missed']}" for k in KINDS if tot[k]['found'] + tot[k]['missed']))
    return tot


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("capture")
    c.add_argument("urls", nargs="+")
    c.add_argument("--name", default="web")
    c.add_argument("--screens", type=int, default=4)
    s = sub.add_parser("score")
    s.add_argument("--set")
    s.add_argument("--details", action="store_true")
    o = ap.parse_args()
    if o.cmd == "capture":
        asyncio.run(capture(o.urls, o.name, o.screens))
    else:
        score(o.set, o.details)


if __name__ == "__main__":
    main()

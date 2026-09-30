#!/usr/bin/env python3
"""Interaction scout (POC).

Opens one web page, finds every interactable element on it using generic browser
signals (no site-specific rules), then interacts with each element one at a time.
For every interaction it saves a before and after screenshot and a classified
record of what the element is and what happened, all in one page.json.

    python -m scout page https://example.com
    python -m scout page https://example.com --scout-only     # discover only, no clicking
    python -m scout page tests/fixtures/test_page.html        # local file
"""
import argparse
import asyncio
import datetime
import json
import os
import re
import sys
import time
from collections import Counter
from pathlib import Path
from urllib.parse import urlparse, urlunparse

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import async_playwright

from scout import paths
from scout.page import classify, imaging, llm_view, probe
from scout.vision import ocr, visual_detect

HERE = Path(__file__).resolve().parent

# Chromium needs libnss3/libnspr4. If they aren't installed system-wide (sudo playwright install-deps),
# use a user-level copy in ~/.cache/scout-libs (unpacked from the Ubuntu packages, no root needed).
_LOCAL_LIBS = Path.home() / ".cache/scout-libs/root/usr/lib/x86_64-linux-gnu"
if _LOCAL_LIBS.exists() and str(_LOCAL_LIBS) not in os.environ.get("LD_LIBRARY_PATH", ""):
    os.environ["LD_LIBRARY_PATH"] = f"{_LOCAL_LIBS}:{os.environ.get('LD_LIBRARY_PATH', '')}".rstrip(":")

JS = {name: (HERE / "js" / f"{name}.js").read_text(encoding="utf-8")
      for name in ("listeners", "discover", "state", "dismiss", "scroller")}

ELEMENT_STATE_JS = """el => {
  const t = (el.tagName === 'LABEL' && el.control) ? el.control : el;
  return {
    value: ('value' in t && t.type !== 'password') ? String(t.value).slice(0, 200) : null,
    checked: ('checked' in t) ? !!t.checked : el.getAttribute('aria-checked'),
    expanded: el.getAttribute('aria-expanded'),
    selected: el.getAttribute('aria-selected'),
    pressed: el.getAttribute('aria-pressed'),
    open: (el.tagName === 'SUMMARY' && el.parentElement) ? el.parentElement.open : null,
  };
}"""
SET_VALUE_JS = """(el, v) => {
  el.value = v;
  el.dispatchEvent(new Event('input', { bubbles: true }));
  el.dispatchEvent(new Event('change', { bubbles: true }));
}"""
HIT_TEST_JS = """el => {
  const r = el.getBoundingClientRect();
  let hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  while (hit && hit.shadowRoot && hit.shadowRoot.elementFromPoint) {
    const inner = hit.shadowRoot.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    if (!inner || inner === hit) break;
    hit = inner;
  }
  return !!hit && (hit === el || el.contains(hit));
}"""
BLUR_JS = "() => { const a = document.activeElement; if (a && a.blur) a.blur(); }"
SCROLL_TO_JS = """(y) => {
  const s = document.querySelector('[data-scout-scroller]');
  if (s) { s.scrollTop = y; return s.scrollTop; }
  window.scrollTo(0, y);
  return window.scrollY;
}"""
MAX_UNROLLED_PX = 30000
CLEAR_DISMISS_JS = "() => document.querySelectorAll('[data-scout-dismiss]').forEach(e => e.removeAttribute('data-scout-dismiss'))"

REVEAL_OUTCOMES = {"expand_collapse", "modal_open", "selection_change", "dom_change"}


def strip_fragment(url):
    return urlunparse(urlparse(url)._replace(fragment=""))


def same_origin(page_url, frame_url):
    f = urlparse(frame_url)
    if f.scheme in ("about", "data", "blob", ""):
        return True
    p = urlparse(page_url)
    return (p.scheme, p.netloc) == (f.scheme, f.netloc)


def short_error(err):
    lines = str(err).strip().splitlines()
    return lines[0][:300] if lines else type(err).__name__


def slug(url):
    host = urlparse(url).netloc or Path(urlparse(url).path).stem or "local"
    return re.sub(r"[^A-Za-z0-9.-]+", "_", host)[:60]


def normalise_url(raw):
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", raw) or raw.startswith(("about:", "data:")):
        return raw
    path = Path(raw).expanduser()
    if path.exists():
        return path.resolve().as_uri()
    return "https://" + raw


class Scout:
    def __init__(self, args):
        self.args = args
        self.url = normalise_url(args.url)
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
        self.run_dir = Path(args.out).resolve() / f"{stamp}_{slug(self.url)}"
        n = 2
        while True:                                        # two runs can start in the same second
            try:
                self.run_dir.mkdir(parents=True)
                break
            except FileExistsError:
                self.run_dir = Path(args.out).resolve() / f"{stamp}_{slug(self.url)}-{n}"
                n += 1
        self.shots = self.run_dir / "interactions"
        self.elements = []        # baseline elements, in page order
        self.revealed = []        # elements that appeared after an interaction
        self.runtime = {}         # element_id -> (frame, data-scout-tmp value)
        self.known = set()        # keys of every element seen so far
        self.dirty = False        # data-scout-tmp tags need refreshing
        self.events = None        # collects dialogs/downloads/new tabs during one action
        self.dismissed = []
        self.frames_info = []
        self.captured_at = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
        self.final_url = self.url
        self.title = ""
        self.baseline_state = {"hash": None, "modals": 0}
        self.hash_unstable = False
        self.noise_ratio = 0.0
        self.visual_threshold = 0.005
        self.scroller = None      # geometry of the inner scroll panel, when the window itself doesn't scroll
        self.prober = None        # set when --probe is on
        self.restore_check = None

    # ---------------------------------------------------------------- browser events

    async def _on_dialog(self, dialog):
        if self.events is not None:
            self.events["dialogs"].append({"type": dialog.type, "message": dialog.message[:300]})
        try:
            await dialog.dismiss()
        except PlaywrightError:
            pass

    async def _on_download(self, download):
        if self.events is not None:
            self.events["downloads"].append({"filename": download.suggested_filename, "url": download.url})
        try:
            await download.cancel()
        except PlaywrightError:
            pass

    def _on_page(self, new_page):
        if new_page is self.page:
            return
        if self.events is not None:
            self.events["pages"].append(new_page)
        else:
            asyncio.ensure_future(new_page.close())

    def _on_request(self, request):
        """Records non-GET requests to the site itself while a probe runs (autosave detection)."""
        if self.prober is None or request.method in ("GET", "HEAD", "OPTIONS"):
            return
        host, page_host = urlparse(request.url).netloc, urlparse(self.page.url).netloc
        site = ".".join(page_host.split(".")[-2:])
        if not (host == page_host or host.endswith("." + site)):
            return
        path = urlparse(request.url).path
        if "graphql" in path.lower():
            body = request.post_data or ""
            op = re.search(r'"operationName"\s*:\s*"([^"]+)"', body)
            if not re.search(r'(^|["\s{])mutation\b', body):
                return                                   # a GraphQL read, not a write
            path += f" ({op.group(1)})" if op else " (mutation)"
        self.prober.writes.append(f"{request.method} {path}")

    async def _setup_page(self):
        await self.context.add_init_script(JS["listeners"])
        self.page = await self.context.new_page()
        self.page.set_default_timeout(10_000)
        self.page.on("dialog", self._on_dialog)
        self.page.on("download", self._on_download)
        self.page.on("request", self._on_request)
        self.context.on("page", self._on_page)

    # ---------------------------------------------------------------- main flow

    async def run(self):
        self.shots.mkdir(parents=True, exist_ok=True)
        started = time.monotonic()
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=not self.args.headed)
            self.context = await browser.new_context(
                viewport={"width": self.args.width, "height": self.args.height},
                accept_downloads=True,
                ignore_https_errors=True,
            )
            await self._setup_page()
            try:
                await self._scout()
                if not self.args.scout_only:
                    await self._interact_all(started)
            except KeyboardInterrupt:
                print("\nInterrupted; writing what we have.")
            finally:
                self._finish(time.monotonic() - started)
                await browser.close()

    async def _scout(self):
        print(f"Loading {self.url}")
        await self._load(self.url, first=True)
        self.final_url = self.page.url
        self.baseline_url = strip_fragment(self.page.url)
        self.title = await self.page.title()

        # Measure how much the page changes on its own (carousels, ads, timers).
        self.baseline_state = await self._page_fingerprint()
        shot_a = await self.page.screenshot()
        await self.page.wait_for_timeout(1000)
        shot_b = await self.page.screenshot()
        again = await self._page_fingerprint()
        self.noise_ratio, _ = imaging.pixel_diff(shot_a, shot_b)
        self.hash_unstable = again["hash"] != self.baseline_state["hash"]
        self.visual_threshold = max(0.005, self.noise_ratio * 2 + 0.002)
        if self.hash_unstable or self.noise_ratio > 0.001:
            print(f"  page changes on its own (pixel noise {self.noise_ratio:.3%}); outcomes may be noisier")

        full_image = await self._full_page_image()
        full_image.save(self.run_dir / "full_page.png")

        cands, self.frames_info = await self._discover()
        for i, c in enumerate(cands, 1):
            el = self._make_element(f"e{i:03d}", c)
            self.elements.append(el)
            self.known.update(self._keys(c))
        for el in self.elements[self.args.max_elements:]:
            el["skip_reason"] = el["skip_reason"] or "max_elements"

        for el in self.elements:
            img = imaging.crop(full_image, el["bbox"])
            if img is not None:
                name = f"{el['element_id']}_crop.png"
                img.save(self.shots / name)
                el["crop"] = f"interactions/{name}"
        if self.args.ocr:
            self._ocr_labels(full_image)
        self.visual_found = []
        if self.args.visual:
            known = [(e["bbox"]["x"], e["bbox"]["y"], e["bbox"]["x"] + e["bbox"]["width"], e["bbox"]["y"] + e["bbox"]["height"])
                     for e in self.elements if e.get("bbox")]
            images = [] if self.scroller else await self.page.evaluate(visual_detect.IMAGES_JS)
            self.visual_found = [dict(c, candidate_id=f"v{i:02d}")
                                 for i, c in enumerate(visual_detect.detect(full_image, known, images=images), 1)]
            print(f"  visual pass (OpenCV shapes + OCR): {len(self.visual_found)} control(s) the page's code didn't reveal"
                  + (": " + ", ".join(f"{c['kind']} {c['label']!r}" for c in self.visual_found[:8]) if self.visual_found else ""))
        imaging.annotate(full_image, self.elements + [
            {"element_id": c["candidate_id"], "bbox": c["bbox"], "object_type": "visual"} for c in self.visual_found],
            self.run_dir / "full_page_annotated.png")

        counts = Counter(el["object_type"] for el in self.elements)
        print(f"  found {len(self.elements)} interactable elements: "
              + ", ".join(f"{k} {v}" for k, v in counts.most_common()))
        skipped = sum(1 for el in self.elements if el["skip_reason"])
        if skipped:
            print(f"  {skipped} will be skipped by guardrails (see skip_reason)")
        self._write()

    def _ocr_labels(self, full_image):
        """Reads labels off the screenshot where the page gives none (or only an id-like one)."""
        fixed = 0
        for el in self.elements:
            # Inside a text field the pixels are its value, not its name: those get a question instead.
            text_entry = el["tag"] in ("input", "textarea", "select") or el["object_type"] in probe.TEXT_ENTRY
            if not text_entry and ocr.is_weak_label(el["label"], el["label_source"]):
                text = ocr.read_text(imaging.crop(full_image, el["bbox"], pad=3))
                if text:
                    el["label_dom"] = el["label"]
                    el["label"], el["label_source"] = text[:120], "ocr"
                    fixed += 1
            if probe.is_field(el) and not (el.get("field") or {}).get("question"):
                q = ocr.question_above(full_image, el["bbox"])
                if q and len(re.findall(r"[A-Za-z]", q)) >= 3:
                    el["field"] = dict(el.get("field") or {}, question=q.rstrip(" *"), question_source="ocr",
                                       required=q.rstrip().endswith("*"))
                    fixed += 1
        if fixed:
            print(f"  OCR filled in {fixed} missing labels/questions")

    async def _interact_all(self, started):
        deadline = started + self.args.max_minutes * 60
        if self.args.probe or self.args.probe_only:
            self.prober = probe.Prober(self)
            if self.dirty:
                await self._remap()
                self.dirty = False
            self.prober.baseline = await self.prober.fields()
            self.baseline_by_eid = {eid: self.prober.baseline.get(tmp) for eid, (_, tmp) in self.runtime.items()
                                    if tmp in self.prober.baseline}
            if self.args.probe_only:
                for el in self.elements:
                    if not el["skip_reason"] and not probe.is_field(el):
                        el["skip_reason"] = "not_probed"
        todo = [el for el in self.elements if not el["skip_reason"]]
        print(f"Interacting with {len(todo)} elements")
        for n, el in enumerate(todo, 1):
            if time.monotonic() > deadline:
                el["skip_reason"] = "time_budget"
                continue
            if self.prober is not None:
                rec = await self._probe(el)
                el["interactions"].append(rec)
                label = ((el.get("field") or {}).get("question") or el["label"] or "").replace("\n", " ")[:45]
                extra = "" if not rec.get("restore_failed") else "  (restore incomplete!)"
                print(f"  [{n}/{len(todo)}] {el['element_id']} {el['object_type']:<12} probe  -> "
                      f"{rec['outcome']:<19} {label}{extra}")
                self._write()
                continue
            for i, (action, value) in enumerate(classify.actions_for(el, self.args.select_options), 1):
                if time.monotonic() > deadline:
                    break
                rec = await self._interact(el, i, action, value)
                el["interactions"].append(rec)
                label = (el["label"] or "").replace("\n", " ")[:50]
                print(f"  [{n}/{len(todo)}] {el['element_id']} {el['object_type']:<12} {action:<6} -> "
                      f"{rec['outcome']:<16} {label}")
                self._write()
                await self.page.wait_for_timeout(self.args.delay_ms)
        if time.monotonic() > deadline:
            print(f"  stopped at the {self.args.max_minutes} min time budget")
        if self.prober is not None:
            await self._verify_restore()

    async def _probe(self, el):
        """Behaviour probe of one form control, then put every field back as it was."""
        eid = el["element_id"]
        stem = f"{eid}_probe"
        t0 = time.monotonic()
        rec = {"interaction_id": f"{eid}_p1", "action": "probe", "input_value": None, "outcome": None,
               "outcome_detail": {}, "reset_method": "restore", "duration_ms": None, "error": None}
        loc = await self._locate(eid)
        if loc is None:
            rec.update(outcome="stale", error="element could not be found")
            return rec
        try:
            await loc.scroll_into_view_if_needed(timeout=3000)
        except PlaywrightError:
            pass
        await self.page.wait_for_timeout(200)
        url_before = strip_fragment(self.page.url)
        already_different = set(probe._diff(self.prober.baseline, await self.prober.fields()))
        try:
            result = await self.prober.probe(el, loc, stem)
        except PlaywrightError as e:
            result = {"kind": "error", "evidence": {}, "frames": [], "_last_png": None, "saves": []}
            rec["error"] = short_error(e)
        last_png = result.pop("_last_png", None)
        navigated = result.pop("_navigated", False)
        hover_items, hover_png = result.pop("_hover_items", []), result.pop("_hover_png", None)
        if hover_items:
            result["reveals_on_hover"] = self._record_hover_items(el, hover_items, hover_png)
        if navigated or strip_fragment(self.page.url) != url_before:
            rec["outcome_detail"]["destination_url"] = self.page.url
            rec["reset_method"] = await self._reset("navigation")
            await self._rebase_baseline()
        elif last_png:
            result["reveals"] = await self._reveal(el, last_png, keep_tags=True)
        tmp_to_el = {tmp: self._el_by_id(e) for e, (_, tmp) in self.runtime.items()}
        remaining = {t: f for t, f in (await self.prober.restore(tmp_to_el)).items() if t not in already_different}
        if not remaining and result.get("saves"):
            # The page saved something: confirm on the server (reload), and restore again if needed.
            server_diffs = await self._server_diffs()
            if server_diffs:
                tmp_to_el = {tmp: self._el_by_id(e) for e, (_, tmp) in self.runtime.items()}
                remaining = await self.prober.restore(tmp_to_el)
                server_diffs = await self._server_diffs() if not remaining else server_diffs
            result["server_verified"] = not server_diffs
            if server_diffs:
                remaining = {d["element_id"]: [d["field"]] for d in server_diffs}
        # Fields are back; now the page itself (selected tab, open menus/sections): reload if it still differs.
        if not navigated:
            method = await self._reset("dom_change")
            if method == "reload":
                rec["reset_method"] = "restore+reload"
                await self._rebase_baseline()
        result["restored"] = not remaining
        if remaining:
            result["not_restored"] = {self._eid_for_tmp(t): f for t, f in remaining.items()}
            rec["restore_failed"] = True
        result["summary"] = probe.summarise(el, result)
        el["behavior"] = result
        rec.update(outcome=result["kind"], outcome_detail=dict(rec["outcome_detail"], **result.get("evidence", {})))
        rec["duration_ms"] = int((time.monotonic() - t0) * 1000)
        return rec

    def _record_hover_items(self, el, items, hover_png):
        """Menu items that appeared while hovering el become their own (not interacted) element records."""
        shot = imaging.load(hover_png) if hover_png else None
        ids = []
        for n, item in enumerate(items[: self.args.max_revealed], 1):
            rid = f"{el['element_id']}_h{n:02d}"
            vb = item["box"]
            ox, oy = item.get("page_offset") or [0, 0]
            obj = "link" if item.get("href") else ("menu_item" if item.get("role") in ("menuitem", "option") else "clickable")
            rec = {
                "element_id": rid, "object_type": obj, "label": item["text"][:120],
                "label_source": item.get("text_source", "text"), "tag": item.get("tag"), "type": None,
                "role": item.get("role"), "detected_by": ["appeared_on_hover"], "frame_url": None,
                "in_shadow_dom": False, "in_scroll_panel": False, "revealed_by": el["element_id"],
                "reveal_trigger": "hover", "context": {"landmark": "menu", "form_id": None}, "field": None,
                "href": item.get("href"), "bbox": {"x": vb["x"] + ox, "y": vb["y"] + oy, "width": vb["width"], "height": vb["height"]},
                "state": None, "options": None, "selectors": None, "crop": None, "skip_reason": None, "interactions": [],
            }
            if shot is not None:
                img = imaging.crop(shot, vb, pad=2)
                if img is not None:
                    img.save(self.shots / f"{rid}_crop.png")
                    rec["crop"] = f"interactions/{rid}_crop.png"
            self.revealed.append(rec)
            ids.append(rid)
        return ids

    async def _rebase_baseline(self):
        """After a reload the tags change: rebuild the tmp-keyed baseline from the element-keyed one."""
        if self.dirty:
            await self._remap()
            self.dirty = False
        self.prober.baseline = {tmp: self.baseline_by_eid[eid] for eid, (_, tmp) in self.runtime.items()
                                if eid in self.baseline_by_eid and self.baseline_by_eid[eid] is not None}

    async def _server_diffs(self):
        """Reloads the page and lists fields whose value differs from the original."""
        await self._load(self.baseline_url)
        self.dirty = True
        await self._rebase_baseline()
        now = await self.prober.fields()
        diffs = []
        for eid, before in self.baseline_by_eid.items():
            entry = self.runtime.get(eid)
            after = now.get(entry[1]) if entry else None
            if before is None or after is None:
                continue
            for f in ("value", "checked", "pressed"):
                if before.get(f) != after.get(f):
                    el = self._el_by_id(eid)
                    diffs.append({"element_id": eid, "question": ((el or {}).get("field") or {}).get("question"),
                                  "field": f, "before": before.get(f), "after": after.get(f)})
        return diffs

    def _el_by_id(self, eid):
        return next((e for e in self.elements if e["element_id"] == eid), None)

    def _eid_for_tmp(self, tmp):
        return next((eid for eid, (_, t) in self.runtime.items() if t == tmp), tmp)

    async def _verify_restore(self):
        """Reloads the page and checks every field still has its original value."""
        print("Verifying: reloading the page and comparing every field to its original value")
        diffs = await self._server_diffs()
        self.restore_check = {"reloaded": True, "fields_checked": len(self.baseline_by_eid),
                              "all_restored": not diffs, "differences": diffs}
        if diffs:
            print(f"  WARNING: {len(diffs)} field(s) differ from the original after reload:")
            for d in diffs:
                print(f"    {d['element_id']} {d['question']}: {d['before']!r} -> {d['after']!r}")
        else:
            print(f"  all {len(self.baseline_by_eid)} fields match their original values")

    # ---------------------------------------------------------------- loading

    async def _load(self, url, first=False):
        try:
            await self.page.goto(url, wait_until="domcontentloaded", timeout=self.args.load_timeout * 1000)
        except PlaywrightError as e:
            if first:
                raise
            print(f"  warning: reload failed: {short_error(e)}")
        await self._settle(self.args.load_settle_ms)
        await self._dismiss_overlays(record=first)
        await self._scroll_through()
        await self.page.wait_for_timeout(300)

    async def _settle(self, ms):
        try:
            await self.page.wait_for_load_state("networkidle", timeout=ms)
        except PlaywrightError:
            pass
        await self.page.wait_for_timeout(250)

    async def _dismiss_overlays(self, record):
        for _ in range(3):
            clicked = False
            for frame in self.page.frames:
                try:
                    text = await frame.evaluate(JS["dismiss"])
                except PlaywrightError:
                    continue
                if not text:
                    continue
                try:
                    await frame.locator('[data-scout-dismiss="1"]').first.click(timeout=3000)
                    clicked = True
                    if record:
                        self.dismissed.append({"text": text, "frame_url": frame.url})
                        print(f"  dismissed overlay: '{text}'")
                except PlaywrightError:
                    pass
                try:
                    await frame.evaluate(CLEAR_DISMISS_JS)
                except PlaywrightError:
                    pass
                await self.page.wait_for_timeout(700)
                break
            if not clicked:
                return

    async def _scroll_through(self):
        """Scrolls to the bottom to trigger lazy-loaded content (the window, or the app's scroll panel)."""
        try:
            self.scroller = await self.page.evaluate(JS["scroller"])
        except PlaywrightError:
            self.scroller = None
        if self.scroller and not getattr(self, "_announced_scroller", False):
            sc = self.scroller
            print(f"  page scrolls an inner panel (<{sc['tag']}{'#' + sc['id'] if sc['id'] else ''}>, "
                  f"{sc['scrollHeight']}px of content in a {sc['clientHeight']}px window)")
            self._announced_scroller = True
        for _ in range(self.args.max_scrolls):
            try:
                if self.scroller:
                    at_bottom = await self.page.evaluate("""() => {
                        const s = document.querySelector('[data-scout-scroller]');
                        if (!s) return true;
                        s.scrollTop += s.clientHeight;
                        return false; }""")
                    await self.page.wait_for_timeout(250)
                    at_bottom = at_bottom or await self.page.evaluate("""() => {
                        const s = document.querySelector('[data-scout-scroller]');
                        return !s || s.scrollTop + s.clientHeight >= s.scrollHeight - 2; }""")
                else:
                    await self.page.evaluate("window.scrollBy(0, window.innerHeight)")
                    await self.page.wait_for_timeout(250)
                    at_bottom = await self.page.evaluate(
                        "window.scrollY + window.innerHeight >= document.documentElement.scrollHeight - 2")
            except PlaywrightError:
                return
            if at_bottom:
                break
        await self._scroll_top()

    async def _scroll_top(self):
        try:
            await self.page.evaluate("window.scrollTo(0, 0)")
            await self.page.evaluate(SCROLL_TO_JS, 0)
        except PlaywrightError:
            pass

    async def _scroller_info(self):
        # Re-detect every time: SPAs re-render the panel (e.g. after going back), dropping our tag.
        try:
            info = await self.page.evaluate(JS["scroller"])
        except PlaywrightError:
            return None
        if info:
            info["extra"] = max(0, min(info["scrollHeight"] - info["clientHeight"], MAX_UNROLLED_PX))
        return info

    def _scroll_positions(self, info):
        step = max(100, int(info["clientHeight"] * 0.85))
        positions = list(range(0, info["extra"] + 1, step))
        if positions[-1] != info["extra"]:
            positions.append(info["extra"])
        return positions

    async def _full_page_image(self):
        """Full-page screenshot. With a scroll panel, stitches the panel's content into one tall image."""
        info = await self._scroller_info()
        if not info or info["extra"] <= 0:
            return imaging.load(await self.page.screenshot(full_page=True))
        vw, vh = self.args.width, self.args.height
        top, bottom, left, right, extra = info["top"], info["bottom"], info["left"], info["right"], info["extra"]
        await self.page.evaluate(SCROLL_TO_JS, 0)
        await self.page.wait_for_timeout(200)
        base = imaging.load(await self.page.screenshot())
        canvas = imaging.Image.new("RGB", (vw, vh + extra), (255, 255, 255))
        canvas.paste(base.crop((0, 0, vw, bottom)), (0, 0))                     # above and beside the panel
        canvas.paste(base.crop((0, bottom, vw, vh)), (0, bottom + extra))       # below the panel
        for y in self._scroll_positions(info):
            actual = await self.page.evaluate(SCROLL_TO_JS, y)
            await self.page.wait_for_timeout(200)
            shot = imaging.load(await self.page.screenshot())
            canvas.paste(shot.crop((left, top, right, bottom)), (left, top + int(actual)))
        await self._scroll_top()
        return canvas

    # ---------------------------------------------------------------- discovery

    async def _discover(self, keep_tags=False):
        found, frames_info = [], []
        main = self.page.main_frame
        scroll = await self.page.evaluate("[window.scrollX, window.scrollY]")
        for frame in self.page.frames:
            if frame.is_detached():
                continue
            is_main = frame == main
            info = {"url": frame.url, "name": frame.name or None, "main": is_main, "scanned": False}
            frames_info.append(info)
            offset = (0, 0)
            if not is_main:
                if not same_origin(self.page.url, frame.url):
                    info["reason"] = "cross_origin"
                    continue
                try:
                    box = await (await frame.frame_element()).bounding_box()
                except PlaywrightError as e:
                    info["reason"] = short_error(e)
                    continue
                if not box or box["width"] < 2 or box["height"] < 2:
                    info["reason"] = "hidden"
                    continue
                offset = (box["x"] + scroll[0], box["y"] + scroll[1])
            try:
                self._pass_seq = getattr(self, "_pass_seq", 0) + 1
                tag_prefix = f"k{self._pass_seq}" if keep_tags else ""
                if is_main:
                    res = await self._discover_main(frame, keep_tags, tag_prefix)
                else:
                    res = await frame.evaluate(JS["discover"], {"maxNodes": 40000, "keepTags": keep_tags, "prefix": tag_prefix})
            except PlaywrightError as e:
                info["reason"] = short_error(e)
                continue
            info.update(scanned=True, nodes=res["scanned"], found=len(res["elements"]), truncated=res["truncated"])
            fsx, fsy = res["scroll"]
            for c in res["elements"]:
                c["frame"] = frame
                c["frame_url"] = None if is_main else frame.url
                if not is_main:
                    c["bbox"]["x"] = round(c["bbox"]["x"] - fsx + offset[0])
                    c["bbox"]["y"] = round(c["bbox"]["y"] - fsy + offset[1])
                found.append(c)
        return found, frames_info

    async def _discover_main(self, frame, keep_tags=False, tag_prefix=""):
        """Discovers the main frame; with a scroll panel, one pass per scroll position, merged."""
        info = await self._scroller_info()
        if not info or info["extra"] <= 0:
            return await frame.evaluate(JS["discover"], {"maxNodes": 40000, "keepTags": keep_tags, "prefix": tag_prefix})
        merged, order, scanned, truncated = {}, [], 0, False
        for i, y in enumerate(self._scroll_positions(info)):
            await frame.evaluate(SCROLL_TO_JS, y)
            await self.page.wait_for_timeout(200)
            res = await frame.evaluate(JS["discover"], {
                "maxNodes": 40000, "scroller": True, "keepTags": keep_tags or i > 0,
                "prefix": f"{tag_prefix}p{i}", "extra": info["extra"]})
            scanned, truncated = max(scanned, res["scanned"]), truncated or res["truncated"]
            for c in res["elements"]:
                if c["tmp"] not in merged:
                    merged[c["tmp"]] = c
                    order.append(c["tmp"])
        await self._scroll_top()
        elements = sorted((merged[t] for t in order), key=lambda c: (c["bbox"]["y"], c["bbox"]["x"]))
        return {"elements": elements, "scanned": scanned, "truncated": truncated, "scroll": [0, 0]}

    @staticmethod
    def _keys(c):
        b = c["bbox"]
        return {("path", c["frame_url"], c["css_path"]),
                ("sig", c["frame_url"], c["tag"], c["label"], b["x"] // 10, b["y"] // 10)}

    def _make_element(self, eid, c, revealed_by=None):
        el = {
            "element_id": eid,
            "object_type": classify.object_type(c),
            "label": c["label"] or None,
            "label_source": c["label_source"],
            "tag": c["tag"],
            "type": c["type"],
            "role": c["role"],
            "detected_by": c["signals"],
            "frame_url": c["frame_url"],
            "in_shadow_dom": c["in_shadow_dom"],
            "in_scroll_panel": c.get("in_scroll_panel", False),
            "revealed_by": revealed_by,
            "context": {"landmark": c["landmark"], "form_id": (c["form"] or {}).get("id")},
            "field": c.get("field"),
            "href": c["attrs"]["href"],
            "bbox": c["bbox"],
            "state": c["state"],
            "options": c["options"],
            "selectors": None,
            "crop": None,
            "skip_reason": None,
            "interactions": [],
            "_raw": c,
        }
        el["selectors"] = classify.selectors_for(el)
        el["skip_reason"] = classify.skip_reason(el, self.args.allow_submit, self.args.allow_destructive,
                                                 classify.deny_pattern(self.args.deny))
        self.runtime[eid] = (c["frame"], c["tmp"])
        return el

    async def _remap(self):
        """Re-tags the page after a reload and matches each element to its new tag."""
        cands, _ = await self._discover()
        by_path, by_label = {}, {}
        for c in cands:
            by_path.setdefault((c["frame_url"], c["css_path"]), []).append(c)
            by_label.setdefault((c["frame_url"], c["tag"], c["label"]), []).append(c)
        used, runtime = set(), {}
        for el in self.elements:
            raw = el["_raw"]
            match = next((c for c in by_path.get((el["frame_url"], raw["css_path"]), [])
                          if c["tag"] == raw["tag"] and id(c) not in used), None)
            if match is None and raw["label"]:
                options = [c for c in by_label.get((el["frame_url"], raw["tag"], raw["label"]), []) if id(c) not in used]
                if options:
                    match = min(options, key=lambda c: abs(c["bbox"]["y"] - raw["bbox"]["y"]) + abs(c["bbox"]["x"] - raw["bbox"]["x"]))
            if match is not None:
                used.add(id(match))
                runtime[el["element_id"]] = (match["frame"], match["tmp"])
        self.runtime = runtime
        return cands

    async def _locate(self, eid):
        for attempt in range(2):
            if self.dirty or attempt == 1:
                await self._remap()
                self.dirty = False
            entry = self.runtime.get(eid)
            if not entry or entry[0].is_detached():
                continue
            frame, tmp = entry
            loc = frame.locator(f'[data-scout-tmp="{tmp}"]')
            try:
                if await loc.count() == 1:
                    return loc
            except PlaywrightError:
                pass
        return None

    # ---------------------------------------------------------------- interaction

    async def _state(self, frame=None):
        try:
            state = await self.page.evaluate(JS["state"])
        except PlaywrightError:
            state = {"url": self.page.url, "title": "", "hash": "unavailable", "modals": 0}
        if frame is not None and frame != self.page.main_frame and not frame.is_detached():
            try:
                sub = await frame.evaluate(JS["state"])
                state = dict(state, hash=f"{state['hash']}:{sub['hash']}", modals=state["modals"] + sub["modals"])
            except PlaywrightError:
                pass
        return state

    async def _page_fingerprint(self):
        """Main-frame state plus the hash of every same-origin child frame; used to verify resets."""
        state = await self._state()
        hashes = [state["hash"]]
        for frame in self.page.frames:
            if frame == self.page.main_frame or frame.is_detached() or not same_origin(self.page.url, frame.url):
                continue
            try:
                hashes.append((await frame.evaluate(JS["state"]))["hash"])
            except PlaywrightError:
                hashes.append("unavailable")
        return {"hash": "|".join(hashes), "modals": state["modals"]}

    async def _element_state(self, loc):
        try:
            return await loc.evaluate(ELEMENT_STATE_JS, timeout=2000)
        except PlaywrightError:
            return None

    async def _perform(self, el, loc, action, value):
        """Performs the action. Returns a note when it had to deviate from a plain Playwright call."""
        t = self.args.action_timeout_ms
        if action == "click":
            # Playwright treats anything inside an aria-disabled ancestor as disabled, but the browser
            # still delivers real clicks to it. If the element itself receives the pointer, click it.
            if not el["state"]["disabled"] and not await loc.is_enabled() and await loc.evaluate(HIT_TEST_JS):
                await loc.click(timeout=t, force=True)
                return "forced_click: Playwright considered it disabled (aria-disabled ancestor) but it receives clicks"
            await loc.click(timeout=t)
        elif action == "type":
            try:
                await loc.fill(value, timeout=t)
            except PlaywrightError:
                await loc.click(timeout=t)
                await self.page.keyboard.type(value)
        elif action == "select":
            await loc.select_option(index=value, timeout=t)
        elif action == "set":
            if el["tag"] == "input":
                try:
                    await loc.fill(value, timeout=t)
                except PlaywrightError:
                    await loc.evaluate(SET_VALUE_JS, value)
            else:
                await loc.focus(timeout=t)
                for _ in range(5):
                    await self.page.keyboard.press("ArrowRight")
        elif action == "fill":
            try:
                await loc.fill(value, timeout=t)
            except PlaywrightError:
                await loc.evaluate(SET_VALUE_JS, value)
        elif action == "focus":
            await loc.focus(timeout=t)
        elif action == "hover":
            await loc.hover(timeout=t)
        else:
            raise ValueError(f"unknown action {action}")

    def _outcome(self, before, after, el_before, el_after, events, ratio, error, navigated, local_ratio=None):
        if navigated:
            return "navigation"
        if events["pages"]:
            return "new_tab"
        if events["downloads"]:
            return "download"
        if events["dialogs"]:
            return "dialog"
        if after["modals"] > before["modals"]:
            return "modal_open"
        if el_before and el_after:
            if el_before["expanded"] != el_after["expanded"] or el_before["open"] != el_after["open"]:
                return "expand_collapse"
        if before["url"] != after["url"]:
            return "in_page_anchor"
        if el_before and el_after:
            if el_before["selected"] != el_after["selected"]:
                return "selection_change"
            if (el_before["value"] != el_after["value"] or el_before["checked"] != el_after["checked"]
                    or el_before["pressed"] != el_after["pressed"]):
                return "value_change"
        if error:
            return "error"
        if after["hash"] != before["hash"]:
            return "dom_change"
        if ratio > self.visual_threshold or (local_ratio or 0) > 0.1:
            return "visual_change"
        return "no_change"

    async def _interact(self, el, i, action, value):
        eid = el["element_id"]
        iid = f"{eid}_i{i}"
        stem = f"{iid}_{action}"
        shown_value = value
        if action == "select":
            opt = next((o for o in el["options"] or [] if o["index"] == value), None)
            shown_value = opt["text"] if opt else value
        rec = {"interaction_id": iid, "action": action, "input_value": shown_value,
               "before": None, "before_marked": None, "after": None,
               "outcome": None, "outcome_detail": {}, "reset_method": None, "duration_ms": None, "error": None}
        t0 = time.monotonic()

        loc = await self._locate(eid)
        if loc is None:
            rec.update(outcome="stale", error="element could not be found again after resetting the page")
            rec["reset_method"] = await self._reset("stale")
            rec["duration_ms"] = int((time.monotonic() - t0) * 1000)
            return rec
        frame = self.runtime[eid][0]

        try:
            await loc.scroll_into_view_if_needed(timeout=3000)
        except PlaywrightError:
            pass
        await self.page.wait_for_timeout(150)
        try:
            box = await loc.bounding_box(timeout=2000)
        except PlaywrightError:
            box = None
        before_png = await self.page.screenshot()
        (self.shots / f"{stem}_before.png").write_bytes(before_png)
        rec["before"] = f"interactions/{stem}_before.png"
        if box:
            rec["element_viewport_bbox"] = {k: round(v) for k, v in box.items()}
            if self.args.mark:
                imaging.mark(before_png, rec["element_viewport_bbox"], self.shots / f"{stem}_before_marked.png")
                rec["before_marked"] = f"interactions/{stem}_before_marked.png"
        before = await self._state(frame)
        el_before = await self._element_state(loc)

        self.events = {"dialogs": [], "downloads": [], "pages": []}
        error = None
        note = None
        try:
            note = await self._perform(el, loc, action, value)
        except PlaywrightError as e:
            error = short_error(e)
        except ValueError as e:
            error = str(e)
        await self._settle(self.args.settle_ms)

        navigated = strip_fragment(self.page.url) != strip_fragment(before["url"])
        after_png = await self.page.screenshot()
        (self.shots / f"{stem}_after.png").write_bytes(after_png)
        rec["after"] = f"interactions/{stem}_after.png"
        after = await self._state(None if navigated else frame)
        el_after = None if navigated else await self._element_state(loc)
        ratio, region = imaging.pixel_diff(before_png, after_png)
        local_ratio = None
        if box and not navigated:
            local_ratio = imaging.region_diff(before_png, after_png, rec["element_viewport_bbox"])
        events = self.events

        outcome = self._outcome(before, after, el_before, el_after, events, ratio, error, navigated, local_ratio)
        detail = {"pixel_diff_ratio": ratio, "element_pixel_diff_ratio": local_ratio, "changed_region": region,
                  "dom_hash_changed": after["hash"] != before["hash"]}
        if el_before and el_after:
            changed = {k: [el_before[k], el_after[k]] for k in el_before if el_before[k] != el_after.get(k)}
            if changed:
                detail["element_state_change"] = changed
        if outcome == "dom_change" and self.hash_unstable:
            detail["confidence"] = "low"
        if note:
            detail["note"] = note

        if navigated:
            detail["destination_url"] = self.page.url
            try:
                detail["destination_title"] = await self.page.title()
                dest = await self.page.screenshot(full_page=True, timeout=15_000)
                (self.shots / f"{stem}_destination.png").write_bytes(dest)
                detail["destination_screenshot"] = f"interactions/{stem}_destination.png"
            except PlaywrightError as e:
                detail["destination_error"] = short_error(e)
        for n, new_page in enumerate(events["pages"], 1):
            tab = {"url": new_page.url}
            try:
                await new_page.wait_for_load_state("domcontentloaded", timeout=10_000)
                await new_page.wait_for_timeout(500)
                tab["url"] = new_page.url
                tab["title"] = await new_page.title()
                shot = await new_page.screenshot()
                (self.shots / f"{stem}_tab{n}.png").write_bytes(shot)
                tab["screenshot"] = f"interactions/{stem}_tab{n}.png"
            except PlaywrightError as e:
                tab["error"] = short_error(e)
            detail.setdefault("new_tabs", []).append(tab)
        if outcome == "new_tab" and detail.get("new_tabs"):
            detail["destination_url"] = detail["new_tabs"][0]["url"]
        if events["downloads"]:
            detail["downloads"] = events["downloads"]
        if events["dialogs"]:
            detail["dialogs"] = events["dialogs"]
            detail["dialog_message"] = events["dialogs"][0]["message"]
        self.events = None

        if outcome in REVEAL_OUTCOMES and not (outcome == "dom_change" and self.hash_unstable):
            revealed = await self._reveal(el, after_png)
            if revealed:
                detail["revealed_elements"] = revealed

        rec.update(outcome=outcome, outcome_detail=detail, error=error)
        rec["reset_method"] = await self._reset(outcome)
        rec["duration_ms"] = int((time.monotonic() - t0) * 1000)
        return rec

    async def _reveal(self, el, after_png, keep_tags=False):
        """Records elements that became visible because of this interaction (not interacted with)."""
        cands, _ = await self._discover(keep_tags=keep_tags)
        if not keep_tags:
            self.dirty = True
        fresh = [c for c in cands if not (self._keys(c) & self.known)][: self.args.max_revealed]
        if not fresh:
            return []
        ids = []
        for c in fresh:
            rid = f"{el['element_id']}_r{len(ids) + 1:02d}"
            rel = self._make_element(rid, c, revealed_by=el["element_id"])
            try:
                await c["frame"].locator(f'[data-scout-tmp="{c["tmp"]}"]').screenshot(
                    path=str(self.shots / f"{rid}_crop.png"), timeout=2000)
                rel["crop"] = f"interactions/{rid}_crop.png"
            except PlaywrightError:
                pass
            self.revealed.append(rel)
            self.known.update(self._keys(c))
            ids.append(rid)
        return ids

    async def _reset(self, outcome):
        """Returns the page to its baseline state; reports how."""
        for p in list(self.context.pages):
            if p is not self.page:
                try:
                    await p.close()
                except PlaywrightError:
                    pass

        if strip_fragment(self.page.url) != self.baseline_url:
            self.dirty = True
            try:
                await self.page.go_back(wait_until="domcontentloaded", timeout=self.args.load_timeout * 1000)
                await self._settle(2000)
            except PlaywrightError:
                pass
            if strip_fragment(self.page.url) == self.baseline_url:
                await self._scroll_through()
                state = await self._page_fingerprint()
                if state["hash"] == self.baseline_state["hash"] or self.hash_unstable:
                    return "go_back"
            await self._load(self.baseline_url)
            return "reload"

        method = "none"
        if outcome == "modal_open":
            await self.page.keyboard.press("Escape")
            await self._settle(500)
            method = "escape"
        if outcome == "in_page_anchor":
            await self.page.evaluate("u => history.replaceState(null, '', u)", self.page.url.split("#")[0])
            method = "scroll_reset"
        try:
            await self.page.mouse.move(0, 0)
            await self.page.evaluate(BLUR_JS)
        except PlaywrightError:
            pass
        await self._scroll_top()

        state = await self._page_fingerprint()
        if state["hash"] == self.baseline_state["hash"] and state["modals"] == self.baseline_state["modals"]:
            return method
        if self.hash_unstable and outcome in ("no_change", "visual_change", "dialog", "error", "stale",
                                              "download", "new_tab", "in_page_anchor"):
            return method
        await self._load(self.baseline_url)
        self.dirty = True
        return "reload"

    # ---------------------------------------------------------------- output

    def _page_record(self, elapsed=None):
        def clean(el):
            return {k: v for k, v in el.items() if not k.startswith("_")}


        interactions = [it for el in self.elements + self.revealed for it in el["interactions"]]
        return {
            "tool": "scout-poc",
            "version": "0.1",
            "mode": "scout_only" if self.args.scout_only else "interact",
            "url": self.url,
            "final_url": self.final_url,
            "title": self.title,
            "captured_at": self.captured_at,
            "elapsed_s": round(elapsed, 1) if elapsed is not None else None,
            "viewport": {"width": self.args.width, "height": self.args.height},
            "full_page_screenshot": "full_page.png",
            "annotated_screenshot": "full_page_annotated.png",
            "dom_hash": self.baseline_state["hash"],
            "page_dynamic": self.hash_unstable,
            "baseline_pixel_noise": self.noise_ratio,
            "dismissed_overlays": self.dismissed,
            "scroll_panel": self.scroller,
            "restore_check": self.restore_check,
            "frames": self.frames_info,
            "deny_keywords": [w.strip() for w in self.args.deny.split(",") if w.strip()],
            "summary": {
                "elements": len(self.elements),
                "revealed": len(self.revealed),
                "interactions": len(interactions),
                "skipped": sum(1 for el in self.elements if el["skip_reason"]),
                "errors": sum(1 for it in interactions if it["outcome"] in ("error", "stale")),
                "by_type": dict(Counter(el["object_type"] for el in self.elements).most_common()),
                "by_outcome": dict(Counter(it["outcome"] for it in interactions).most_common()),
            },
            "elements": [clean(el) for el in self.elements + self.revealed],
            "visual_candidates": getattr(self, "visual_found", []),
            "skipped": [{"element_id": el["element_id"], "object_type": el["object_type"],
                         "label": el["label"], "reason": el["skip_reason"]}
                        for el in self.elements if el["skip_reason"]],
        }

    def _write(self, elapsed=None):
        page = self._page_record(elapsed)
        tmp = self.run_dir / "page.json.tmp"
        tmp.write_text(json.dumps(page, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.run_dir / "page.json")
        return page

    def _finish(self, elapsed):
        if not self.run_dir.exists():
            return
        page = self._write(elapsed)
        imaging.write_report(self.run_dir, page)
        (self.run_dir / "page.md").write_text(llm_view.render(page), encoding="utf-8")
        s = page["summary"]
        print(f"\nDone in {elapsed:.0f}s: {s['elements']} elements, {s['interactions']} interactions, "
              f"{s['skipped']} skipped, {s['errors']} errors, {s['revealed']} revealed")
        if s["by_outcome"]:
            print("  outcomes: " + ", ".join(f"{k} {v}" for k, v in s["by_outcome"].items()))
        print(f"  page.json : {self.run_dir / 'page.json'}")
        print(f"  report    : {self.run_dir / 'report.html'}")
        print(f"  LLM view  : {self.run_dir / 'page.md'}")


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="Scout one web page for interactable elements and record what each one does.")
    ap.add_argument("url", help="URL to scout (or a local .html file path)")
    ap.add_argument("--out", default=str(paths.RUNS), help="output folder (default: output/runs)")
    ap.add_argument("--scout-only", action="store_true", help="discover and classify elements, but don't interact")
    ap.add_argument("--headed", action="store_true", help="show the browser window")
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=800)
    ap.add_argument("--max-elements", type=int, default=150, help="interact with at most this many elements")
    ap.add_argument("--max-minutes", type=float, default=20, help="time budget for the whole run")
    ap.add_argument("--select-options", type=int, default=3, help="options to try per <select>")
    ap.add_argument("--max-revealed", type=int, default=30, help="revealed elements to record per interaction")
    ap.add_argument("--delay-ms", type=int, default=300, help="pause between interactions")
    ap.add_argument("--settle-ms", type=int, default=1500, help="max wait for the page to settle after an action")
    ap.add_argument("--load-settle-ms", type=int, default=5000, help="max wait for network idle after loading")
    ap.add_argument("--load-timeout", type=int, default=30, help="page load timeout in seconds")
    ap.add_argument("--action-timeout-ms", type=int, default=5000)
    ap.add_argument("--max-scrolls", type=int, default=15, help="scroll steps used to trigger lazy loading")
    ap.add_argument("--allow-submit", action="store_true", help="also press submit buttons of POST forms")
    ap.add_argument("--allow-destructive", action="store_true", help="also click delete/buy/logout-style controls")
    ap.add_argument("--deny", default="", help="extra comma-separated words; controls whose label/id/href match are skipped")
    ap.add_argument("--no-mark", dest="mark", action="store_false", help="don't save outlined before-images")
    ap.add_argument("--probe", action="store_true",
                    help="probe form fields for their real behaviour (then restore them); other controls as usual")
    ap.add_argument("--probe-only", action="store_true", help="like --probe, but skip everything that isn't a form field")
    ap.add_argument("--allow-unrestorable", action="store_true",
                    help="let probes commit changes that can't be undone (answering an empty Yes/No, filling an empty list-only field)")
    ap.add_argument("--no-ocr", dest="ocr", action="store_false", help="don't use OCR to fill in missing labels")
    ap.add_argument("--visual", action="store_true",
                    help="also look for controls in the screenshot (OpenCV shapes + OCR) that the page's code doesn't reveal")
    return ap.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    try:
        asyncio.run(Scout(args).run())
    except PlaywrightError as e:
        print(f"error: {short_error(e)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

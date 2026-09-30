"""Agent-facing browser tools built on the scout.

One BrowserSession holds one live browser. Its methods are the tools an agent uses:

    goto(url)                    open a page
    observe()                    the page as QUESTIONS (form fields grouped, with their question text,
                                 required flag, current value, options, messages) plus ACTIONS (buttons,
                                 links) and page messages; saves an annotated screenshot
    fill(qid, value)             answer a question the way a person would for that kind of widget
                                 (type / type-then-pick a suggestion / open-and-pick / click Yes or No /
                                 date digits), then read the value back
    click(target)                click an action by id or by its text; reports what happened
    errors()                     validation messages currently on the page
    text()                       the visible text of the page (e.g. to read a quote)

Everything is generic: no site names, no UI-library class names. Element ids are stable across
observations because they're derived from the question text (q:named-insured) or label (a:continue).
"""
import datetime
import io
import json
import re
import time
from pathlib import Path

from playwright.async_api import Error as PlaywrightError
from PIL import Image

from scout import paths
from scout.page import imaging, probe
from scout.page import page_scout as scout_mod
from scout.vision import ocr, visual_detect

JS_SCROLLER = scout_mod.JS["scroller"]

HERE = Path(__file__).resolve().parent

VISIBLE_TEXT_JS = """() => {
  const main = document.querySelector('[data-scout-scroller]') || document.body;
  return (document.body.innerText || '').replace(/\\n{3,}/g, '\\n\\n').slice(0, 20000);
}"""

# Page-level messages: alerts, live regions, and error-looking text blocks.
MESSAGES_JS = """() => {
  const vis = (e) => { const r = e.getBoundingClientRect(); return r.width > 1 && r.height > 1 &&
      (!e.checkVisibility || e.checkVisibility({ visibilityProperty: true, opacityProperty: true })); };
  const out = [];
  document.querySelectorAll('[role=alert],[role=status],[aria-live=assertive],[aria-live=polite]').forEach((e) => {
    const t = (e.innerText || '').replace(/\\s+/g, ' ').trim();
    if (t && vis(e) && t.length < 600) out.push(t);
  });
  return [...new Set(out)].slice(0, 20);
}"""

HEADINGS_JS = """() => [...document.querySelectorAll('h1,h2,h3,[role=heading]')]
  .filter(e => { const r = e.getBoundingClientRect(); return r.width > 1 && r.height > 1; })
  .map(e => (e.innerText || '').replace(/\\s+/g, ' ').trim()).filter(t => t && t.length < 120).slice(0, 25)"""


def slug(text, fallback="item"):
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return (s[:48].rstrip("-") or fallback)


def as_bool(value):
    if isinstance(value, bool):
        return value
    v = str(value).strip().lower()
    if v in ("true", "yes", "y", "1"):
        return True
    if v in ("false", "no", "n", "0"):
        return False
    return None


def in_range(text, x):
    """True/False when text describes a numeric range (\"26-50%\", \"less than 3\", \"6 or more\", \"$1M+\"),
    None when it doesn't look like a range."""
    t = text.lower().replace(",", "")
    m = re.search(r"(\d+(?:\.\d+)?)\s*%?\s*(?:-|–|to)\s*(\d+(?:\.\d+)?)", t)
    if m:
        return float(m.group(1)) <= x <= float(m.group(2))
    m = re.search(r"(?:less than|under|below|fewer than|<)\s*\$?(\d+(?:\.\d+)?)", t)
    if m:
        return x < float(m.group(1))
    m = re.search(r"(?:more than|over|above|greater than|>)\s*\$?(\d+(?:\.\d+)?)", t)
    if m:
        return x > float(m.group(1))
    m = re.search(r"(\d+(?:\.\d+)?)\s*%?\s*(?:[a-z]+\s+)?(?:\+|or more|and (?:up|over|above))", t)
    if m:
        return x >= float(m.group(1))
    m = re.fullmatch(r"\D*?(\d+(?:\.\d+)?)\s*%?\D*", t)
    if m and ("%" in t or "year" in t):
        return x == float(m.group(1))
    return None


US_STATES = {                     # "CA" <-> "California" in dropdowns (prefix matching would also pick "Colorado")
    "al": "alabama", "ak": "alaska", "az": "arizona", "ar": "arkansas", "ca": "california", "co": "colorado",
    "ct": "connecticut", "de": "delaware", "dc": "district of columbia", "fl": "florida", "ga": "georgia",
    "hi": "hawaii", "id": "idaho", "il": "illinois", "in": "indiana", "ia": "iowa", "ks": "kansas", "ky": "kentucky",
    "la": "louisiana", "me": "maine", "md": "maryland", "ma": "massachusetts", "mi": "michigan", "mn": "minnesota",
    "ms": "mississippi", "mo": "missouri", "mt": "montana", "ne": "nebraska", "nv": "nevada", "nh": "new hampshire",
    "nj": "new jersey", "nm": "new mexico", "ny": "new york", "nc": "north carolina", "nd": "north dakota",
    "oh": "ohio", "ok": "oklahoma", "or": "oregon", "pa": "pennsylvania", "ri": "rhode island",
    "sc": "south carolina", "sd": "south dakota", "tn": "tennessee", "tx": "texas", "ut": "utah", "vt": "vermont",
    "va": "virginia", "wa": "washington", "wv": "west virginia", "wi": "wisconsin", "wy": "wyoming",
}


def match_score(option, value, context=()):
    """How well an option's text matches the wanted value (higher is better; 0 = no match)."""
    o, v = probe.norm(option), probe.norm(str(value))
    if not o or not v:
        return 0
    if o == v:
        return 1000
    if US_STATES.get(v) == o or US_STATES.get(o) == v:        # a state's code against its name
        return 950
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        r = in_range(o, value)                                # a number against "51-75%", "less than 3 years", ...
        if r is not None:
            return 1000 if r else 0
    words_o, words_v = set(re.findall(r"[a-z0-9]+", o)), set(re.findall(r"[a-z0-9]+", v))
    if re.fullmatch(r"[a-z]{2,5}", v) and len(words_o) >= 2:
        # an abbreviation: "LLC" -> "Limited Liability Company", "LP" -> "Limited Partnership"
        initials = "".join(w[0] for w in re.findall(r"[a-z]+", o) if w not in ("of", "and", "the", "or", "a"))
        if initials == v:
            return 900
    score = 0
    if o.startswith(v) or v.startswith(o):
        score += 300
    elif v in o or o in v:
        score += 200
    score += 40 * len(words_o & words_v)
    ctx = {w for c in context for w in re.findall(r"[a-z0-9]+", probe.norm(str(c))) if len(w) > 1}
    score += 10 * len(words_o & ctx)
    return score


class BrowserSession(scout_mod.Scout):
    """A Scout that stays open and is driven one tool call at a time."""

    def __init__(self, out_dir=None, headed=False, video_dir=None, narrator=None, visual=False, cdp_port=None):
        argv = ["about:blank", "--scout-only", "--out", str(out_dir or paths.SESSIONS)] + (["--headed"] if headed else [])
        super().__init__(scout_mod.parse_args(argv))
        self.video_dir = Path(video_dir) if video_dir else None
        self.narrator = narrator            # when set: showcase overlay + a caption for every tool call
        self.video_path = None
        self.questions = {}       # qid -> question (from the latest observe)
        self.actions = {}         # aid -> action
        self.step = 0
        self.log = []
        self.visual = visual      # also look for controls in the screenshot (OpenCV shapes + OCR)
        self.cdp_port = cdp_port  # open the browser's debugging port so a site plug-in (another process) can attach

    # ------------------------------------------------------------ lifecycle

    async def start(self, playwright):
        self.shots.mkdir(parents=True, exist_ok=True)
        args = [f"--remote-debugging-port={self.cdp_port}"] if self.cdp_port else []   # 127.0.0.1 only
        self.browser = await playwright.chromium.launch(headless=not self.args.headed, args=args)
        extra = {}
        if self.video_dir:
            self.video_dir.mkdir(parents=True, exist_ok=True)
            extra = {"record_video_dir": str(self.video_dir),
                     "record_video_size": {"width": self.args.width, "height": self.args.height}}
        self.context = await self.browser.new_context(
            viewport={"width": self.args.width, "height": self.args.height},
            accept_downloads=True, ignore_https_errors=True, **extra)
        if self.narrator:
            await self.context.add_init_script((scout_mod.HERE / "js" / "showcase.js").read_text(encoding="utf-8"))
        await self._setup_page()
        self.prober = probe.Prober(self)
        return {"ok": True, "session_dir": str(self.run_dir)}

    async def close(self):
        video = self.page.video if self.video_dir else None
        await self.context.close()                 # finalises the video file
        if video:
            self.video_path = str(await video.path())
        await self.browser.close()
        return {"ok": True, "video": self.video_path}

    async def narrate(self, text):
        """Shows a caption on screen (showcase recordings)."""
        if not self.narrator:
            return {"ok": True}
        caption = f"{self.narrator}: {text}" if text else ""
        try:
            await self.page.evaluate("t => window.__scoutHud && window.__scoutHud(t)", caption)
        except PlaywrightError:
            pass
        return {"ok": True, "caption": caption}

    def _record(self, tool, args, result):
        self.step += 1
        entry = {"step": self.step, "time": datetime.datetime.now().isoformat(timespec="seconds"),
                 "tool": tool, "args": args, "result": {k: v for k, v in result.items() if k != "text"}}
        self.log.append(entry)
        with open(self.run_dir / "actions.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    # ------------------------------------------------------------ tools

    async def goto(self, url):
        url = scout_mod.normalise_url(url)
        await self.narrate(f"opening {url}")
        await self._load(url, first=True)
        self.url = self.final_url = self.page.url
        self.baseline_url = scout_mod.strip_fragment(self.page.url)
        result = {"ok": True, "url": self.page.url, "title": await self.page.title()}
        self._record("goto", {"url": url}, result)
        return result

    async def observe(self, visual=None):
        """Discovers the current page and groups its controls into questions and actions.
        If the page navigates while it is being read (a redirect after sign-in), reads the new page instead.
        visual=True also adds controls found only in the screenshot (OpenCV shapes + OCR); the setting sticks
        for later calls (fill and click re-observe) until visual=False."""
        if visual is not None:
            self.visual = visual
        for attempt in range(3):
            try:
                return await self._observe()
            except PlaywrightError as e:
                if attempt == 2 or not re.search(r"context was destroyed|navigat|Target closed", str(e)):
                    raise
                await self.page.wait_for_load_state("domcontentloaded")
                await self.page.wait_for_timeout(1500)

    async def _observe(self):
        await self._settle(3000)
        await self.narrate("scouting the page: finding questions and buttons")
        cands, _ = await self._discover()
        self.runtime = {}
        elements = [self._make_element(f"e{i:03d}", c) for i, c in enumerate(cands, 1)]
        questions, actions, used = {}, {}, {}

        def unique(prefix, text):
            base = f"{prefix}:{slug(text)}"
            used[base] = used.get(base, 0) + 1
            return base if used[base] == 1 else f"{base}-{used[base]}"

        groups = {}
        for el in elements:
            field = el.get("field") or {}
            t = el["object_type"]
            if t in ("toggle_button", "radio") and field.get("question"):
                groups.setdefault((t, field["question"]), []).append(el)
            elif probe.is_field(el) and t not in ("toggle_button", "radio"):
                q = field.get("question") or el.get("label") or (el["_raw"]["attrs"].get("placeholder")) or t
                shared = field.get("question") and any((e.get("field") or {}).get("question") == field["question"]
                                                       for e in elements if e is not el)
                own = field.get("own_label") or (el.get("label") if el.get("label_source") == "label" else None)
                if own and not shared and field.get("column_header") in (None, own):
                    q = own                                      # its own <label> beats text found further up the page
                full = self._with_sublabel(el, q, elements)
                qid = unique("q", q if full == q else f"{slug(q)[:28]} {full.rsplit(' — ', 1)[1]}" if " — " in full else full)
                q = full
                questions[qid] = {"id": qid, "question": q, "kind": self._kind(el), "required": bool(field.get("required")),
                                  "value": self._current_value(el), "help": field.get("help"),
                                  "message": field.get("message") if field.get("invalid") or field.get("message") else None,
                                  "options": [o["text"] for o in (el.get("options") or []) if not o["disabled"]][:40] or None,
                                  "_el": el}
            elif el["object_type"] in ("button", "link", "clickable", "disclosure", "tab", "menu_item", "option", "focusable"):
                label = el.get("label") or el["object_type"]
                aid = unique("a", label)
                actions[aid] = {"id": aid, "label": label, "kind": el["object_type"], "disabled": el["state"]["disabled"],
                                "href": el.get("href"), "_el": el}
        for (t, q), els in groups.items():
            qid = unique("q", q)
            chosen = [e["label"] for e in els if (e["state"].get("checked") in (True, "true")) or
                      (e["_raw"]["attrs"].get("aria_pressed") == "true")]
            questions[qid] = {"id": qid, "question": q, "kind": "choice", "required": bool((els[0].get("field") or {}).get("required")),
                              "value": chosen[0] if chosen else None, "options": [e["label"] for e in els],
                              "help": (els[0].get("field") or {}).get("help"),
                              "message": (els[-1].get("field") or {}).get("message"), "_els": els}
        # keep page order
        order = {el["element_id"]: i for i, el in enumerate(elements)}
        key = lambda q: order[(q.get("_el") or q.get("_els")[0])["element_id"]]
        self.questions = dict(sorted(questions.items(), key=lambda kv: key(kv[1])))
        self.actions = actions
        self.elements = elements

        vis_marks = []
        try:
            full = await self._full_page_image()
            if self.visual:
                vis_marks = await self._add_visual(full, elements)
            shot = self.shots / f"step{self.step + 1:03d}_observe.png"
            imaging.annotate(full, [dict(e, element_id=self._id_for(e)) for e in elements] + vis_marks, shot)
        except PlaywrightError:
            shot = None
        messages = await self.page.evaluate(MESSAGES_JS)
        headings = await self.page.evaluate(HEADINGS_JS)
        result = {"ok": True, "url": self.page.url, "title": await self.page.title(), "headings": headings,
                  "messages": messages, "screenshot": str(shot) if shot else None,
                  "questions": [{k: v for k, v in q.items() if not k.startswith("_")} for q in self.questions.values()],
                  "actions": [{k: v for k, v in a.items() if not k.startswith("_")} for a in self.actions.values()]}
        result["text"] = self._render_observation(result)
        await self.narrate(f"found {len(self.questions)} questions and {len(self.actions)} buttons/links on "
                           f"“{(headings or [result['title']])[0][:60]}”")
        self._record("observe", {}, result)
        return result

    # ------------------------------------------------------------ visual fallback (OpenCV shapes + OCR)

    VISUAL_KINDS = {"text_field": "text", "date_field": "date (MM/DD/YYYY)", "dropdown": "dropdown", "checkbox": "checkbox"}

    async def _add_visual(self, full, elements):
        """Adds controls found only in the screenshot as ordinary questions and actions (ids q:v-…, a:v-…),
        marked found_visually. Returns boxes to draw on the annotated screenshot."""
        if self.scroller:
            return []                     # coordinates of stitched scroll-panel images don't map to clicks yet
        known = [(e["bbox"]["x"], e["bbox"]["y"], e["bbox"]["x"] + e["bbox"]["width"], e["bbox"]["y"] + e["bbox"]["height"])
                 for e in elements if e.get("bbox")]
        lines = ocr.read_lines(full, min_score=0.5)
        images = await self.page.evaluate(visual_detect.IMAGES_JS)
        cands = visual_detect.detect(full, known, ocr_lines=lines, images=images)
        lines = [l for l in lines if l[1] >= visual_detect.LABEL_SCORE]
        used = set(self.questions) | set(self.actions)

        def uid(prefix, text):
            base = f"{prefix}:v-{slug(text)}"
            n, out = 1, base
            while out in used:
                n += 1
                out = f"{base}-{n}"
            used.add(out)
            return out

        meta = lambda c: {"found_visually": True, "confidence": c["confidence"], "cues": c["cues"], "bbox": c["bbox"]}
        box = lambda c: (c["bbox"]["x"], c["bbox"]["y"], c["bbox"]["x"] + c["bbox"]["width"], c["bbox"]["y"] + c["bbox"]["height"])
        marks = []
        radios = [c for c in cands if c["kind"] == "radio"]
        groups = []
        for r in radios:                   # radios on one line, or stacked in one column, answer one question
            cy, x = r["bbox"]["y"] + r["bbox"]["height"] / 2, r["bbox"]["x"]
            g = next((g for g in groups if abs(g[0]["bbox"]["y"] + g[0]["bbox"]["height"] / 2 - cy) < 10
                      or abs(g[0]["bbox"]["x"] - x) < 6), None)
            (g.append(r) if g else groups.append([r]))
        for g in groups:
            first = min(g, key=lambda r: (r["bbox"]["y"], r["bbox"]["x"]))
            q = visual_detect.question_above(lines, box(first)) or " / ".join(r["label"] for r in g)
            qid = uid("q", q)
            chosen = next((r["label"] for r in g if r["state"].get("checked")), None)
            self.questions[qid] = {"id": qid, "question": q, "kind": "choice", "required": False, "value": chosen,
                                   "options": [r["label"] for r in g], "help": None, "message": None,
                                   **meta(first), "_vis": g}
            marks += [{"element_id": qid, "bbox": r["bbox"], "object_type": "visual"} for r in g]
        for c in cands:
            if c["kind"] == "radio":
                continue
            if c["kind"] == "button":
                aid = uid("a", c["text"] or "button")
                self.actions[aid] = {"id": aid, "label": c["text"] or "button", "kind": "button", "disabled": False,
                                     "href": None, **meta(c), "_vis": c}
                marks.append({"element_id": aid, "bbox": c["bbox"], "object_type": "visual"})
                continue
            q = c["label"] or (c["text"] if c["kind"] == "checkbox" else None) or c["kind"].replace("_", " ")
            qid = uid("q", q)
            value = c["state"].get("checked") if c["kind"] == "checkbox" else None
            if c["kind"] in ("text_field", "date_field", "dropdown") and c["text"] and getattr(self, "_typed", {}).get(qid):
                value = c["text"]            # text we typed earlier is showing in the box
            self.questions[qid] = {"id": qid, "question": q, "kind": self.VISUAL_KINDS[c["kind"]], "required": False,
                                   "value": value, "options": None, "help": None,
                                   "message": None, "placeholder": c["text"], **meta(c), "_vis": c}
            marks.append({"element_id": qid, "bbox": c["bbox"], "object_type": "visual"})
        return marks

    # ------------------------------------------------------------ visual demo overlay (for recordings)

    SHOW_OVERLAY_JS = """(items) => {
      document.querySelectorAll('#__scout_vis').forEach(e => e.remove());
      if (!items) return;
      const root = document.createElement('div');
      root.id = '__scout_vis'; root.setAttribute('data-scout-ignore', '1');
      root.style.cssText = 'position:fixed;left:0;top:0;width:100vw;height:100vh;pointer-events:none;z-index:2147483646';
      for (const it of items) {
        const col = it.matched ? '#16a34a' : '#d97706';
        const b = document.createElement('div');
        b.style.cssText = `position:absolute;left:${it.x - 3}px;top:${it.y - 3}px;width:${it.w + 6}px;height:${it.h + 6}px;` +
          `border:3px solid ${col};border-radius:6px;background:${col}22;box-sizing:border-box`;
        const t = document.createElement('div');
        t.textContent = it.text;
        t.style.cssText = `position:absolute;left:${it.x - 3}px;top:${Math.max(0, it.y - 24)}px;padding:2px 7px;border-radius:5px;` +
          `background:${col};color:#fff;font:700 12px/18px Arial,sans-serif;white-space:nowrap;max-width:420px;overflow:hidden;text-overflow:ellipsis`;
        root.append(b, t);
      }
      document.body.append(root);
    }"""
    VIEW_KNOWN_JS = """() => [...document.querySelectorAll('[data-scout-tmp],input,select,textarea,button,a[href],[role],[aria-pressed],label')]
      .filter(e => !e.closest('[data-scout-ignore]')).map(e => { const r = e.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; })
      .filter(b => b[2] - b[0] > 4 && b[3] - b[1] > 4 && b[3] > 0 && b[1] < innerHeight)"""
    SCROLL_VIEW_JS = """(step) => {
      const panel = document.querySelector('[data-scout-scroller]');
      const winScrolls = document.documentElement.scrollHeight > innerHeight + 50;
      const el = winScrolls || !panel ? document.scrollingElement : panel;
      if (step === 'top') { el.scrollTo({top: 0, behavior: 'instant'}); return {done: false}; }
      const before = el.scrollTop, page = (winScrolls || !panel ? innerHeight : panel.clientHeight) * 0.8;
      el.scrollTo({top: before + page, behavior: 'instant'});
      return {done: el.scrollTop <= before + 2};
    }"""
    NAMES = {"text_field": "TEXT FIELD", "dropdown": "DROPDOWN", "date_field": "DATE", "button": "BUTTON",
             "radio": "RADIO", "checkbox": "CHECKBOX"}

    async def show_visual(self, seconds=2.5, max_screens=4):
        """Demo: scans the page screen by screen with OpenCV shapes + OCR and draws what it recognises: green when
        the page's code found the same control (a confirmation), amber when only the visual pass sees it."""
        try:
            await self.page.evaluate(JS_SCROLLER)
        except PlaywrightError:
            pass
        await self.page.evaluate(self.SCROLL_VIEW_JS, "top")
        await self.page.wait_for_timeout(400)
        totals = {"seen": 0, "matched": 0}
        for screen in range(max_screens):
            png = await self.page.screenshot()
            img = Image.open(io.BytesIO(png))
            known = await self.page.evaluate(self.VIEW_KNOWN_JS)
            lines = ocr.read_lines(img, min_score=0.5)
            cands = visual_detect.detect(img, (), ocr_lines=lines, images=[])
            items = []
            for c in cands:
                b = c["bbox"]
                box = (b["x"], b["y"], b["x"] + b["width"], b["y"] + b["height"])
                matched = visual_detect._covered(box, [tuple(k) for k in known])
                name = c["label"] or c["text"] or ""
                state = (" \u2713" if c["state"].get("checked") else "") if c["kind"] in ("radio", "checkbox") else ""
                items.append({"x": b["x"], "y": b["y"], "w": b["width"], "h": b["height"], "matched": matched,
                              "text": f"{self.NAMES[c['kind']]}{state}{' \u00b7 ' + name[:40] if name else ''}"})
            totals["seen"] += len(items)
            totals["matched"] += sum(i["matched"] for i in items)
            await self.page.evaluate(self.SHOW_OVERLAY_JS, items)
            only = sum(not i["matched"] for i in items)
            await self.narrate(f"visual pass (OpenCV shapes + OCR), screen {screen + 1}: {len(items)} controls recognised \u2014 "
                               f"{len(items) - only} confirm what the page's code found (green), {only} found only visually (amber)")
            await self.page.wait_for_timeout(int(seconds * 1000))
            await self.page.evaluate(self.SHOW_OVERLAY_JS, None)
            if (await self.page.evaluate(self.SCROLL_VIEW_JS, "down"))["done"]:
                break
            await self.page.wait_for_timeout(500)
        await self.page.evaluate(self.SCROLL_VIEW_JS, "top")
        await self.page.wait_for_timeout(300)
        self._record("show_visual", {}, {"ok": True, **totals})
        return {"ok": True, **totals}

    async def _click_point(self, bbox):
        """Clicks the centre of a box given in full-page coordinates. Returns the point and what the page has
        there (tag, and whether it's a real text input), so the caller knows how to type into it."""
        cx, cy = bbox["x"] + bbox["width"] / 2, bbox["y"] + bbox["height"] / 2
        sy = await self.page.evaluate("(y) => { window.scrollTo(0, Math.max(0, y - innerHeight / 2)); return scrollY; }", cy)
        await self.page.wait_for_timeout(150)
        under = await self.page.evaluate("""([x, y]) => { const e = document.elementFromPoint(x, y);
            return e ? {tag: e.tagName.toLowerCase(), editable: e.matches('input,textarea,[contenteditable=""],[contenteditable=true]')} : null; }""",
            [cx, cy - sy])
        await self.page.mouse.move(cx, cy - sy, steps=4)
        await self.page.mouse.click(cx, cy - sy)
        return {"point": [round(cx), round(cy)], "under": under}

    async def _fill_visual(self, q, value):
        if q["kind"] == "choice":
            b = as_bool(value)
            want = ("Yes" if b else "No") if b is not None and any(probe.norm(o) in ("yes", "no") for o in q["options"]) else str(value)
            target = max(q["_vis"], key=lambda r: match_score(r["label"], want))
            if match_score(target["label"], want) < 200:
                return {"ok": False, "error": f"no option matching {want!r} among {q['options']}"}
            return {"ok": True, "chose": target["label"], "chose_by": "visual click", "clicked_at": await self._click_point(target["bbox"])}
        c = q["_vis"]
        if q["kind"] == "checkbox":
            want = as_bool(value)
            if want is not None and bool(c["state"].get("checked")) != want:
                return {"ok": True, "chose_by": "visual click", "clicked_at": await self._click_point(c["bbox"])}
            return {"ok": True, "chose_by": "already set"}
        text = str(value)
        iso = self._iso_date(text)
        if iso and "MM" in (c["text"] or "").upper():
            y, m, d = iso.split("-")
            text = f"{m}/{d}/{y}"
        at = await self._click_point(c["bbox"])
        if (at.get("under") or {}).get("editable"):
            await self.page.keyboard.press("Control+A")         # a real input under the pixels: replace its text
        await self.page.keyboard.type(text, delay=40)
        if q["kind"] == "dropdown":
            await self.page.wait_for_timeout(800)
            await self.page.keyboard.press("Enter")
        await self.page.keyboard.press("Tab")
        self._typed = dict(getattr(self, "_typed", {}), **{q["id"]: text})
        return {"ok": True, "typed": text, "chose_by": "visual click + typing", "clicked_at": at}

    async def fill(self, qid, value, context=(), search=None):
        """Answers one question like a person would, then reads the value back.
        search: what to type into a search-as-you-type dropdown when it differs from the option wanted
        (type "Restaurant", pick "Restaurants - full service 9080")."""
        q = self.questions.get(qid)
        if q is None:
            await self.observe()
            q = self.questions.get(qid)
            if q is None:
                return {"ok": False, "error": f"no question {qid} on this page (run observe)"}
        before_ids = set(self.questions)
        await self.narrate(f"“{q['question'][:70]}” → {value}")
        try:
            if q.get("_vis"):
                result = await self._fill_visual(q, value)
            elif q["kind"] == "choice":
                result = await self._fill_choice(q, value)
            else:
                result = await self._fill_control(q, value, context, search)
        except PlaywrightError as e:
            result = {"ok": False, "error": scout_mod.short_error(e)}
        await self._settle(1500)
        # What does the page show now? (new questions can appear after an answer)
        await self.observe()
        now = self.questions.get(qid)
        result.update(qid=qid, wanted=value, now=now and now["value"], message=now and now.get("message"),
                      new_questions=[k for k in self.questions if k not in before_ids])
        result["ok"] = result.get("ok", True) and now is not None and self._value_matches(now, value)
        if now is None and result.get("chose") and result["new_questions"]:
            # Picking a suggestion replaced the question with its parts (an address -> street, city, state, zip):
            # the question is gone, so report what the new fields now hold.
            result["replaced_by"] = {k: self.questions[k]["value"] for k in result["new_questions"]}
            result["ok"] = any(v not in (None, "") for v in result["replaced_by"].values())
        self._record("fill", {"qid": qid, "value": value, **({"search": search} if search else {}),
                              **({"context": list(context)} if context else {})}, result)
        return result

    async def fill_secret(self, qid, creds_file, key_path, typed=False):
        """Fills a field from a credentials file without the value ever passing through the caller.
        typed=True sends real keystrokes (for forms that ignore programmatic fills)."""
        data = json.loads(Path(creds_file).read_text(encoding="utf-8"))
        for part in key_path.split("."):
            data = data[part]
        q = self.questions.get(qid)
        if q is None:
            return {"ok": False, "error": f"no question {qid}"}
        loc = await self._loc(q["_el"])
        await self.narrate(f"“{q['question']}” → •••••• (from credentials file)")
        if typed:
            await loc.click()
            await loc.fill("")
            await loc.press_sequentially(str(data), delay=60)
        else:
            await loc.fill(str(data))
        result = {"ok": True, "qid": qid, "filled_from": key_path}
        self._record("fill_secret", {"qid": qid, "key": key_path}, result)
        return result

    async def click(self, target):
        """Clicks an action (by id, or by visible text if no id matches) and reports what happened."""
        a = self.actions.get(target)
        if a is None:
            wanted = target[2:] if target.startswith("a:") else target
            cands = sorted(self.actions.values(), key=lambda x: -match_score(x["label"], wanted))
            a = cands[0] if cands and match_score(cands[0]["label"], wanted) >= 200 else None
        if a is None:
            return {"ok": False, "error": f"no action matching {target!r} (run observe)"}
        url0 = self.page.url
        await self.narrate(f"click “{a['label'][:70]}”")
        self.events = {"dialogs": [], "downloads": [], "pages": []}
        self.prober.nav_requests = []
        try:
            if a.get("_vis"):                                  # found in the screenshot: click its position
                await self._click_point(a["_vis"]["bbox"])
            else:
                loc = await self._loc(a["_el"])
                await loc.scroll_into_view_if_needed(timeout=3000)
                if await loc.is_enabled():
                    await loc.click(timeout=8000)
                else:
                    await loc.click(timeout=8000, force=True)
        except PlaywrightError as e:
            blocked = None
            if "Timeout" in str(e) and not a.get("_vis"):
                # Usually something covers the target (a tip, a popover, a cookie banner). Escape closes most;
                # otherwise tell the caller which dismiss-style buttons are on the page.
                await self.page.keyboard.press("Escape")
                await self.page.wait_for_timeout(600)
                try:
                    await (await self._loc(a["_el"])).click(timeout=5000)
                except PlaywrightError:
                    blocked = [x["id"] for x in self.actions.values()
                               if re.match(r"^(got it|(close|dismiss|hide)\b.*|no thanks|ok|okay|accept( all)?|skip|not now|x|×)$",
                                           x["label"].strip(), re.I) and x["id"] != a["id"]]
            else:
                blocked = []
            if blocked is not None:
                self.events = None
                err = {"ok": False, "error": scout_mod.short_error(e)}
                if blocked:
                    err["hint"] = f"something covers the page; dismiss it first: {', '.join(blocked[:4])}"
                return err
        await self._settle(4000)
        # If the click started a navigation (or a SPA route change), wait for it to land.
        for _ in range(60):
            if self.page.url != url0 or (not self.prober.nav_requests and _ >= 8):
                break
            await self.page.wait_for_timeout(250)
        self.prober.nav_requests = None
        await self._settle(3000)
        events, self.events = self.events, None
        result = {"ok": True, "clicked": a["label"], "url_before": url0, "url": self.page.url,
                  "navigated": self.page.url != url0, "dialogs": events["dialogs"],
                  "new_tabs": [p.url for p in events["pages"]], "downloads": events["downloads"],
                  "messages": await self.page.evaluate(MESSAGES_JS)}
        for p in events["pages"]:
            try:
                await p.close()
            except PlaywrightError:
                pass
        self._record("click", {"target": target}, result)
        return result

    async def errors(self):
        """Validation messages: page alerts plus the message shown under each question."""
        obs = await self.observe()
        per_q = [{"id": q["id"], "question": q["question"], "message": q["message"]}
                 for q in obs["questions"] if q.get("message")]
        result = {"ok": True, "page_messages": obs["messages"], "question_messages": per_q}
        result["text"] = "\n".join(["Page: " + m for m in obs["messages"]] +
                                   [f"{m['id']}: {m['message']}" for m in per_q]) or "no validation messages"
        return result

    async def set_timezone(self, timezone_id):
        """Emulates the browser's time zone (e.g. a US carrier app expects the user to be in the US)."""
        cdp = await self.context.new_cdp_session(self.page)
        await cdp.send("Emulation.setTimezoneOverride", {"timezoneId": timezone_id})
        now = await self.page.evaluate("() => Intl.DateTimeFormat().resolvedOptions().timeZone + ' ' + new Date().toString()")
        result = {"ok": True, "timezone": now}
        self._record("set_timezone", {"timezone_id": timezone_id}, result)
        return result

    async def screenshot(self, name="view"):
        """Saves the current viewport (for looking at the page)."""
        path = self.shots / f"step{self.step + 1:03d}_{name}.png"
        await self.page.screenshot(path=str(path))
        result = {"ok": True, "path": str(path)}
        self._record("screenshot", {"name": name}, result)
        return result

    async def click_field(self, qid):
        """Clicks a question's control (e.g. to open a dropdown) and reports what appeared."""
        q = self.questions.get(qid)
        if q is None:
            return {"ok": False, "error": f"no question {qid}"}
        el = q.get("_el") or q["_els"][0]
        loc = await self._loc(el)
        await loc.scroll_into_view_if_needed(timeout=3000)
        gen = await self.prober.mark()
        point, _ = await self.prober.centre(loc)
        await self.page.mouse.click(*point)
        await self.page.wait_for_timeout(1000)
        regions = await self.prober.appeared(gen, None)
        result = {"ok": True, "appeared": [{"items": [i["text"] for i in r["items"]][:30], "text": r["text"][:200]}
                                           for r in regions[:3]]}
        self._record("click_field", {"qid": qid}, result)
        return result

    async def text(self):
        t = await self.page.evaluate(VISIBLE_TEXT_JS)
        return {"ok": True, "url": self.page.url, "text": t}

    # ------------------------------------------------------------ widget handling

    async def _fill_choice(self, q, value):
        wanted = value
        b = as_bool(value)
        labels = [e["label"] for e in q["_els"]]
        if b is not None and any(probe.norm(l) in ("yes", "no") for l in labels):
            wanted = "Yes" if b else "No"
        best = max(q["_els"], key=lambda e: match_score(e["label"], wanted))
        if match_score(best["label"], wanted) == 0:
            return {"ok": False, "error": f"none of {labels} matches {value!r}"}
        if (best["state"].get("checked") in (True, "true")) or best["_raw"]["attrs"].get("aria_pressed") == "true":
            return {"ok": True, "note": "already selected"}
        loc = await self._loc(best)
        point, _ = await self.prober.centre(loc)
        await loc.scroll_into_view_if_needed(timeout=3000)
        point, _ = await self.prober.centre(loc)
        await self.page.mouse.click(*point)
        return {"ok": True, "clicked": best["label"]}

    async def _fill_control(self, q, value, context, search=None):
        el = q["_el"]
        loc = await self._loc(el)
        await loc.scroll_into_view_if_needed(timeout=3000)
        text = str(search if search else value)
        if q["kind"].startswith("dropdown") and not search and not context and text.count(",") >= 1 and \
                el["object_type"] != "select":
            # "2201 East 6th Street, Austin, TX 78702" into a search box: type the first part, narrow with the rest
            parts = [p.strip() for p in text.split(",") if p.strip()]
            text, context = parts[0], parts[1:]
        if el["object_type"] == "select":
            opts = [o for o in el.get("options") or [] if not o["disabled"]]
            best = max(opts, key=lambda o: match_score(o["text"], text), default=None)
            if not best or match_score(best["text"], text) == 0:
                return {"ok": False, "error": f"no option matching {text!r}", "options": [o["text"] for o in opts]}
            await loc.select_option(index=best["index"])
            return {"ok": True, "chose": best["text"]}
        if el["object_type"] == "checkbox":
            want = as_bool(value)
            state = await loc.evaluate("e => (e.control || e).checked")
            if want is not None and state != want:
                await loc.click()
            return {"ok": True}
        if el["object_type"] == "date_input" and (el.get("type") or "") == "date":
            await loc.fill(self._iso_date(text) or text)
            return {"ok": True}

        ph = (el["_raw"]["attrs"].get("placeholder") or "").upper()
        if ("MM" in ph and "DD" in ph) or re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
            iso = self._iso_date(text)
            if iso and "MM" in ph:
                y, m, d = iso.split("-")
                text = f"{m}{d}{y}" if "/" not in ph and "-" not in ph else f"{m}/{d}/{y}"
        point, _ = await self.prober.centre(loc)
        gen = await self.prober.mark()
        await self.page.mouse.click(*point)
        await self.page.keyboard.press("Control+A")
        await self.page.keyboard.type(text, delay=40)
        await self.page.wait_for_timeout(1400)
        regions = [r for r in await self.prober.appeared(gen, self.runtime[el["element_id"]][1]) if r["items"]]
        for _ in range(3 if q["kind"].startswith("dropdown") else 0):
            if regions:
                break
            await self.page.wait_for_timeout(1500)                # suggestions fetched from a server can be slow
            regions = [r for r in await self.prober.appeared(gen, self.runtime[el["element_id"]][1]) if r["items"]]
        if not regions and q["kind"].startswith("dropdown") and not search and len(text.split()) > 1:
            # Searching the whole option label found nothing: search its first word, then pick the full label.
            text = text.split()[0]
            gen = await self.prober.mark()
            await self.page.keyboard.press("Control+A")
            await self.page.keyboard.type(text, delay=40)
            await self.page.wait_for_timeout(1400)
            regions = [r for r in await self.prober.appeared(gen, self.runtime[el["element_id"]][1]) if r["items"]]
        if regions and context and not search and q["kind"].startswith("dropdown"):
            # Suggestions that don't mention the context (an address's city) are other places with the same street:
            # narrow the search with it ("1111 21st Street" -> "1111 21st Street Sacramento") before choosing.
            first = probe.norm(str(context[0]))
            if first and not any(first in probe.norm(i["text"]) for r in regions for i in r["items"] if i["text"]):
                text = f"{text} {context[0]}"
                gen = await self.prober.mark()
                await self.page.keyboard.press("Control+A")
                await self.page.keyboard.type(text, delay=40)
                await self.page.wait_for_timeout(1400)
                for _ in range(3):
                    narrowed = [r for r in await self.prober.appeared(gen, self.runtime[el["element_id"]][1]) if r["items"]]
                    if narrowed:
                        regions = narrowed
                        break
                    await self.page.wait_for_timeout(1500)
        chosen, method = None, None
        if regions:
            items = [i for r in regions for i in r["items"] if i["text"]]
            ranked = sorted(items, key=lambda i: -match_score(i["text"], value, context))
            if ranked and match_score(ranked[0]["text"], value, context) > 0:
                best = ranked[0]
                b = best["box"]
                await self.page.mouse.move(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2, steps=4)
                await self.page.mouse.click(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
                chosen, method = best["text"], "click"
                await self.page.wait_for_timeout(900)
                if not await self._took_choice(loc, text, chosen):
                    # The click didn't register: choose it with the keyboard instead (↓ n times, Enter).
                    index = items.index(best)
                    point, _ = await self.prober.centre(loc)
                    await self.page.mouse.click(*point)
                    await self.page.keyboard.press("Control+A")
                    await self.page.keyboard.type(text, delay=40)
                    await self.page.wait_for_timeout(1400)
                    for _ in range(index + 1):
                        await self.page.keyboard.press("ArrowDown")
                        await self.page.wait_for_timeout(80)
                    await self.page.keyboard.press("Enter")
                    await self.page.wait_for_timeout(900)
                    method = "keyboard" if await self._took_choice(loc, text, chosen) else "failed"
        if not chosen and q["kind"].startswith("dropdown"):
            # A pick-only dropdown ignores typing (or filters to "No options"): clear it, open it with a plain
            # click and choose from the full list.
            if regions:
                await self.page.keyboard.press("Control+A")
                await self.page.keyboard.press("Backspace")
            await self.page.keyboard.press("Escape")
            await self.page.wait_for_timeout(300)
            gen = await self.prober.mark()
            point, _ = await self.prober.centre(loc)
            await self.page.mouse.click(*point)
            await self.page.wait_for_timeout(1000)
            regions = [r for r in await self.prober.appeared(gen, self.runtime[el["element_id"]][1]) if r["items"]]
            items = [i for r in regions for i in r["items"] if i["text"]]
            ranked = sorted(items, key=lambda i: -match_score(i["text"], value, context))
            if ranked and match_score(ranked[0]["text"], value, context) > 0:
                b = ranked[0]["box"]
                await self.page.mouse.click(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
                chosen, method = ranked[0]["text"], "open-and-pick"
                await self.page.wait_for_timeout(700)
        if not chosen:
            await self.page.keyboard.press("Tab")                # commit free text like a person moving on
        else:
            await self.page.evaluate(probe.BLUR_JS)
        return {"ok": method != "failed", "typed": text, "chose": chosen, "chose_by": method,
                "suggestions": [i["text"] for r in regions for i in r["items"]][:10] if regions else None}

    # ------------------------------------------------------------ helpers

    async def _took_choice(self, loc, typed, chosen):
        """Did picking a suggestion change anything? (field value moved off the typed text, or list closed
        and the value now resembles the chosen item, or new fields appeared around it)."""
        try:
            now = await loc.input_value(timeout=2000)
        except PlaywrightError:
            return True                                         # the field was replaced: something happened
        if probe.norm(now) != probe.norm(typed):
            return True
        return match_score(now, chosen) >= 1000

    async def is_selected(self, target):
        """Is a card / option already chosen? Looks at the element and up to 4 ancestors for exactly one
        checkbox, radio or aria-checked/pressed/selected control (cards often wrap a hidden checkbox)."""
        item = self.actions.get(target) or self.questions.get(target)
        el = item and (item.get("_el") or (item.get("_els") or [None])[0])
        if not el:
            return None
        loc = await self._loc(el)
        return await loc.evaluate("""(e) => {
            const SEL = 'input[type=checkbox],input[type=radio],[role=checkbox],[role=radio],[aria-pressed],[aria-checked],[aria-selected]';
            const state = (x) => x.matches('input') ? x.checked
              : ['true', 'mixed'].includes(x.getAttribute('aria-checked') || x.getAttribute('aria-pressed') || x.getAttribute('aria-selected'));
            for (let a = e, d = 0; a && d < 5; a = a.parentElement, d++) {
              if (a.matches && a.matches(SEL)) return state(a);
              const inner = a.querySelectorAll ? a.querySelectorAll(SEL) : [];
              if (inner.length === 1) return state(inner[0]);
              if (inner.length > 1) return null;          // reached a container holding several options
            }
            return null; }""")

    async def _loc(self, el):
        frame, tmp = self.runtime[el["element_id"]]
        loc = frame.locator(f'[data-scout-tmp="{tmp}"]').first
        if await loc.count() == 0:
            await self.observe()
            raise PlaywrightError("the page changed; run observe again")
        return loc

    def _id_for(self, el):
        for q in self.questions.values():
            if q.get("_el") is el or el in (q.get("_els") or []):
                return q["id"]
        for a in self.actions.values():
            if a["_el"] is el:
                return a["id"]
        return el["element_id"]

    @staticmethod
    def _with_sublabel(el, q, elements):
        """Several fields under one question (street / city / ZIP): add each field's own label."""
        field = el.get("field") or {}
        col = field.get("column_header")
        same_col = [e for e in elements if col and (e.get("field") or {}).get("column_header") == col]
        if len(same_col) > 1:                                         # a grid: column header + row number
            return f"{col} (row {same_col.index(el) + 1})"
        siblings = [e for e in elements if (e.get("field") or {}).get("question") == field.get("question") and e is not el]
        if not field.get("question") or not siblings:
            return q
        attrs = el["_raw"]["attrs"]
        own = next((x for x in (el.get("label") if el.get("label_source") not in ("none", "id", "name") else None,
                                attrs.get("placeholder"), attrs.get("name")) if x and x != q), None)
        if not own:
            own = f"field {1 + [e for e in elements if (e.get('field') or {}).get('question') == field.get('question')].index(el)}"
        return f"{q} — {own}"

    def _kind(self, el):
        t = el["object_type"]
        attrs = el["_raw"]["attrs"]
        if t == "combobox" or attrs.get("aria_autocomplete") or attrs.get("aria_haspopup") == "listbox":
            return "dropdown (type to search, then pick)"
        ph = (attrs.get("placeholder") or "").upper()
        if "MM" in ph and "DD" in ph:
            return f"date ({attrs.get('placeholder')})"
        return {"text_input": "text", "textarea": "long text", "select": "dropdown", "checkbox": "checkbox",
                "date_input": "date", "range": "slider"}.get(t, t)

    def _current_value(self, el):
        s = el.get("state") or {}
        if el["object_type"] == "checkbox":
            return s.get("checked")
        if el["object_type"] == "select":
            return next((o["text"] for o in el.get("options") or [] if o["selected"]), None)
        return s.get("value") or None

    def _value_matches(self, q, value):
        now = q.get("value")
        if q["kind"] == "choice":
            b = as_bool(value)
            want = ("Yes" if b else "No") if b is not None and any(probe.norm(o) in ("yes", "no") for o in q["options"]) else value
            return now is not None and match_score(now, want) >= 200
        if isinstance(value, bool):
            return now == value
        if now is None:
            return False
        digits = lambda s: re.sub(r"\D", "", str(s))
        iso = self._iso_date(value)
        if iso and digits(now) in (iso[5:7] + iso[8:10] + iso[:4], iso.replace("-", "")):
            return True                                          # "2026-10-01" shown as 10/01/2026
        return match_score(now, value) >= 200 or (digits(value) and digits(now) == digits(value)) or \
            probe.norm(str(now)).replace(",", "") == probe.norm(str(value)).replace(",", "")

    @staticmethod
    def _iso_date(text):
        m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", str(text).strip())
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else None

    @staticmethod
    def _render_observation(o):
        lines = [f"# {o['title']}", o["url"]]
        if o["headings"]:
            lines.append("Headings: " + " | ".join(o["headings"][:12]))
        for m in o["messages"]:
            lines.append(f"⚠ {m[:300]}")
        if o["screenshot"]:
            lines.append(f"Screenshot: {o['screenshot']}")
        lines.append(f"\n## Questions ({len(o['questions'])})   ✱ required")
        for q in o["questions"]:
            v = "—" if q["value"] in (None, "") else json.dumps(q["value"], ensure_ascii=False)
            opts = f"  options: {' | '.join(q['options'][:12])}" if q.get("options") else ""
            msg = f"  ⚠ {q['message']}" if q.get("message") else ""
            lines.append(f"{q['id']:<42} {'✱' if q['required'] else ' '} {q['kind']:<36} = {v}{opts}{msg}")
            lines.append(f"{'':<44}“{q['question'][:110]}”")
        lines.append(f"\n## Actions ({len(o['actions'])})")
        for a in o["actions"]:
            lines.append(f"{a['id']:<42} {a['kind']:<10} {'(disabled) ' if a['disabled'] else ''}{a['label'][:70]}")
        return "\n".join(lines)

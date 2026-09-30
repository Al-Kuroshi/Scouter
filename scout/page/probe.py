"""Human-style behaviour probes.

Every element gets the same treatment a person would give it, using only the mouse and keyboard:

    1. hover      move the mouse onto it           -> does it highlight? does a tooltip/menu appear?
    2. click      click its centre                 -> navigation, new tab, dialog, a panel/list appearing,
                                                      a text cursor (it accepts typing), a state toggle
    3. type       (only if it took keyboard focus) -> does a list appear or filter? is the text reformatted?
    4. escape     press Escape                     -> does the list close? is the typed text kept?
    5. choose     click the first item that appeared (only when that can be undone)
    6. leave      move away and blur               -> is free text kept? does a validation message appear?

Nothing here depends on a UI library, ARIA roles or class names. "What appeared" is found by
marking every visible element before an action and listing the visible ones that aren't marked
after it. Behaviour is then described from those observations.

After probing, every form field on the page is put back the way it was, using the same
mouse-and-keyboard actions. Changes that can't be undone that way (filling an empty list-only
field, answering a Yes/No question that had no answer) are never committed.
"""
import re

from playwright.async_api import Error as PlaywrightError

from scout.page import imaging
from scout.vision import ocr

# --- page scripts --------------------------------------------------------------------------------

# Mark every currently visible element with a generation number.
MARK_JS = """(gen) => {
  const vis = (e) => { const r = e.getBoundingClientRect();
    return r.width > 1 && r.height > 1 && (!e.checkVisibility || e.checkVisibility({ visibilityProperty: true, opacityProperty: true })); };
  const stack = [document.body];
  let n = 0;
  while (stack.length && n < 60000) {
    const e = stack.pop(); n++;
    if (e.checkVisibility && !e.checkVisibility()) continue;   // display:none subtree: nothing inside is visible
    if (vis(e)) {
      // Also note whether it is really reachable (not clipped/covered): a collapsed list is "visible" but
      // unreachable until it opens.
      let tag = gen;
      const r = e.getBoundingClientRect();
      const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
      if (cx >= 0 && cy >= 0 && cx < innerWidth && cy < innerHeight) {
        const hit = document.elementFromPoint(cx, cy);
        tag += (hit && (hit === e || e.contains(hit))) ? ':h' : ':c';
      }
      e.setAttribute('data-scout-seen', tag);
    }
    for (let i = e.children.length - 1; i >= 0; i--) stack.push(e.children[i]);
    if (e.shadowRoot) for (const k of e.shadowRoot.children) stack.push(k);
  }
  return n;
}"""

# Visible elements that weren't marked: group them into regions (outermost new elements) and list the
# clickable-looking leaf items inside each region, tagging them so Python can click them by position.
NEW_CONTENT_JS = """([gen, selfTmp]) => {
  const vis = (e) => { const r = e.getBoundingClientRect();
    return r.width > 1 && r.height > 1 && (!e.checkVisibility || e.checkVisibility({ visibilityProperty: true, opacityProperty: true })); };
  const self = selfTmp ? document.querySelector(`[data-scout-tmp="${selfTmp}"]`) : null;
  const fresh = [];
  const stack = [document.body];
  while (stack.length && fresh.length < 3000) {
    const e = stack.pop();
    if (e.hasAttribute('data-scout-ignore')) continue;
    if (e.checkVisibility && !e.checkVisibility()) continue;   // display:none subtree
    if (!vis(e)) {                                             // zero-size wrapper: its children may still show
      for (let i = e.children.length - 1; i >= 0; i--) stack.push(e.children[i]);
      if (e.shadowRoot) for (const k of e.shadowRoot.children) stack.push(k);
      continue;
    }
    const seen = e.getAttribute('data-scout-seen') || '';
    const seenGen = seen.split(':')[0];
    let revealed = false;
    if (seenGen === gen && seen.endsWith(':c')) {             // was clipped/covered: is it reachable now?
      const r = e.getBoundingClientRect();
      const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
      const hit = (cx >= 0 && cy >= 0 && cx < innerWidth && cy < innerHeight) ? document.elementFromPoint(cx, cy) : null;
      revealed = !!hit && (hit === e || e.contains(hit)) && r.width * r.height >= 64 && !(self && (self === e || self.contains(e) || e.contains(self)));
    }
    if ((seenGen !== gen || revealed) && !(self && (self === e || self.contains(e)))) { fresh.push(e); continue; }
    for (let i = e.children.length - 1; i >= 0; i--) stack.push(e.children[i]);
    if (e.shadowRoot) for (const k of e.shadowRoot.children) stack.push(k);
  }
  window.__scoutItemSeq = window.__scoutItemSeq || 0;
  const norm = (s) => (s || '').replace(/\\s+/g, ' ').trim();
  const box = (r) => ({ x: Math.round(r.left), y: Math.round(r.top), width: Math.round(r.width), height: Math.round(r.height) });
  const clickish = (e) => ['LI', 'A', 'BUTTON', 'OPTION', 'TD'].includes(e.tagName) || e.hasAttribute('role') ||
                          e.hasAttribute('tabindex') || getComputedStyle(e).cursor === 'pointer';
  const regions = fresh.filter((e) => { const r = e.getBoundingClientRect(); return r.width * r.height >= 64; }).map((region) => {
    let items = [...region.querySelectorAll('*')].filter((e) => vis(e) && clickish(e) && norm(e.innerText).length <= 120);
    // Innermost clickable that has text; a menu link's arrow icon must not stand in for the link itself.
    const named = items.filter((e) => norm(e.innerText || e.getAttribute('aria-label')));
    if (named.length) items = named;
    items = items.filter((e) => !items.some((o) => o !== e && e.contains(o)));      // leaf-most
    // A multi-line option (e.g. "1111 21st St" / "Sacramento, CA 95811") is one item: use the option itself.
    const OPTION = '[role=option],[role=menuitem],[role=treeitem],li,a[href],button';
    items = [...new Set(items.map((e) => { const o = e.closest(OPTION); return o && region.contains(o) ? o : e; }))];
    items = items.filter((e) => !items.some((o) => o !== e && o.contains(e)));      // outermost option wins
    if (!items.length && clickish(region)) items = [region];
    const tagged = items.slice(0, 200).map((e) => {
      const id = 'i' + (++window.__scoutItemSeq);
      e.setAttribute('data-scout-item', id);
      const link = e.closest('a[href]');
      return { id, text: norm(e.innerText || e.getAttribute('aria-label') || ''), box: box(e.getBoundingClientRect()),
               tag: e.tagName.toLowerCase(), role: e.getAttribute('role'), href: link ? link.href : null };
    });
    const r = region.getBoundingClientRect();
    return { box: box(r), text: norm(region.innerText).slice(0, 300), item_count: items.length, items: tagged,
             fixed: getComputedStyle(region).position === 'fixed' };
  });
  return regions.sort((a, b) => b.item_count - a.item_count || b.box.width * b.box.height - a.box.width * a.box.height);
}"""

# Generic state of one element: value, checked/pressed/selected/expanded, class list and short text.
ELEMENT_STATE_JS = """e => {
  const t = (e.tagName === 'LABEL' && e.control) ? e.control : e;
  return {
    value: ('value' in t && t.type !== 'password') ? String(t.value) : null,
    checked: ('checked' in t && (t.type === 'checkbox' || t.type === 'radio')) ? t.checked : null,
    aria: ['aria-pressed', 'aria-checked', 'aria-selected', 'aria-expanded'].map(a => e.getAttribute(a)).join('|'),
    cls: String(e.className && e.className.baseVal !== undefined ? e.className.baseVal : e.className || ''),
    text: (e.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 120),
  };
}"""

FOCUS_JS = """e => {
  let a = document.activeElement;
  while (a && a.shadowRoot && a.shadowRoot.activeElement) a = a.shadowRoot.activeElement;
  if (!a || a === document.body) return { focused: false, editable: false };
  const editable = a.isContentEditable || (a.tagName === 'TEXTAREA') ||
    (a.tagName === 'INPUT' && !['button', 'submit', 'reset', 'checkbox', 'radio', 'range', 'color', 'file', 'image'].includes(a.type));
  return { focused: a === e || e.contains(a) || (e.control === a), editable, tag: a.tagName.toLowerCase() };
}"""

# Every tagged form-ish field: what a person would see as its value.
FIELDS_JS = """() => {
  const out = {};
  const isField = (e) => ['INPUT', 'TEXTAREA', 'SELECT'].includes(e.tagName) || e.hasAttribute('aria-pressed') ||
    ['combobox', 'checkbox', 'radio', 'switch'].includes(e.getAttribute('role'));
  document.querySelectorAll('[data-scout-tmp]').forEach((e) => {
    if (!isField(e) || e.type === 'file' || e.type === 'password' || e.type === 'hidden') return;
    const box = e.parentElement && e.parentElement.parentElement;
    out[e.getAttribute('data-scout-tmp')] = {
      value: 'value' in e ? String(e.value) : null,
      checked: ('checked' in e && (e.type === 'checkbox' || e.type === 'radio')) ? e.checked : e.getAttribute('aria-checked'),
      pressed: e.getAttribute('aria-pressed'),
      text: box ? (box.innerText || '').replace(/\\s+/g, ' ').trim().slice(0, 200) : null,
      bad: !!(e.validity && e.validity.badInput),
    };
  });
  return out;
}"""

# A toggle/radio-like group with nothing selected can't be returned to "nothing selected" by clicking.
UNSET_GROUP_JS = """e => {
  if (e.type === 'radio' && e.name) {
    const root = e.form || document;
    return ![...root.querySelectorAll(`input[type=radio][name="${CSS.escape(e.name)}"]`)].some(r => r.checked);
  }
  const attr = e.hasAttribute('aria-pressed') ? 'aria-pressed' : (e.getAttribute('role') === 'radio' ? 'aria-checked' : null);
  if (!attr) return false;
  const group = e.closest('[role=group],[role=radiogroup]') || e.parentElement;
  return ![...group.querySelectorAll(`[${attr}]`)].some(b => b.getAttribute(attr) === 'true');
}"""

BLUR_JS = "() => { let a = document.activeElement; if (a && a.blur) a.blur(); }"
SCROLL_POS_JS = """() => { const s = document.querySelector('[data-scout-scroller]');
  return [window.scrollX, window.scrollY, s ? s.scrollTop : 0, location.hash]; }"""


def norm(s):
    return re.sub(r"\s+", " ", (s or "")).strip().lower()


TEXT_ENTRY = {"text_input", "textarea", "combobox", "date_input", "select"}
FIELD_TYPES = {"text_input", "textarea", "combobox", "select", "date_input", "checkbox", "radio", "toggle_button", "range"}


def is_field(el):
    return el["object_type"] in FIELD_TYPES or bool((el.get("field") or {}).get("question"))


def probe_kind(el):
    """Every element can be probed; is_field() decides the safety rules."""
    return el["object_type"]


def probe_text_for(el, original):
    raw = el["_raw"]
    ph = (raw["attrs"].get("placeholder") or "").upper()
    typ = raw.get("type") or ""
    if typ in ("date", "datetime-local") or ("MM" in ph and "DD" in ph):
        return "01152030"
    if ph.strip() == "YYYY":
        return "2020"
    if typ == "number" or (original and re.fullmatch(r"[\d,.$ ]+", original)):
        return "5"
    if original:
        return original[:1] if len(original) <= 3 else original[:4]     # 4 chars: enough for most autocompletes
    return "a"


def _diff(before, after):
    changed = {}
    for key, b in before.items():
        a = after.get(key)
        if a is None:
            continue
        fields = [f for f in ("value", "checked", "pressed", "text", "bad") if b.get(f) != a.get(f)]
        if fields:
            changed[key] = fields
    return changed


def _looks_like_calendar(region):
    texts = [i["text"] for i in region["items"]]
    days = [t for t in texts if re.fullmatch(r"\d{1,2}", t) and 1 <= int(t) <= 31]
    return len(days) >= 20


class Prober:
    """Runs human-style probes on one page for a Scout instance (uses its page, screenshots, reset)."""

    def __init__(self, scout):
        self.s = scout
        self.page = scout.page
        self.baseline = None      # tmp -> field state, taken before any probing
        self.writes = []          # requests that change data on the site, during the current probe
        self.gen = 0
        self.nav_requests = None  # main-frame navigations started while a click is being observed
        scout.page.on("request", self._on_request)

    def _on_request(self, request):
        if self.nav_requests is not None and request.is_navigation_request() and request.frame == self.page.main_frame:
            self.nav_requests.append(request.url)

    # ------------------------------------------------------------ observation helpers

    async def mark(self):
        self.gen += 1
        try:
            await self.page.evaluate(MARK_JS, str(self.gen))
        except PlaywrightError:
            pass
        return str(self.gen)

    async def appeared(self, gen, tmp):
        try:
            regions = await self.page.evaluate(NEW_CONTENT_JS, [gen, tmp])
        except PlaywrightError:
            return []
        for r in regions:                                   # read unlabeled items off the screen
            blank = [i for i in r["items"][:12] if not i["text"]]
            if blank:
                shot = imaging.load(await self.page.screenshot())
                for i in blank:
                    i["text"] = ocr.read_text(imaging.crop(shot, i["box"], pad=2)) or ""
                    i["text_source"] = "ocr"
        return regions

    async def element_state(self, loc):
        try:
            return await loc.evaluate(ELEMENT_STATE_JS, timeout=2000)
        except PlaywrightError:
            return None

    async def focus_state(self, loc):
        try:
            return await loc.evaluate(FOCUS_JS, timeout=2000)
        except PlaywrightError:
            return {"focused": False, "editable": False}

    async def fields(self):
        try:
            return await self.page.evaluate(FIELDS_JS)
        except PlaywrightError:
            return {}

    async def centre(self, loc):
        try:
            b = await loc.bounding_box(timeout=2000)
        except PlaywrightError:
            return None, None
        if not b:
            return None, None
        return (b["x"] + b["width"] / 2, b["y"] + b["height"] / 2), {k: round(v) for k, v in b.items()}

    async def frame(self, stem, step, box, regions, note, observations):
        png = await self.page.screenshot()
        outlines = [(box, (255, 0, 80))] if box else []
        outlines += [(r["box"], (37, 99, 235)) for r in regions[:3]]
        name = f"{stem}_{step}.png"
        imaging.outline(png, outlines, self.s.shots / name)
        observations.append({"step": step, "image": f"interactions/{name}", "note": note})
        return png

    async def leave(self):
        await self.page.keyboard.press("Escape")
        await self.page.wait_for_timeout(150)
        try:
            await self.page.mouse.move(2, 2)
            await self.page.evaluate(BLUR_JS)
        except PlaywrightError:
            pass
        await self.page.wait_for_timeout(400)

    # ------------------------------------------------------------ the probe

    async def probe(self, el, loc, stem):
        page = self.page
        self._pending_hover_items, self._pending_hover_png = [], None
        frames, ev = [], {}
        start_writes = len(self.writes)
        point, box = await self.centre(loc)
        if point is None:
            return {"kind": "not_visible", "evidence": {}, "frames": [], "saves": [], "_last_png": None}
        if el["tag"] == "input" and (el.get("type") or "") in ("date", "datetime-local", "time", "month", "week"):
            point = (box["x"] + 10, point[1])                   # a person clicks the first segment (month)
        tmp = self.s.runtime[el["element_id"]][1]
        state0 = await self.element_state(loc)
        original_value = (state0 or {}).get("value")
        ev["already_active"] = bool(state0) and (
            "true" in (state0.get("aria") or "").split("|")[:3] or
            bool(re.search(r"(^|[\s_-])(active|selected|current|is-active|is-selected)($|[\s_-])", state0.get("cls") or "", re.I)))
        ev["original_value"] = original_value
        url0 = page.url
        before_png = await page.screenshot()
        message0 = await self._message_near(loc) if is_field(el) else None

        # 1. Hover.
        gen = await self.mark()
        await page.mouse.move(point[0], point[1], steps=6)
        await page.wait_for_timeout(600)
        hover_png = await self.frame(stem, "1_hover", box, [], "mouse over it", frames)
        hovered = await self.appeared(gen, tmp)
        ev["hover_highlights"] = (imaging.region_diff(before_png, hover_png, box) or 0) > 0.05
        ev["hover_shows"] = [self._region_summary(r) for r in hovered[:2]] or None
        hover_items = []
        if hovered and hovered[0]["item_count"] >= 1:
            pos = await self._scroll_pos() or [0, 0, 0, ""]
            hover_items = [dict(i, page_offset=[pos[0], pos[1]]) for i in hovered[0]["items"] if i["text"]]
        if hovered:
            frames[-1]["note"] += f" · shows {self._region_phrase(hovered[0])}"
            imaging.outline(hover_png, [(box, (255, 0, 80))] + [(r["box"], (37, 99, 235)) for r in hovered[:2]],
                            self.s.shots / f"{stem}_1_hover.png")

        self._pending_hover_items, self._pending_hover_png = hover_items, hover_png

        # 2. Click.
        unset_group = await self._unset_group(loc)
        if unset_group and not self.s.args.allow_unrestorable:
            ev["click_skipped"] = "nothing in its group is selected yet, so a click could not be undone"
            return self._result(el, ev, frames, start_writes, None)
        gen = await self.mark()
        fp0 = await self.s._page_fingerprint()
        pos0 = await self._scroll_pos()
        self.s.events = {"dialogs": [], "downloads": [], "pages": []}
        self.nav_requests = []
        try:
            await page.mouse.click(point[0], point[1])
        except PlaywrightError as e:
            ev["click_error"] = str(e).splitlines()[0][:200]
        await self.s._settle(self.s.args.settle_ms)
        # A mouse click doesn't wait for what it starts: slow navigations and file downloads can begin late.
        for _ in range(10):
            if self.nav_requests or any(self.s.events.values()) or page.url.split("#")[0] != url0.split("#")[0]:
                break
            await page.wait_for_timeout(300)
        if self.nav_requests and page.url.split("#")[0] == url0.split("#")[0]:
            # A navigation started: wait until the page changes, or it turns out to be a file download.
            for _ in range(int(self.s.args.load_timeout * 4)):
                if page.url.split("#")[0] != url0.split("#")[0] or self.s.events["downloads"]:
                    break
                await page.wait_for_timeout(250)
        nav_started, self.nav_requests = self.nav_requests, None
        events, self.s.events = self.s.events, None
        if events["downloads"] and page.url.split("#")[0] == url0.split("#")[0]:
            nav_started = []                                   # the "navigation" was a file download
        if page.url.split("#")[0] != url0.split("#")[0] or \
                any(u.split("#")[0] != url0.split("#")[0] for u in nav_started):
            ev["navigates_to"] = page.url if page.url.split("#")[0] != url0.split("#")[0] else nav_started[-1]
            await self.frame(stem, "2_click", None, [], f"click goes to {page.url}", frames)
            return self._result(el, ev, frames, start_writes, None, navigated=True)
        ev["opens_tab"] = [p.url for p in events["pages"]] or None
        ev["browser_dialog"] = [d["message"] for d in events["dialogs"]] or None
        ev["download"] = [d["filename"] for d in events["downloads"]] or None
        clicked = await self.appeared(gen, tmp)
        focus = await self.focus_state(loc)
        state1 = await self.element_state(loc)
        click_png = await page.screenshot()
        fp1 = await self.s._page_fingerprint()
        pos1 = await self._scroll_pos()
        ratio, region = imaging.pixel_diff(hover_png, click_png)
        _, box1 = await self.centre(loc)
        local = imaging.region_diff(hover_png, click_png, box1 or box) if (box1 or box) else None
        ev["content_changed"] = fp1["hash"] != fp0["hash"]
        ev["changed_region"] = region if ratio > self.s.visual_threshold else None
        ev["appearance_changed"] = (local or 0) > 0.1
        if state0 and state1 and state0.get("text") != state1.get("text"):
            ev["text_changed"] = [state0.get("text"), state1.get("text")]
        if pos1 != pos0:
            ev["scrolled_to"] = pos1[3] or "another part of the page"
        ev["click_shows"] = [self._region_summary(r) for r in clicked[:2]] or None
        ev["accepts_typing"] = bool(focus.get("focused") and focus.get("editable"))
        ev["state_change"] = self._state_change(state0, state1)
        note = "clicked it"
        if clicked:
            note += f" · {self._region_phrase(clicked[0])} appeared"
        if ev["accepts_typing"]:
            note += " · text cursor in the field"
        last_png = await self.frame(stem, "2_click", box, clicked, note, frames)
        lists = [r for r in clicked if r["item_count"] >= 2]
        if el["tag"] == "select":
            await page.keyboard.press("Escape")
            await loc.focus()
            await page.keyboard.press("ArrowDown")
            await page.wait_for_timeout(500)
            after = await self.element_state(loc)
            ev["keyboard_changes_value"] = [state0.get("value"), (after or {}).get("value")] \
                if after and after.get("value") != state0.get("value") else None
            ev["native_options"] = [o["text"] for o in (el.get("options") or [])][:10]
            last_png = await self.frame(stem, "3_arrow_down", box, [], "pressed ↓ (the browser draws this list itself)", frames)
        # sliders: drag
        if not ev["accepts_typing"] and not clicked and box and box["width"] > 3 * box["height"] and \
                (el.get("type") == "range" or el.get("role") == "slider" or el["object_type"] == "range"):
            before_v = (await self.element_state(loc) or {}).get("value")
            await page.mouse.move(point[0], point[1])
            await page.mouse.down()
            await page.mouse.move(point[0] + box["width"] * 0.3, point[1], steps=8)
            await page.mouse.up()
            await page.wait_for_timeout(400)
            after_v = (await self.element_state(loc) or {}).get("value")
            ev["drag_changes_value"] = [before_v, after_v] if after_v != before_v else None
            last_png = await self.frame(stem, "3_dragged", box, [], "dragged it to the right", frames)

        # 3/4. Type, then Escape (only if it took keyboard focus).
        typed_regions = []
        if ev["accepts_typing"] and lists and not original_value and is_field(el) and not self.s.args.allow_unrestorable:
            # Empty field with a list: typing then leaving can auto-select the first match, which can't be undone.
            ev["typing_skipped"] = "the field is empty and opens a list; typing could auto-select an item that can't be removed"
        elif ev["accepts_typing"]:
            text = probe_text_for(el, original_value)
            gen_t = await self.mark() if not lists else gen
            await page.keyboard.press("Control+A")
            await page.keyboard.type(text, delay=90)
            await page.wait_for_timeout(1000)
            typed_regions = await self.appeared(gen_t, tmp) if not lists else await self.appeared(gen, tmp)
            ev["typed"] = text
            ev["value_after_typing"] = (await self.element_state(loc) or {}).get("value")
            ev["items_after_typing"] = max([r["item_count"] for r in typed_regions] or [0])
            ev["typing_shows"] = [self._region_summary(r) for r in typed_regions[:1]] or None
            last_png = await self.frame(stem, "3_typed", box, typed_regions, f'typed "{text}"', frames)
            await page.keyboard.press("Escape")
            await page.wait_for_timeout(500)
            after_esc = await self.appeared(gen, tmp)
            ev["escape_closes_list"] = bool(typed_regions or lists) and not any(r["item_count"] >= 2 for r in after_esc)
            ev["value_after_escape"] = (await self.element_state(loc) or {}).get("value")
            await self.frame(stem, "4_escape", box, after_esc, "pressed Escape", frames)

        # 5. Choose the first item of a list that appeared, if that can be undone.
        choices = lists or [r for r in typed_regions if r["item_count"] >= 2]
        if choices and self._can_commit_choice(el, original_value):
            region = choices[0]
            if not any(r["item_count"] >= 2 for r in await self.appeared(gen, tmp)):   # list closed: reopen it
                await page.mouse.click(point[0], point[1])
                await page.wait_for_timeout(800)
                if ev.get("typed") and not lists:
                    await page.keyboard.press("Control+A")
                    await page.keyboard.type(ev["typed"], delay=90)
                    await page.wait_for_timeout(1000)
                reopened = [r for r in await self.appeared(gen, tmp) if r["item_count"] >= 2]
                region = reopened[0] if reopened else None
            item = next((i for i in (region or {}).get("items", []) if i["text"]), None)
            if item:
                gen_c = await self.mark()
                ib = item["box"]
                await page.mouse.move(ib["x"] + ib["width"] / 2, ib["y"] + ib["height"] / 2, steps=4)
                await page.mouse.click(ib["x"] + ib["width"] / 2, ib["y"] + ib["height"] / 2)
                await page.wait_for_timeout(800)
                state2 = await self.element_state(loc)
                ev["chose"] = item["text"]
                ev["value_after_choosing"] = (state2 or {}).get("value")
                ev["field_text_after_choosing"] = (state2 or {}).get("text")
                ev["choosing_reveals"] = [self._region_summary(r) for r in (await self.appeared(gen_c, tmp))[:3]] or None
                last_png = await self.frame(stem, "5_chose", box, [], f'chose "{item["text"]}"', frames)
        elif choices:
            ev["choose_skipped"] = ("menu items are commands, so none was chosen" if not is_field(el) else
                                    "the field started empty, so a choice could not be undone")

        # 6. Leave.
        await self.leave()
        state3 = await self.element_state(loc)
        ev["value_after_leaving"] = (state3 or {}).get("value")
        if ev["accepts_typing"] and ev.get("typed") and not ev.get("chose"):
            ev["keeps_free_text"] = norm(ev["value_after_leaving"]) == norm(ev["value_after_typing"])
        if is_field(el):
            message = await self._message_near(loc)
            if message and message != message0:
                ev["message_after"] = message                     # e.g. "Required" appearing after leaving
        return self._result(el, ev, frames, start_writes, last_png)

    # ------------------------------------------------------------ interpretation

    @staticmethod
    def _region_summary(r):
        return {"item_count": r["item_count"], "items": [i["text"] for i in r["items"][:10]],
                "text": r["text"][:160], "box": r["box"], "calendar": _looks_like_calendar(r)}

    @staticmethod
    def _region_phrase(r):
        if _looks_like_calendar(r):
            return "a calendar"
        if r["item_count"] >= 2:
            return f"a list of {r['item_count']} items"
        return f'a panel "{r["text"][:40]}"' if r["text"] else "a panel"

    @staticmethod
    def _state_change(a, b):
        if not a or not b:
            return None
        changed = {k: [a[k], b[k]] for k in ("value", "checked", "aria") if a.get(k) != b.get(k)}
        if a.get("cls") != b.get("cls"):
            added = set(b["cls"].split()) - set(a["cls"].split())
            removed = set(a["cls"].split()) - set(b["cls"].split())
            flags = [c for c in added | removed if re.search(r"(selected|active|checked|pressed|open|expanded|on)\b", c, re.I)]
            if flags:
                changed["class"] = sorted(flags)
        return changed or None

    async def _scroll_pos(self):
        try:
            return await self.page.evaluate(SCROLL_POS_JS)
        except PlaywrightError:
            return None

    async def _unset_group(self, loc):
        try:
            return await loc.evaluate(UNSET_GROUP_JS, timeout=2000)
        except PlaywrightError:
            return False

    def _can_commit_choice(self, el, original_value):
        """Choosing a list item is only done for fields, and only when the original value can be re-chosen.
        Items in menus opened by buttons are never chosen: they can be commands (delete, share, ...)."""
        if not is_field(el):
            return False
        return self.s.args.allow_unrestorable or bool(original_value)

    async def _message_near(self, loc):
        try:
            return await loc.evaluate("""e => {
              for (let a = e, d = 0; a && d < 6; a = a.parentElement, d++) {
                for (let s = a.nextElementSibling; s; s = s.nextElementSibling) {
                  if (s.querySelector && s.querySelector('input,textarea,select,button')) break;
                  const t = (s.innerText || '').trim();
                  if (t && t.length <= 120) return t;
                }
              }
              return null; }""", timeout=2000)
        except PlaywrightError:
            return None

    def _result(self, el, ev, frames, start_writes, last_png, navigated=False):
        kind = behaviour(ev)
        return {"kind": kind, "evidence": ev, "frames": frames, "saves": sorted(set(self.writes[start_writes:])),
                "_last_png": last_png, "_navigated": navigated,
                "_hover_items": getattr(self, "_pending_hover_items", []),
                "_hover_png": getattr(self, "_pending_hover_png", None)}

    # ------------------------------------------------------------ restore

    async def set_text(self, loc, target, context=()):
        """Types target into a field like a person, then picks the list item with that text if a list offers one.
        Several items can start with the target ("1 Market St Fort Kent, ME", "1 Market St San Francisco, CA");
        the one sharing the most words with the rest of the form's original values (context) wins."""
        point, _ = await self.centre(loc)
        if point is None:
            return
        gen = await self.mark()
        await self.page.mouse.click(point[0], point[1])
        await self.page.keyboard.press("Control+A")
        if target:
            await self.page.keyboard.type(target, delay=30)
        else:
            await self.page.keyboard.press("Backspace")
        await self.page.wait_for_timeout(900)
        if target:
            ctx_words = {w for v in context for w in re.findall(r"[a-z0-9]+", norm(v)) if len(w) > 1}
            for region in await self.appeared(gen, None):
                match = [i for i in region["items"] if norm(i["text"]) == norm(target)] or \
                        [i for i in region["items"] if norm(i["text"]).startswith(norm(target))]
                if match:
                    def score(i):
                        return len(set(re.findall(r"[a-z0-9]+", norm(i["text"]))) & ctx_words)
                    match.sort(key=score, reverse=True)
                    b = match[0]["box"]
                    await self.page.mouse.click(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)
                    await self.page.wait_for_timeout(500)
                    break
        await self.leave()

    async def restore(self, tmp_to_el):
        """Puts every field back to its baseline state. Returns the fields still different."""
        for _ in range(3):
            current = await self.fields()
            changed = _diff(self.baseline, current)
            if not changed:
                return {}
            order = sorted(changed, key=lambda k: 0 if self.baseline[k].get("pressed") == "true"
                           or self.baseline[k].get("checked") in (True, "true") else 1)
            for tmp in order:
                b, c = self.baseline[tmp], current.get(tmp) or {}
                loc = self.page.locator(f'[data-scout-tmp="{tmp}"]').first
                el = tmp_to_el.get(tmp)
                try:
                    point, _ = await self.centre(loc)
                    if point is None:
                        await loc.scroll_into_view_if_needed(timeout=2000)
                        point, _ = await self.centre(loc)
                    if c.get("bad") and not b.get("bad"):
                        await loc.fill(b.get("value") or "", timeout=3000)
                    elif b.get("pressed") is not None and b["pressed"] != c.get("pressed"):
                        await self.page.mouse.click(*point)
                    elif b.get("checked") in (True, False, "true", "false") and b["checked"] != c.get("checked"):
                        await self.page.mouse.click(*point)
                    elif el and el["object_type"] == "select":
                        # A native <select> opens an OS-level list the page can't see; use the keyboard.
                        await loc.focus()
                        await loc.select_option(value=b["value"], timeout=3000)
                    elif b.get("value") is not None and b["value"] != c.get("value"):
                        context = [v.get("value") for k, v in self.baseline.items() if k != tmp and v.get("value")]
                        await self.set_text(loc, b["value"], context)
                    elif b.get("text") != c.get("text"):
                        await self.page.mouse.click(*point)            # e.g. an extra chip: remove the last one
                        await self.page.keyboard.press("End")
                        await self.page.keyboard.press("Backspace")
                        await self.leave()
                except (PlaywrightError, TypeError):
                    pass
                await self.page.wait_for_timeout(250)
        return _diff(self.baseline, await self.fields())


# --- description ----------------------------------------------------------------------------------

def behaviour(ev):
    """A plain-language kind, decided only from what was observed."""
    if ev.get("click_skipped"):
        return "choice_button_unprobed"
    if ev.get("navigates_to"):
        return "navigates"
    if ev.get("opens_tab"):
        return "opens_new_tab"
    if ev.get("download"):
        return "downloads_file"
    if ev.get("browser_dialog"):
        return "shows_browser_dialog"
    shows = ev.get("click_shows") or []
    typed = ev.get("typing_shows") or []
    if any(r["calendar"] for r in shows + typed):
        return "date_picker"
    click_list = next((r for r in shows if r["item_count"] >= 2), None)
    if ev.get("accepts_typing"):
        if click_list and ev.get("items_after_typing") not in (None, click_list["item_count"]):
            return "searchable_dropdown"
        if click_list:
            return "dropdown_with_text_entry"
        if (ev.get("items_after_typing") or 0) >= 1:
            return "autocomplete"
        t, v = ev.get("typed") or "", ev.get("value_after_typing") or ""
        if v and norm(v) != norm(t):
            return "formatted_text_field"
        return "text_field"
    if ev.get("native_options") is not None:
        return "native_dropdown"
    if ev.get("drag_changes_value"):
        return "slider"
    if click_list:
        return "opens_list"
    if ev.get("state_change"):
        return "toggles_state"
    if shows:
        return "opens_panel"
    if ev.get("scrolled_to"):
        return "jumps_to_section"
    if ev.get("text_changed") or ev.get("content_changed"):
        return "changes_content"
    if ev.get("appearance_changed") or ev.get("changed_region"):
        return "changes_appearance"
    if ev.get("hover_shows"):
        return "hover_reveals"
    if ev.get("already_active"):
        return "already_selected"
    if ev.get("hover_highlights"):
        return "clickable_no_visible_effect"
    return "no_visible_effect"


WHAT = {
    "navigates": "link-like: clicking goes to another page",
    "opens_new_tab": "opens a new tab",
    "downloads_file": "starts a download",
    "shows_browser_dialog": "shows a browser alert/confirm",
    "date_picker": "date field: a calendar opens",
    "searchable_dropdown": "searchable dropdown: a list opens on click and typing filters it",
    "dropdown_with_text_entry": "dropdown: a list opens on click (typing is allowed but doesn't filter)",
    "autocomplete": "autocomplete: suggestions appear as you type",
    "formatted_text_field": "text field that reformats what you type",
    "text_field": "plain text field",
    "opens_list": "opens a list or menu of choices",
    "native_dropdown": "standard browser dropdown: the list is drawn by the browser; use ↓/↑ or type to choose",
    "slider": "slider: drag the handle (or use ←/→)",
    "jumps_to_section": "jumps to another part of the same page",
    "changes_content": "changes content on the page in place",
    "changes_appearance": "changes appearance only (e.g. colour/highlight)",
    "toggles_state": "toggle: clicking switches it on/off or selects it",
    "opens_panel": "opens a panel / dialog / popover",
    "hover_reveals": "hovering shows extra content",
    "already_selected": "already selected/current: clicking it changes nothing",
    "clickable_no_visible_effect": "reacts to hover, no visible effect on click",
    "no_visible_effect": "no visible effect",
    "choice_button_unprobed": "one answer of a choice group (not clicked: couldn't be undone)",
    "not_visible": "could not be brought on screen",
}


def summarise(el, result):
    kind, ev = result["kind"], result["evidence"]
    q = (el.get("field") or {}).get("question") or el.get("label") or el["object_type"]
    how = {
        "navigates": ["click it"],
        "searchable_dropdown": ["click it", "a list opens", "type to narrow it down", "click an item"],
        "dropdown_with_text_entry": ["click it", "a list opens", "click an item"],
        "autocomplete": ["click it", "type the first letters", "wait for suggestions", "click one"],
        "date_picker": ["click it", "pick a day in the calendar (or type the date)"],
        "formatted_text_field": ["click it", f'type digits only, e.g. "{ev.get("typed")}" became "{ev.get("value_after_typing")}"'],
        "text_field": ["click it", "type"],
        "opens_list": ["click it", "click an item in the list"],
        "toggles_state": ["click it"],
        "opens_panel": ["click it", "use the panel", "Escape or click outside to close"],
        "hover_reveals": ["move the mouse over it", "keep the mouse there", "move down onto an item and click it"],
    }.get(kind, [])
    notes = []
    if ev.get("text_changed"):
        notes.append(f'its text changed from "{ev["text_changed"][0]}" to "{ev["text_changed"][1]}"')
    if ev.get("native_options"):
        notes.append("options: " + ", ".join(ev["native_options"][:8]))
    if ev.get("drag_changes_value"):
        notes.append(f"dragging changed the value {ev['drag_changes_value'][0]} → {ev['drag_changes_value'][1]}")
    if ev.get("scrolled_to"):
        notes.append(f"scrolls to {ev['scrolled_to']}")
    if ev.get("browser_dialog"):
        notes.append(f'alert text: "{ev["browser_dialog"][0]}"')
    for r in (ev.get("click_shows") or ev.get("typing_shows") or [])[:1]:
        if r["items"]:
            n = r["item_count"]
            notes.append(f"{n} item{'s' if n != 1 else ''}: " + ", ".join(t for t in r["items"][:6] if t))
        elif r["text"]:
            notes.append(f'shows: "{r["text"][:100]}"')
    if ev.get("hover_shows"):
        h = ev["hover_shows"][0]
        items = [t for t in h["items"] if t]
        if len(items) >= 2:
            notes.append(f"hover opens a menu of {h['item_count']} items: " + ", ".join(items[:8])
                         + (" …" if h["item_count"] > 8 else ""))
        else:
            notes.append(f'hover shows: "{h["text"][:80]}"')
    if result.get("reveals_on_hover"):
        notes.append(f"its menu items are recorded as {result['reveals_on_hover'][0]}…{result['reveals_on_hover'][-1]}")
    if ev.get("keeps_free_text") is False:
        notes.append("free text is not kept: you must pick from the list")
    elif ev.get("keeps_free_text") and kind in ("searchable_dropdown", "autocomplete", "dropdown_with_text_entry"):
        notes.append("free text is kept even without picking")
    if ev.get("escape_closes_list"):
        notes.append("Escape closes the list")
    if ev.get("chose"):
        notes.append(f'choosing "{ev["chose"]}" set the field to "{ev.get("value_after_choosing") or ev.get("field_text_after_choosing")}"')
    if ev.get("choosing_reveals"):
        notes.append(f"choosing reveals {len(ev['choosing_reveals'])} new area(s)")
    if ev.get("typing_skipped"):
        notes.append("did not type: " + ev["typing_skipped"])
    if ev.get("choose_skipped"):
        notes.append("did not choose an item: " + ev["choose_skipped"])
    if ev.get("navigates_to"):
        notes.append(f"goes to {ev['navigates_to']}")
    if ev.get("message_after"):
        notes.append(f'afterwards the field shows "{ev["message_after"]}"')
    if result.get("saves"):
        notes.append("saves to the server immediately")
    if result.get("reveals"):
        notes.append(f"reveals {len(result['reveals'])} more control(s): " + ", ".join(result["reveals"][:4]))
    notes = [re.sub(r"\s+", " ", n) for n in notes]
    return {"question": q, "what": WHAT.get(kind, kind), "how": how, "notes": notes}

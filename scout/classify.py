"""Turns raw discovery data into an object type, a list of actions, and guardrail decisions."""
import datetime
import re

ROLE_TYPES = {
    "link": "link",
    "button": "button",
    "checkbox": "checkbox",
    "switch": "checkbox",
    "radio": "radio",
    "tab": "tab",
    "menuitem": "menu_item",
    "menuitemcheckbox": "menu_item",
    "menuitemradio": "menu_item",
    "option": "option",
    "combobox": "combobox",
    "listbox": "combobox",
    "slider": "range",
    "spinbutton": "text_input",
    "textbox": "text_input",
    "searchbox": "text_input",
    "treeitem": "disclosure",
}

INPUT_TYPES = {
    "checkbox": "checkbox",
    "radio": "radio",
    "range": "range",
    "file": "file_input",
    "date": "date_input",
    "datetime-local": "date_input",
    "month": "date_input",
    "week": "date_input",
    "time": "date_input",
    "button": "button",
    "submit": "button",
    "reset": "button",
    "image": "button",
    "color": "color_input",
}

# Implicit ARIA role per object type, used to build a Playwright role selector.
IMPLICIT_ROLE = {
    "link": "link",
    "button": "button",
    "disclosure": "button",
    "text_input": "textbox",
    "textarea": "textbox",
    "checkbox": "checkbox",
    "radio": "radio",
    "select": "combobox",
    "combobox": "combobox",
    "tab": "tab",
    "menu_item": "menuitem",
    "option": "option",
    "range": "slider",
}

DENY_RE = re.compile(
    r"\b(delete|remove|destroy|erase|pay|payment|buy|purchase|checkout|check out|place order|order now|"
    r"subscribe|unsubscribe|donate|send|log ?out|sign ?out|logout|signout|deactivate|"
    r"cancel (my )?(account|subscription|order)|close (my )?account|transfer|confirm purchase)\b",
    re.I,
)
CLEAR_RE = re.compile(r"^(clear|clear (all|field|input|text|selection|value)|reset|×|✕|✖|x)$", re.I)
# Links that hand off to another app or a file. javascript: and "#" links are NOT here: they are
# almost always UI triggers (menus, tabs) and get probed like buttons.
NON_HTTP_SCHEMES = ("mailto:", "tel:", "sms:", "data:", "blob:", "ftp:")


def object_type(c):
    tag, typ, role = c["tag"], (c.get("type") or ""), (c.get("role") or "")
    attrs = c["attrs"]
    if c.get("label_control"):
        ctl = c["label_control"]
        if ctl["type"] in ("checkbox", "radio"):
            return ctl["type"]
        return "button"
    if role in ("button", "") and attrs.get("aria_pressed") is not None:
        return "toggle_button"
    if role in ROLE_TYPES:
        t = ROLE_TYPES[role]
        if t == "button" and attrs.get("aria_expanded") is not None:
            return "disclosure"
        return t
    if tag == "select":
        return "select"
    if tag == "textarea" or "contenteditable" in c["signals"]:
        return "textarea"
    if tag == "input":
        return INPUT_TYPES.get(typ, "text_input")
    if tag == "a":
        return "link"
    if tag == "summary":
        return "disclosure"
    if attrs.get("aria_pressed") is not None and tag in ("button", "div", "span"):
        return "toggle_button"
    if tag == "button":
        return "disclosure" if attrs.get("aria_expanded") is not None else "button"
    if attrs.get("aria_expanded") is not None or attrs.get("aria_haspopup") not in (None, "false"):
        return "disclosure"
    if any(s.startswith(("listener:", "react:", "vue:")) for s in c["signals"]) or "cursor" in c["signals"]:
        return "clickable"
    return "focusable"


def text_value(c):
    typ = (c.get("type") or "").lower()
    attrs = c["attrs"]
    if typ == "email":
        return "test@example.com"
    if typ == "tel":
        return "5551234567"
    if typ == "url":
        return "https://example.com"
    if typ == "number":
        return attrs.get("min") or "42"
    if typ == "password":
        return "Scout-Test-123"
    if typ == "search":
        return "test search"
    return "scout test"


def date_value(c):
    today = datetime.date.today()
    typ = (c.get("type") or "").lower()
    return {
        "date": today.isoformat(),
        "datetime-local": f"{today.isoformat()}T12:00",
        "month": today.strftime("%Y-%m"),
        "week": f"{today.isocalendar()[0]}-W{today.isocalendar()[1]:02d}",
        "time": "12:00",
    }.get(typ, today.isoformat())


def range_value(c):
    attrs = c["attrs"]
    try:
        lo = float(attrs.get("min") or 0)
        hi = float(attrs.get("max") or 100)
    except ValueError:
        lo, hi = 0.0, 100.0
    # Three quarters of the way along, so the value differs from the usual midpoint default.
    v = lo + (hi - lo) * 0.75
    try:
        if c["state"].get("value") is not None and float(c["state"]["value"]) == v:
            v = lo
    except ValueError:
        pass
    return str(int(v)) if float(v).is_integer() else str(v)


def actions_for(el, max_select_options=3):
    """Returns [(action, value)] to try on an element."""
    t = el["object_type"]
    if t in ("text_input",):
        return [("type", text_value(el["_raw"]))]
    if t == "textarea":
        return [("type", "Scout test text")]
    if t == "select":
        opts = [o for o in (el.get("options") or []) if not o["disabled"] and not o["selected"]]
        return [("select", o["index"]) for o in opts[:max_select_options]]
    if t == "range":
        return [("set", range_value(el["_raw"]))]
    if t == "date_input":
        return [("fill", date_value(el["_raw"]))]
    if t == "file_input":
        return []
    if t == "focusable":
        return [("focus", None)]
    return [("click", None)]


_deny_cache = {}


def deny_pattern(words):
    """Compiles a comma-separated word list into a regex (None if empty)."""
    if words not in _deny_cache:
        parts = [re.escape(w.strip()) for w in (words or "").split(",") if w.strip()]
        _deny_cache[words] = re.compile(r"\b(" + "|".join(parts) + r")\b", re.I) if parts else None
    return _deny_cache[words]


def skip_reason(el, allow_submit=False, allow_destructive=False, extra_deny=None):
    """Returns why an element must not be interacted with, or None."""
    raw = el["_raw"]
    attrs = raw["attrs"]
    if raw["state"]["disabled"]:
        return "disabled"
    if el["object_type"] == "file_input":
        return "file_input"
    href = (attrs.get("href") or "").strip().lower()
    if href.startswith(NON_HTTP_SCHEMES):
        return "non_http_link"
    if attrs.get("download"):
        return "download_link"
    if not allow_destructive:
        haystack = " ".join(filter(None, [el.get("label"), attrs.get("id"), attrs.get("name"), href]))
        if DENY_RE.search(haystack):
            return "destructive_keyword"
    if extra_deny is not None:
        haystack = " ".join(filter(None, [el.get("label"), attrs.get("id"), attrs.get("name"), href]))
        if extra_deny.search(haystack):
            return "deny_keyword"
    # Buttons that clear a field (the "x" in a text box, "Clear", "Reset"): clearing can also wipe dependent
    # fields (an address clears city/state) and can be hard to put back, so they are not clicked by default.
    label = (el.get("label") or "").strip().lower()
    if not allow_destructive and el["object_type"] in ("button", "clickable"):
        if CLEAR_RE.match(label):
            return "clears_field"
        if raw.get("inside_field"):
            return "part_of_field"          # e.g. a dropdown's arrow: the field itself is probed instead
    form = raw.get("form")
    if not allow_submit and form and form["is_submit"] and form["method"] == "post":
        return "form_submit"
    return None


def selectors_for(el):
    raw = el["_raw"]
    attrs = raw["attrs"]
    test_id = None
    if attrs.get("test_id_attr"):
        test_id = f'[{attrs["test_id_attr"]}="{attrs["test_id"]}"]'
    role = raw.get("role") or IMPLICIT_ROLE.get(el["object_type"])
    role_sel = None
    if role and el.get("label"):
        name = el["label"][:80].replace('"', '\\"')
        role_sel = f'role={role}[name="{name}"]'
    return {
        "test_id": test_id,
        "id": f'#{attrs["id"]}' if attrs.get("id") else None,
        "role": role_sel,
        "css": raw["css_path"],
    }

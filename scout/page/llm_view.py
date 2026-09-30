"""Writes page.md: a compact, LLM-friendly view of a scout run.

page.json is the complete record for code. page.md is what an agent should read: one line per
control (id, what it is, what it does, whether it's allowed), and for probed form fields a short
card saying how the field really behaves and how to use it.
"""
from urllib.parse import urlparse

OUTCOME_PHRASES = {
    "modal_open": "opens a dialog",
    "expand_collapse": "expands / collapses content",
    "selection_change": "selects this tab/option",
    "value_change": "changes its value",
    "dom_change": "changes the page content",
    "visual_change": "visual change only",
    "no_change": "nothing visible happens",
    "in_page_anchor": "scrolls to a section of this page",
    "dialog": "shows a browser alert",
    "error": "could not be clicked",
    "stale": "could not be found again",
}


def _short_url(url, page_url):
    if not url:
        return ""
    u, p = urlparse(url), urlparse(page_url)
    if (u.scheme, u.netloc) == (p.scheme, p.netloc):
        return u.path + (f"?{u.query}" if u.query else "")
    return url


def _outcome_phrase(it, page_url):
    o, d = it["outcome"], it.get("outcome_detail") or {}
    if o == "navigation":
        return f"goes to {_short_url(d.get('destination_url'), page_url)}"
    if o == "new_tab":
        return f"opens a new tab: {_short_url(d.get('destination_url'), page_url)}"
    if o == "download":
        files = ", ".join(x.get("filename") or "" for x in d.get("downloads") or [])
        return f"downloads {files}".strip()
    if o == "dialog":
        return f'shows a browser alert: "{d.get("dialog_message", "")}"'
    phrase = OUTCOME_PHRASES.get(o, o)
    if d.get("revealed_elements"):
        phrase += f" (reveals {', '.join(d['revealed_elements'][:6])})"
    return phrase


def _name(el):
    field = el.get("field") or {}
    label = el.get("label") or ""
    q = field.get("question")
    if q and el["object_type"] in ("toggle_button", "radio", "checkbox") and label:
        return f'"{label}" for "{q}"'
    if q:
        return f'"{q}"' + (" *" if field.get("required") else "")
    return f'"{label}"' if label else "(no label)"


def _control_line(el, page_url):
    parts = [f"{el['element_id']:<9} {el['object_type']:<14} {_name(el)}"]
    if el.get("behavior"):
        return None                     # probed fields get a card instead
    if el.get("skip_reason"):
        reason = el["skip_reason"]
        parts.append("disabled" if reason == "disabled" else f"not tried ({reason.replace('_', ' ')})")
    elif el.get("interactions"):
        parts.append("→ " + "; ".join(_outcome_phrase(it, page_url) for it in el["interactions"]))
    elif el.get("revealed_by"):
        how = "hovering" if el.get("reveal_trigger") == "hover" else "using"
        parts.append(f"(appears after {how} {el['revealed_by']})" + (f" → {_short_url(el['href'], page_url)}" if el.get("href") else ""))
    return " · ".join(parts)


def _card(el):
    b = el["behavior"]
    s = b["summary"]
    field = el.get("field") or {}
    lines = [f"{el['element_id']}  {_name(el)}"]
    looks = {"combobox": "text field", "text_input": "text field", "textarea": "text box",
             "date_input": "date field", "toggle_button": "button", "select": "dropdown"}.get(el["object_type"], el["object_type"])
    lines.append(f"  looks like: {looks} · behaves as: {s['what']}")
    if s["how"]:
        lines.append("  how: " + " → ".join(s["how"]))
    for n in s["notes"]:
        lines.append(f"  note: {n}")
    if field.get("help"):
        lines.append(f"  help text: {field['help']}")
    ev = b.get("evidence") or {}
    if ev.get("original_value"):
        lines.append(f'  current value: "{ev["original_value"]}"')
    lines.append("  frames: " + " · ".join(f["image"] for f in b.get("frames") or []))
    return "\n".join(lines)


def render(page):
    s = page["summary"]
    out = [f"# {page.get('title') or 'Untitled page'}",
           f"{page['final_url']}",
           f"{s['elements']} controls · {s['skipped']} disabled or not tried · {s['revealed']} appear only after interacting"]
    if page.get("scroll_panel"):
        out.append("Note: the page scrolls an inner panel, not the window.")
    if page.get("page_dynamic"):
        out.append("Note: the page changes on its own (animations/live content).")
    out.append(f"Screenshot with element ids: {page['annotated_screenshot']}")

    probed = [el for el in page["elements"] if el.get("behavior")]
    if probed:
        out += ["", "## Controls (probed with mouse and keyboard: how each one really behaves)", ""]
        out += [_card(el) + "\n" for el in probed]

    rest = [el for el in page["elements"] if not el.get("behavior") and not el.get("revealed_by")]
    if rest:
        out += ["## Other controls", ""]
        groups = {}
        for el in rest:
            groups.setdefault((el.get("context") or {}).get("landmark") or "page", []).append(el)
        for landmark, els in groups.items():
            out.append(f"### {landmark}")
            out += [line for line in (_control_line(el, page["final_url"]) for el in els) if line]
            out.append("")

    revealed = [el for el in page["elements"] if el.get("revealed_by")]
    if revealed:
        out += ["## Appear after interacting", ""]
        out += [line for line in (_control_line(el, page["final_url"]) for el in revealed) if line]
        out.append("")

    check = page.get("restore_check")
    if check:
        out.append("## Restore check")
        if check.get("all_restored"):
            out.append("All probed fields were put back to their original values (verified after reloading the page).")
        else:
            out.append("Some fields differ from their original values after reloading:")
            out += [f"- {d['element_id']} {d.get('question') or ''}: was {d['before']!r}, now {d['after']!r}"
                    for d in check.get("differences", [])]
    return "\n".join(out).rstrip() + "\n"

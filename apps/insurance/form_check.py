"""Checks what a recipe run sees against the carrier's form map, and names what kind of failure a stop is.

Page check (every page the runner answers):
  mapped page      the form map has explored this page (URL fragment) and the questions overlap its known set
                   -> reports unexpected questions (not in the map at all), missing baseline questions,
                      and choice options that differ from the map
  unmapped variant the URL is mapped but the questions barely overlap (e.g. the contractor version of a page
                   explored with a restaurant) -> nothing to compare against yet
  unmapped page    the form map doesn't cover this URL yet

Failure types (from the runner's stop reason), each with what to do next:
  no_rule          a question no rule/fact covers          -> AI fallback answers it, rule saved for review
  not_advancing    Next didn't move on (answer rejected)   -> AI fallback looks at the page's errors
  action_missing   an expected button isn't there          -> retry once, then AI fallback (page changed?)
  timeout          waited too long for a page              -> retry (usually the site, not the form)
  option_missing   the wanted option/card isn't offered    -> AI fallback, check the fact / option list
  rule_error       a recipe expression failed              -> fix the recipe (a bug, not the site)
  review_warnings  the review page lists problems          -> AI fallback
  time_budget      the run took too long                   -> retry
  browser_error    the page navigated or crashed mid-step  -> retry
"""
import json
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent

FAILURES = [
    ("rule_error", r"^rule expression"),
    ("no_rule", r"required question with no rule"),
    ("not_advancing", r"did not advance"),
    ("option_missing", r"no card exactly matching|no option matching"),
    ("action_missing", r"^no action matching|^no enabled|^no question matching|click .* failed"),
    ("timeout", r"timed out|flow_loop timed out"),
    ("review_warnings", r"review page shows warnings"),
    ("time_budget", r"time budget exceeded|exceeded max_pages"),
]
NEXT_STEP = {"no_rule": "ai_fallback", "not_advancing": "ai_fallback", "option_missing": "ai_fallback",
             "review_warnings": "ai_fallback", "action_missing": "retry_then_ai", "timeout": "retry",
             "time_budget": "retry", "rule_error": "fix_recipe", "browser_error": "retry"}


def classify(message):
    for kind, pattern in FAILURES:
        if re.search(pattern, message, re.I):
            return kind
    return "other"


def load_map(recipe_path):
    p = HERE / "form_maps" / f"{Path(recipe_path).stem}.json"
    return json.loads(p.read_text()) if p.exists() else None


def _reveals(tries):
    for t in tries:
        for r in t.get("reveals", []):
            yield r
        for sub in (t.get("nested") or {}).values():
            yield from _reveals(sub.get("tries", []))


def base_text(q):
    return re.sub(r" #\d+$", "", q)                       # the explorer numbers repeated texts ("None of the above #2")


def known_questions(page):
    """Every question text the map knows for a page: baseline questions plus anything an answer can reveal."""
    known = {base_text(q["question"]): q for q in page.get("questions", [])}
    for b in page.get("branches", {}).values():
        for r in _reveals(b.get("tries", [])):
            known.setdefault(r["question"], r)
    return known


def page_for(fm, url):
    if not fm:
        return None, None
    for key, page in fm.get("pages", {}).items():
        if key in url:
            return key, page
    return None, None


def check_page(fm, url, questions):
    """Compares the questions on the current page with the map. Returns {status, page, findings}."""
    key, page = page_for(fm, url)
    if page is None:
        return {"status": "unmapped_page", "page": url.split("?")[0].rstrip("/").split("/")[-1], "findings": []}
    known = known_questions(page)
    seen = [q["question"] for q in questions]
    overlap = sum(q in known for q in seen) / max(len(seen), 1)
    if overlap < 0.3:
        return {"status": "unmapped_variant", "page": key, "overlap": round(overlap, 2), "findings": []}
    findings = [{"type": "unexpected_question", "severity": "warn", "question": q["question"], "kind": q["kind"],
                 "required": q["required"]} for q in questions if q["question"] not in known]
    hidden_by_branch = {h for b in page.get("branches", {}).values() for t in b.get("tries", []) for h in t.get("hides", [])}
    # a baseline question can be absent because an earlier page's answer removed it (no alcohol -> no liquor
    # questions), so this is information, not a sign the form changed
    findings += [{"type": "missing_question", "severity": "info", "question": base_text(q["question"])}
                 for q in page.get("questions", [])
                 if base_text(q["question"]) not in seen and q["question"] not in hidden_by_branch]
    for q in questions:
        k = known.get(q["question"])
        if k and q["kind"] == "choice" and k.get("options") and q.get("options") and k["options"] != q["options"]:
            findings.append({"type": "options_changed", "severity": "warn", "question": q["question"],
                             "map": k["options"], "now": q["options"]})
    return {"status": "mapped", "page": key, "findings": findings}


def diagnose(kind, message, question, page_check):
    """One line on what probably happened, using the map when the page is mapped."""
    if kind == "no_rule" and page_check and page_check["status"] == "mapped":
        if any(f["type"] == "unexpected_question" and f["question"] == question for f in page_check["findings"]):
            return "question is not in the form map: the form changed, or this is an unexplored branch"
        return "question is a known branch in the form map, but the recipe has no rule for it (compile gap)"
    warns = [f for f in (page_check or {}).get("findings", []) if f.get("severity") == "warn"]
    if page_check and page_check["status"] == "mapped" and warns:
        n = len(warns)
        return f"page differs from the form map in {n} place(s): the form may have changed"
    if page_check and page_check["status"] != "mapped":
        return f"page is {page_check['status'].replace('_', ' ')}: no map to compare against"
    return None

#!/usr/bin/env python3
"""Finds where a form branches: which answers reveal, hide or change other questions.

Uses a recipe to reach each target page with a working baseline (one business's answers), then on that page
tries every other answer to every choice / checkbox question, one at a time, and records what changed:
questions that appeared or disappeared, option lists that changed, messages that showed up. Each answer is
put back afterwards (and the page re-answered by the recipe if anything else moved). Questions revealed by an
alternative answer are explored too (--depth), while the answer that revealed them is held.

Results are merged into form_maps/<recipe name>.json, so runs with other businesses add to the same map.
The explorer never runs a recipe step marked "final" and never presses Next on a page it is exploring.

    python -m apps.insurance.branch_explorer recipes/pathpoint_gl.json facts --business morning_fork --pages eligibility
    python -m apps.insurance.branch_explorer recipes/pathpoint_gl.json facts --business harborline_electric \\
        --pages generalInformation,eligibility --max-trials 80
"""
import argparse
import asyncio
import datetime
import json
import re
import sys
import time
from pathlib import Path

from apps.insurance.recipe_runner import RecipeRunner, RecipeError, HERE

EXPLORABLE = ("choice", "checkbox")


def snapshot(obs):
    """Questions on the page keyed by text (#2, #3 for repeated texts): kind, options, value."""
    snap, seen = {}, {}
    for q in obs["questions"]:
        seen[q["question"]] = seen.get(q["question"], 0) + 1
        key = q["question"] if seen[q["question"]] == 1 else f"{q['question']} #{seen[q['question']]}"
        snap[key] = {"id": q["id"], "kind": q["kind"], "required": q["required"], "value": q["value"],
                     "options": q.get("options")}
    return snap


def describe(entry, key):
    return {"question": key, "kind": entry["kind"], "required": entry["required"],
            **({"options": entry["options"]} if entry.get("options") else {})}


def diff(before, after, before_obs, after_obs):
    """What an answer changed on the page (values of other questions are not structure and are ignored)."""
    d = {"reveals": [describe(after[k], k) for k in after if k not in before],
         "hides": [k for k in before if k not in after],
         "options_changed": [{"question": k, "before": before[k]["options"], "after": after[k]["options"]}
                             for k in after if k in before and before[k]["options"] != after[k]["options"]],
         "messages": [m for m in after_obs["messages"] if m not in before_obs["messages"]],
         "headings": [h for h in after_obs["headings"] if h not in before_obs["headings"]]}
    if after_obs["url"] != before_obs["url"]:
        d["navigated_to"] = after_obs["url"]
    return {k: v for k, v in d.items() if v}


def alternatives(entry):
    if entry["kind"] == "checkbox":
        return [not bool(entry["value"])]
    return [o for o in entry["options"] or [] if o != entry["value"]]


class Explorer(RecipeRunner):
    def __init__(self, *a, pages=(), depth=1, max_trials=60, only=None, save=None, **kw):
        super().__init__(*a, **kw)
        self.pages, self.depth, self.max_trials = list(pages), depth, max_trials
        self.only = re.compile(only, re.I) if only else None
        self.save = save                       # called with the pages so far after every question
        self.trials = 0
        self.map_pages = {}

    async def step_explore(self, step):
        loop = step["loop"]
        for page in self.pages:
            if page not in self.s.page.url:
                await self.step_form_loop(dict(loop, until_url=page))      # answers the pages on the way
            await self.explore_page(page)

    async def explore_page(self, page):
        print(f"\n=== exploring {page}")
        await self.answer_page()                                    # the baseline: the recipe's answers
        base_obs = await self.s.observe()
        base = snapshot(base_obs)
        record = {"url": base_obs["url"], "explored": datetime.datetime.now().isoformat(timespec="seconds"),
                  "baseline_business": self.business,
                  "questions": [describe(v, k) for k, v in base.items()], "branches": {}, "leaves": []}
        self.map_pages[page] = record
        for key, entry in base.items():
            if entry["kind"] not in EXPLORABLE or (self.only and not self.only.search(key)):
                continue
            branched = await self.try_question(key, entry, base, base_obs, record["branches"], self.depth)
            if not branched and key not in record["branches"]:
                record["leaves"].append(key)
            if self.save:
                self.save({page: record})                    # keep what we have if the run dies later
                record["branches"], record["leaves"] = {}, []
            if self.trials >= self.max_trials:
                print(f"    trial budget ({self.max_trials}) used up")
                break
            if time.monotonic() > self.deadline - 120:
                print("    time budget nearly used up; stopping cleanly")
                break

    async def try_question(self, key, entry, base, base_obs, out, depth, held=None):
        """Tries each alternative answer; returns True if any of them changed the page."""
        tries, branched = [], False
        for alt in alternatives(entry):
            if self.trials >= self.max_trials:
                break
            self.trials += 1
            res = await self.s.fill(entry["id"], alt)
            if not res.get("ok") and entry["kind"] == "checkbox" and alt is True:
                # an exclusive "None of the above" usually locks the other boxes: untick it, then try again
                nota = [v for k, v in snapshot(await self.s.observe()).items()
                        if re.match(r"none of (the )?above", k, re.I) and v["value"]]
                for v in nota:
                    await self.s.fill(v["id"], False)
                if nota:
                    res = await self.s.fill(entry["id"], alt)
                    res["unticked"] = "none of the above"
            after_obs = await self.s.observe()
            after = snapshot(after_obs)
            d = diff(base, after, base_obs, after_obs)
            label = f"{key[:60]!r} = {alt!r}"
            print(f"    [{self.trials}] {label}: " + (", ".join(f"{k} {len(v) if isinstance(v, list) else v}"
                                                            for k, v in d.items()) or "no change")
                  + ("" if res.get("ok") else "  (answer did not take)"))
            t = {"answer": alt, "took": bool(res.get("ok")), **d}
            if d.get("navigated_to"):
                tries.append(t)
                raise RecipeError(f"answering {label} navigated away to {d['navigated_to']}; stopping here")
            if d:
                branched = True
                # explore what this answer revealed while it is held
                if depth > 0:
                    for r in d.get("reveals", []):
                        if r["kind"] in EXPLORABLE and r["question"] in after:
                            sub = {}
                            await self.try_question(r["question"], after[r["question"]], after, after_obs, sub,
                                                    depth - 1, held=(key, alt, entry["id"]))
                            if sub:
                                t.setdefault("nested", {}).update(sub)
            t["restore"] = await self.restore(entry, base, held)
            tries.append(t)
        if tries and (branched or held):
            out[key] = {"kind": entry["kind"], "baseline": entry["value"], "tries": tries,
                        **({"held": {"question": held[0], "answer": held[1]}} if held else {})}
        return branched

    async def restore(self, entry, base, held=None):
        """Puts the baseline answer back; if anything else moved, re-answers the page with the recipe, or, while
        exploring a revealed question, re-applies the answer that revealed it (the recipe would undo it)."""
        if entry["value"] not in (None, ""):
            await self.s.fill(entry["id"], entry["value"] if entry["kind"] != "checkbox" else bool(entry["value"]))
        now = snapshot(await self.s.observe())
        moved = [k for k in base if k not in now or now[k]["value"] != base[k]["value"]]
        if not moved:
            return "ok"
        if held:
            await self.s.fill(held[2], held[1])
        else:
            await self.answer_page()
        now = snapshot(await self.s.observe())
        still = [k for k in base if k not in now or now[k]["value"] != base[k]["value"]]
        return "repaired" if not still else f"differs: {still[:5]}"


def merge(path, new_pages, meta):
    """Adds this run's pages into the carrier's form map (tries are keyed by answer, newest wins)."""
    fm = json.loads(path.read_text()) if path.exists() else {"carrier": meta["recipe"], "pages": {}}
    for page, rec in new_pages.items():
        old = fm["pages"].get(page, {"branches": {}, "leaves": [], "questions": []})
        branches = old.get("branches", {})
        for q, b in rec["branches"].items():
            prev = {t["answer"] if not isinstance(t["answer"], bool) else str(t["answer"]): t
                    for t in branches.get(q, {}).get("tries", [])}
            for t in b["tries"]:
                prev[t["answer"] if not isinstance(t["answer"], bool) else str(t["answer"])] = t
            branches[q] = dict(b, tries=list(prev.values()))
        known = {x["question"] for x in old.get("questions", [])}
        questions = old.get("questions", []) + [x for x in rec["questions"] if x["question"] not in known]
        leaves = sorted((set(old.get("leaves", [])) | set(rec["leaves"])) - set(branches))
        run = {"business": rec["baseline_business"], "explored": rec["explored"]}
        runs = old.get("runs", []) + ([run] if run not in old.get("runs", []) else [])
        fm["pages"][page] = {"url": rec["url"], "questions": questions, "branches": branches, "leaves": leaves,
                             "runs": runs}
    fm["updated"] = meta["finished"]
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(fm, indent=2, ensure_ascii=False))
    return fm


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("recipe")
    ap.add_argument("truth")
    ap.add_argument("--business", required=True)
    ap.add_argument("--pages", required=True, help="comma-separated URL fragments of the pages to explore, in flow order")
    ap.add_argument("--depth", type=int, default=1, help="how deep to explore questions revealed by an answer (default 1)")
    ap.add_argument("--max-trials", type=int, default=60)
    ap.add_argument("--max-minutes", type=float, default=90)
    ap.add_argument("--only", help="regex: explore only questions whose text matches (e.g. to redo some)")
    ap.add_argument("--headed", action="store_true")
    opts = ap.parse_args()
    rpath = HERE / opts.recipe if not Path(opts.recipe).exists() else Path(opts.recipe)
    recipe = dict(json.loads(rpath.read_text()), _path=str(rpath))
    tpath = HERE / opts.truth if not Path(opts.truth).exists() else Path(opts.truth)
    if opts.truth in ("facts", "fact_library"):
        tpath = HERE / "fact_library"
    truth = {"_fact_library": True} if tpath.is_dir() else json.loads(tpath.read_text())
    i = next(n for n, s in enumerate(recipe["steps"]) if s["do"] == "form_loop")
    recipe["steps"] = recipe["steps"][:i] + [{"do": "explore", "loop": recipe["steps"][i]}]   # log in, start, explore
    out = HERE / "form_maps" / f"{rpath.stem}.json"
    stamp = lambda: {"recipe": recipe["name"], "finished": datetime.datetime.now().isoformat(timespec="seconds")}
    ex = Explorer(recipe, truth, headed=opts.headed, max_minutes=opts.max_minutes, business=opts.business,
                  pages=opts.pages.split(","), depth=opts.depth, max_trials=opts.max_trials, only=opts.only,
                  save=lambda pages: merge(out, pages, stamp()))
    started = time.monotonic()
    result = asyncio.run(ex.run())
    if out.exists():
        fm = json.loads(out.read_text())
        for page, rec in ((p, fm["pages"][p]) for p in ex.map_pages if p in fm["pages"]):
            print(f"\n{page}: {len(rec['branches'])} branching question(s), {len(rec['leaves'])} leaf question(s)")
            for q, b in rec["branches"].items():
                for t in b["tries"]:
                    parts = [f"reveals {[r['question'][:50] for r in t['reveals']]}" if t.get("reveals") else "",
                             f"hides {[h[:50] for h in t['hides']]}" if t.get("hides") else "",
                             f"messages {t['messages']}" if t.get("messages") else "",
                             "options changed" if t.get("options_changed") else ""]
                    print(f"  {q[:70]!r} = {t['answer']!r}: " + "; ".join(p for p in parts if p))
        print(f"\nform map: {out}  ({ex.trials} trials, {(time.monotonic() - started) / 60:.1f} min, status {result['status']})")
    return 0 if result["status"] in ("completed", "ready_to_submit") else 1


if __name__ == "__main__":
    sys.exit(main())

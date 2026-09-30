#!/usr/bin/env python3
"""Builds question_set.json: the minimal set of facts every carrier we scout asks for.

Inputs
  recipes/*.json          each carrier's rules (question-text regex -> expression over applicant keys)
  sessions/*/actions.jsonl every page the scout observed (the questions each carrier actually showed)
  facts/                  the fact library (which facts exist, their sources: truth.json / made_up / ...)
  form_maps/*.json        questions the branch explorer found on other branches

Output (question_set.json)
  keys        one entry per fact: which carrier questions read it, whether they were required,
              whether truth.json had it, and which businesses had it made up
  unmapped    questions a carrier showed (or a form map lists) that no rule covers — the gaps, per carrier
Also writes each fact's carrier wordings into facts/schema.json as example_questions.

    python -m apps.insurance.question_set [--recent 3]
"""
import argparse
import ast

from apps.insurance import facts as fact_lib
from apps.insurance import form_check
from scout import paths
import glob
import json
import re
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
NOISE = re.compile(r"^(email|password|email address|search.*|view|status|product|rows per page:?|line of business|type|"
                   r"my items only|agency / program)$", re.I)


def keys_in(expr, known):
    try:
        tree = ast.parse(str(expr), mode="eval")
    except SyntaxError:
        return set()
    return {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id in known}


def observed(domain, recent):
    """Every question the scout saw on this carrier's pages in its most recent sessions:
    text -> {required, kind, pages}. (Older sessions may carry labels from older scout versions.)"""
    seen = {}
    files = [f for f in sorted(glob.glob(str(paths.SESSIONS / "*/actions.jsonl"))) if domain in open(f).read()
             and (Path(f).parent / "result.json").exists()]          # recipe runs only (current scout labels)
    for f in files[-recent:]:
        for line in open(f):
            row = json.loads(line)
            if row["tool"] != "observe" or domain not in (row["result"].get("url") or ""):
                continue
            page = urlparse(row["result"]["url"]).path.rstrip("/").split("/")[-1]
            for q in row["result"].get("questions", []):
                e = seen.setdefault(q["question"], {"required": False, "kind": q["kind"], "pages": set()})
                e["required"] |= bool(q["required"])
                e["pages"].add(page)
    return seen


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--recent", type=int, default=30, help="use each carrier's N most recent recipe runs (default 30)")
    opts = ap.parse_args()
    schema = fact_lib.load_schema()
    businesses = {bid: fact_lib.load_business(bid) for bid in fact_lib.business_ids()}
    known = set(schema["facts"])
    truth_keys = {k for b in businesses.values() for k, f in b["facts"].items() if f.get("source") == "truth.json"}

    keys, unmapped = {}, {}
    for path in sorted(p for p in (HERE / "recipes").glob("*.json") if not p.name.endswith(".learned.json")):
        recipe = json.loads(path.read_text())
        learned = path.with_suffix(".learned.json")
        if learned.exists():
            recipe["rules"] = recipe["rules"] + json.loads(learned.read_text())["rules"]
        carrier = path.stem
        goto = next((s["url"] for s in recipe["steps"] if s["do"] == "goto"), "")
        domain = urlparse(goto).netloc
        seen = observed(domain, opts.recent)
        fmap = form_check.load_map(path)                     # questions only seen on explored branches count too
        for page_key, page in (fmap or {}).get("pages", {}).items():
            for text, qd in form_check.known_questions(page).items():
                e = seen.setdefault(text, {"required": False, "kind": qd.get("kind", "?"), "pages": set()})
                e["required"] |= bool(qd.get("required"))
                e["pages"].add(page_key)
                e["from_form_map"] = True
        exprs = [(r["match"], [r.get("value")] + r.get("values", []) + [r.get("search")] + r.get("context", []), r)
                 for r in recipe["rules"]]
        exprs += [(c["options"], [c["value"]], c) for c in recipe.get("cards", [])]
        on_page = lambda t, rule: not rule.get("when_url") or rule["when_url"].strip("/") in seen[t]["pages"]
        for match, values, rule in exprs:
            used = set().union(*(keys_in(v, known) for v in values if v))
            texts = sorted(t for t in seen if re.search(match, t.lower(), re.I) and on_page(t, rule))
            for k in used:
                entry = keys.setdefault(k, {"asked_by": {}})
                a = entry["asked_by"].setdefault(carrier, {"questions": [], "required": False})
                a["questions"] = sorted(set(a["questions"]) | set(texts or [f"(pattern) {match}"]))
                a["required"] |= any(seen[t]["required"] for t in texts) or bool(recipe.get("all_questions_required"))
        gaps = []
        for text, e in seen.items():
            if NOISE.match(text.strip()) or any(re.search(r["match"], text.lower(), re.I) for r in recipe["rules"]):
                continue
            if any(re.search(c["options"], text.strip(), re.I) and on_page(text, c) for c in recipe.get("cards", [])):
                continue
            gaps.append({"question": text[:200], "kind": e["kind"], "required": e["required"],
                         "pages": sorted(e["pages"]), "answered_by": {"choice": "default No", "checkbox": "left unticked"}.get(e["kind"], "nothing")})
        unmapped[carrier] = sorted(gaps, key=lambda g: (not g["required"], g["question"]))

    for k, entry in keys.items():
        d = schema["facts"][k]
        entry.update(type=d["type"], category=d["category"], derived="derived" in d,
                     in_truth_json=k in truth_keys,
                     made_up_for=sorted(n for n, b in businesses.items() if b["facts"].get(k, {}).get("source") == "made_up"),
                     missing_for=sorted(n for n, b in businesses.items() if "derived" not in d and k not in b["facts"]))
        entry["carriers"] = sorted(entry["asked_by"])
    # carrier wordings become each fact's example_questions (what the AI answerer learns the mapping from)
    for k, d in schema["facts"].items():
        ex = sorted({t for a in keys.get(k, {}).get("asked_by", {}).values() for t in a["questions"]
                     if not t.startswith("(pattern)")})
        if ex:
            d["example_questions"] = ex[:8]
        else:
            d.pop("example_questions", None)
    (fact_lib.FACTS / "schema.json").write_text(json.dumps(schema, indent=2, ensure_ascii=False))
    via_derived = {n for k in keys if "derived" in schema["facts"][k] for n in keys_in(schema["facts"][k]["derived"], known)}
    unused = sorted(k for k in schema["facts"] if k not in keys and k not in via_derived)
    ordered = dict(sorted(keys.items(), key=lambda kv: (-len(kv[1]["carriers"]), kv[0])))
    out = {
        "_meta": {
            "what": "Minimal question set: every applicant fact the scouted carriers' recipes read. Rebuilt by question_set.py.",
            "carriers": sorted(unmapped),
            "counts": {"keys": len(ordered),
                       "shared_by_all_carriers": sum(len(v["carriers"]) == len(unmapped) for v in ordered.values()),
                       "not_in_truth_json": sum(not v["in_truth_json"] for v in ordered.values()),
                       "unmapped_questions": {c: len(g) for c, g in unmapped.items()},
                       "facts_not_used_by_any_recipe": len(unused)},
            "facts_not_used_by_any_recipe": unused,
        },
        "keys": ordered,
        "unmapped": unmapped,
    }
    (HERE / "question_set.json").write_text(json.dumps(out, indent=2, ensure_ascii=False))
    print(json.dumps(out["_meta"]["counts"], indent=2))
    for c, gaps in unmapped.items():
        for g in gaps:
            if g["required"]:
                print(f"  {c}: required, no rule: {g['question'][:90]!r} ({g['kind']}) -> {g['answered_by']}")


if __name__ == "__main__":
    main()

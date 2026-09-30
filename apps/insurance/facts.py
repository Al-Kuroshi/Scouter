#!/usr/bin/env python3
"""The fact library: neutral, well-described facts about each applicant business.

    fact_library/schema.json               one definition per fact: what it means, its type/unit/allowed values,
                                    and the carrier questions it has been used to answer (example_questions)
    fact_library/businesses/<id>.json      one file per business: each fact's value and where it came from
                                    ("truth.json", "made_up", "research", "applicant", ...)

Facts hold no carrier wording: "llc", 9080, 1000000 — never "Limited Liability Company", "Restaurants - full
service 9080" or "$1m / $1m / $1m". Turning a fact into what a form wants is the recipe's (or the AI
answerer's) job. Derived facts (food sales, total payroll, years in business, ...) are computed here from the
stored ones, so nothing downstream does arithmetic on its own.

    python -m apps.insurance.facts check              validate every business against the schema
    python -m apps.insurance.facts show morning_fork  print one business's facts (stored + derived)
    python -m apps.insurance.facts export morning_fork > mf.json   the same as plain JSON (for the LLM agent)
"""
import datetime
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FACTS = HERE / "fact_library"

TYPES = {"string": str, "number": (int, float), "integer": int, "boolean": bool, "date": str, "enum": str,
         "list": list, "object": dict}


def load_schema():
    return json.loads((FACTS / "schema.json").read_text())


def business_ids():
    return sorted(p.stem for p in (FACTS / "businesses").glob("*.json"))


def load_business(bid):
    return json.loads((FACTS / "businesses" / f"{bid}.json").read_text())


def derive(values, schema):
    """Adds every derived fact (schema entries with a 'derived' expression) to a copy of values."""
    out = dict(values)
    env = {"sum": sum, "len": len, "round": round, "min": min, "max": max, "int": int, "str": str,
           "today": datetime.date.today().isoformat()}
    for key, d in schema["facts"].items():
        if "derived" in d:
            try:
                out[key] = eval(d["derived"], {"__builtins__": {}, **env, **out})   # schema is trusted config
            except Exception as e:
                out[key] = None
                out.setdefault("_derive_errors", {})[key] = f"{type(e).__name__}: {e}"
    return out


def values(bid, schema=None):
    """key -> value for one business, derived facts included (what recipes and the answerer read)."""
    schema = schema or load_schema()
    b = load_business(bid)
    return derive({k: f["value"] for k, f in b["facts"].items()}, schema)


def check_value(key, v, d):
    if v is None:
        return None if d.get("nullable", True) else "is null"
    t = d["type"]
    if t == "boolean" and not isinstance(v, bool):
        return f"should be boolean, got {v!r}"
    if t in ("number", "integer") and (isinstance(v, bool) or not isinstance(v, TYPES[t])):
        return f"should be {t}, got {v!r}"
    if t == "date":
        try:
            datetime.date.fromisoformat(v)
        except (TypeError, ValueError):
            return f"should be an ISO date, got {v!r}"
    if t in ("string", "enum", "list", "object") and not isinstance(v, TYPES[t]):
        return f"should be {t}, got {type(v).__name__}"
    if t == "enum" and v not in d["values"]:
        return f"{v!r} is not one of {d['values']}"
    if t == "list" and "items" in d and d["items"].get("values"):
        bad = [x for x in v if x not in d["items"]["values"]]
        if bad:
            return f"unknown item(s) {bad}; allowed {d['items']['values']}"
    if "range" in d and isinstance(v, (int, float)) and not d["range"][0] <= v <= d["range"][1]:
        return f"{v} outside {d['range']}"
    return None


def check(schema=None):
    """Problems per business: unknown facts, missing facts, wrong types, derive errors."""
    schema = schema or load_schema()
    defs = schema["facts"]
    stored = {k for k, d in defs.items() if "derived" not in d}
    report = {}
    for bid in business_ids():
        b = load_business(bid)
        probs = [f"unknown fact {k!r} (add it to schema.json)" for k in b["facts"] if k not in defs]
        probs += [f"missing fact {k!r}" for k in sorted(stored - set(b["facts"]))]
        probs += [f"derived fact {k!r} is stored; remove it" for k in b["facts"] if "derived" in defs.get(k, {})]
        for k, f in b["facts"].items():
            if k in defs and "derived" not in defs[k]:
                err = check_value(k, f.get("value"), defs[k])
                if err:
                    probs.append(f"{k}: {err}")
            if "source" not in f:
                probs.append(f"{k}: no source")
        errs = derive({k: f["value"] for k, f in b["facts"].items()}, schema).get("_derive_errors", {})
        probs += [f"derived {k}: {e}" for k, e in errs.items()]
        report[bid] = probs
    return report


def main(argv):
    if not argv or argv[0] not in ("check", "show", "export"):
        print(__doc__)
        return 1
    if argv[0] == "check":
        report = check()
        for bid, probs in report.items():
            print(f"{bid}: {'ok' if not probs else f'{len(probs)} problem(s)'}")
            for p in probs:
                print(f"   - {p}")
        return 0 if not any(report.values()) else 1
    schema = load_schema()
    if argv[0] == "export":                               # plain {name: value} JSON, e.g. for `python -m scout agent --facts`
        print(json.dumps({k: v for k, v in values(argv[1], schema).items() if not k.startswith("_")},
                         indent=1, ensure_ascii=False, default=str))
        return 0
    b = load_business(argv[1])
    v = values(argv[1], schema)
    for k in sorted(v):
        if k.startswith("_"):
            continue
        src = b["facts"][k]["source"] if k in b["facts"] else "derived"
        print(f"{k:38} {json.dumps(v[k], ensure_ascii=False)[:70]:72} {src}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

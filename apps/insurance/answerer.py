#!/usr/bin/env python3
"""AI answerer: turns a carrier question the recipe has no rule for into a reusable rule over the fact library.

The model is not asked for "the answer" but for a *rule*: a short Python expression over fact names (the same
language recipe rules use, e.g. "yesno('live_entertainment' in premises_activities)"). Code then checks it:
  - the expression only uses known facts and helpers, and evaluates for this business
  - the result fits the field (one of the options for a choice / dropdown; a value for a text field)
  - the model named the facts it used
A rule that passes is saved to recipes/<carrier>.learned.json (marked unreviewed) and used by every later run,
for every business: after one AI call, that question is deterministic and free.

If a fact the question needs doesn't exist, the model says so ("missing_fact") with a proposed definition,
instead of guessing. Inventing test data for it is a separate, explicit step.

Backends
  api    calls Claude through the Anthropic SDK (needs credentials: ANTHROPIC_API_KEY or `ant auth login`)
  queue  writes the question to output/answers/pending.json and stops; an agent (or a person) writes the reply into
         output/answers/replies.json in the same JSON shape; the next run picks it up and validates it the same way

    python -m apps.insurance.answerer pending            list questions waiting for an answer
    python -m apps.insurance.answerer prompt <key>       print exactly what the model would be sent for one pending question
Replies in output/answers/replies.json are validated and saved the next time the runner meets that question.
"""
import ast
import datetime
import json
import os
import re
import sys
from pathlib import Path

from apps.insurance import facts as fact_lib
from scout import paths

HERE = Path(__file__).resolve().parent
ANSWERS = paths.OUTPUT / "answers"
MODEL = os.environ.get("SCOUT_ANSWER_MODEL", "claude-opus-5")
EFFORT = os.environ.get("SCOUT_ANSWER_EFFORT", "low")          # a bounded mapping task: low effort is enough

HELPERS_DOC = """Helpers you can call in an expression:
  yesno(b)              -> "Yes" if b else "No"
  mdy("2026-10-01")     -> "10012026" (date digits in form order)
  nth(list, i, key)     -> list[i][key], or None when the list is shorter
  short_money(1000000)  -> "$1m"
  sum, len, min, max, round, str, int, float, bool
  question              -> the question's own text
A number can be returned directly for a range option: 70 picks "51-75%", 7 picks "6 years or more"."""

SYSTEM = """You map insurance application questions to facts about the applicant business.

You receive one question from a carrier's online form (its text, field type, options if any, and the page it is on),
the fact library's definitions, and this business's fact values. Reply with a RULE: a single Python expression over
fact names that produces the answer the form needs. The same rule will be reused for other businesses, so express
the logic, not this business's literal answer (write yesno(operations_after_2am), not "No").

Rules for rules:
- Use only fact names from the definitions and the helpers listed. No imports, no attribute access except dict/list
  indexing and `in`.
- For a choice or dropdown, the expression must produce one of the options exactly, or a number that falls in one
  of the option ranges.
- If the question needs information no fact covers, reply status "missing_fact" and propose the fact (a neutral
  name, a type, and a one-sentence definition). Do not guess and do not answer from general knowledge about the
  business type.
- If the question is optional and not worth answering (marketing, free-text notes, uploads), reply status "skip".
- facts_used must list every fact the expression reads.

""" + HELPERS_DOC

REPLY_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["answered", "missing_fact", "skip"]},
        "rule": {"type": "string", "description": "Python expression over facts (status answered)"},
        "facts_used": {"type": "array", "items": {"type": "string"}},
        "reasoning": {"type": "string"},
        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
        "missing_fact": {
            "type": "object",
            "properties": {"name": {"type": "string"}, "type": {"type": "string"}, "description": {"type": "string"}},
            "required": ["name", "type", "description"],
            "additionalProperties": False,
        },
    },
    "required": ["status", "rule", "facts_used", "reasoning", "confidence", "missing_fact"],
    "additionalProperties": False,
}


class NeedsAnswer(Exception):
    """queue backend: the question has been written to pending.json; the run should stop and resume later."""


def _schema_text(schema):
    lines = []
    for k, d in schema["facts"].items():
        extra = []
        if d.get("unit"):
            extra.append(d["unit"])
        if d.get("values"):
            extra.append("one of " + ", ".join(d["values"]))
        if d.get("items", {}).get("values"):
            extra.append("items from " + ", ".join(d["items"]["values"]))
        if d.get("derived"):
            extra.append("derived")
        lines.append(f"{k} ({d['type']}{'; ' + '; '.join(extra) if extra else ''}): {d['description']}")
    return "\n".join(lines)


def _key(carrier, question):
    return f"{carrier}::{question.strip().lower()}"


def build_request(carrier, q, page, business_values, schema):
    """The prompt: a static, cacheable prefix (instructions + fact definitions), then the per-question part."""
    static = SYSTEM + "\n\nFACT DEFINITIONS\n" + _schema_text(schema)
    vals = {k: v for k, v in business_values.items() if not k.startswith("_")}
    user = json.dumps({
        "carrier": carrier,
        "question": q["question"], "field_type": q["kind"], "required": q["required"],
        "options": q.get("options"), "help": q.get("help"), "message": q.get("message"),
        "page": page,
        "business_facts": vals,
    }, ensure_ascii=False, indent=1, default=str)
    return static, user


def ask_api(static, user, run=None):
    import anthropic
    client = anthropic.Anthropic()
    kwargs = dict(
        model=MODEL, max_tokens=2000,
        system=[{"type": "text", "text": static, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": user}],
        output_config={"effort": EFFORT, "format": {"type": "json_schema", "schema": REPLY_SCHEMA}},
    )
    if MODEL in ("claude-opus-5", "claude-fable-5-1"):
        # route a safety-classifier decline to a fallback model instead of failing the run
        response = client.beta.messages.create(betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs)
    else:
        response = client.messages.create(**kwargs)
    if response.stop_reason == "refusal":
        raise RuntimeError(f"model declined: {getattr(response, 'stop_details', None)}")
    text = next(b.text for b in response.content if b.type == "text")
    usage = response.usage
    from scout import usage as usage_log
    usage_log.record("anthropic", response.model, {"input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens,
                                                   "cache_read_input_tokens": getattr(usage, "cache_read_input_tokens", 0)},
                     source="answerer", run=run, request_id=getattr(response, "id", None))
    return json.loads(text), {"model": response.model, "input_tokens": usage.input_tokens,
                              "output_tokens": usage.output_tokens,
                              "cache_read_input_tokens": getattr(usage, "cache_read_input_tokens", 0)}


def ask_openrouter(static, user, run=None):
    """Same request through OpenRouter (free models work). The reply is checked by validate() like any other,
    so a weaker model's mistakes are rejected rather than used."""
    from scout.llm import openrouter
    schema_hint = "\n\nReply with ONLY a JSON object matching this JSON schema (no prose, no code fence):\n" + json.dumps(REPLY_SCHEMA)
    messages = [{"role": "system", "content": static + schema_hint}, {"role": "user", "content": user}]
    fmt = {"type": "json_schema", "json_schema": {"name": "reply", "strict": True, "schema": REPLY_SCHEMA}}
    last = None
    for attempt in range(3):                              # free models sometimes answer with nothing, or not JSON
        try:
            if attempt == 0:
                msg, meta = openrouter.chat(messages, max_tokens=4000, temperature=0, response_format=fmt,
                                            source="answerer", run=run)
            else:
                msg, meta = openrouter.chat(messages, max_tokens=4000, temperature=0, source="answerer", run=run)
            reply = openrouter.parse_json(msg.get("content"))
            u = meta["usage"]
            return reply, {"model": meta["model"], "input_tokens": u.get("prompt_tokens", 0),
                           "output_tokens": u.get("completion_tokens", 0)}
        except (RuntimeError, ValueError) as e:            # ValueError covers json.JSONDecodeError
            last = e
    raise NeedsAnswer(f"the AI answerer gave no usable reply after 3 tries: {last}")


def validate(reply, q, evaluate, schema, env_names):
    """Returns (ok, value_for_this_business, problem)."""
    if reply["status"] != "answered":
        return False, None, reply["status"]
    try:
        tree = ast.parse(reply["rule"], mode="eval")
    except SyntaxError as e:
        return False, None, f"rule is not a valid expression: {e}"
    known = set(schema["facts"]) | set(env_names) | {"question"}
    bound = {n.target.id for n in ast.walk(tree) if isinstance(n, ast.comprehension) and isinstance(n.target, ast.Name)}
    unknown = sorted({n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} - known - bound)
    if unknown:
        return False, None, f"rule uses unknown names {unknown}"
    if any(isinstance(n, ast.Attribute) for n in ast.walk(tree)):
        return False, None, "rule uses attribute access"
    used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} & set(schema["facts"])
    if not used <= set(reply["facts_used"]):
        return False, None, f"facts_used misses {sorted(used - set(reply['facts_used']))}"
    try:
        value = evaluate(reply["rule"])
    except Exception as e:
        return False, None, f"rule failed for this business: {e}"
    opts = q.get("options")
    if opts and value is not None and not isinstance(value, (int, float)) and str(value) not in opts \
            and not (isinstance(value, bool) and q["kind"] == "checkbox"):
        return False, value, f"{value!r} is not one of the options {opts}"
    return True, value, None


def save_learned(carrier_recipe, q, reply, meta):
    path = HERE / "recipes" / f"{Path(carrier_recipe).stem}.learned.json"
    learned = json.loads(path.read_text()) if path.exists() else {"_meta": {
        "what": "Rules written by the AI answerer for questions the recipe had no rule for. Used after the recipe's own "
                "rules. Review each one, then move it into the recipe (or delete it)."}, "rules": []}
    match = "^" + re.escape(q["question"].strip().lower()) + "$"
    learned["rules"] = [r for r in learned["rules"] if r["match"] != match]
    learned["rules"].append({"match": match, "value": reply["rule"], "facts_used": reply["facts_used"],
                             "reasoning": reply["reasoning"], "confidence": reply["confidence"],
                             "reviewed": False, "learned": datetime.date.today().isoformat(), **meta})
    path.write_text(json.dumps(learned, indent=2, ensure_ascii=False))
    return path


def _read(name, default):
    p = ANSWERS / name
    return json.loads(p.read_text()) if p.exists() else default


def _write(name, data):
    ANSWERS.mkdir(exist_ok=True)
    (ANSWERS / name).write_text(json.dumps(data, indent=2, ensure_ascii=False))


def answer(carrier_recipe, business, q, page, evaluate, env_names, backend=None):
    """Called by the runner for a question with no rule. Returns {"value", "rule", ...} or raises NeedsAnswer.
    backend: "api" (Claude), "openrouter", "queue", or None = SCOUT_ANSWER_BACKEND, else api when an Anthropic key is
    set, else openrouter when OPENROUTER_API_KEY is set, else queue."""
    schema = fact_lib.load_schema()
    carrier = Path(carrier_recipe).stem
    backend = backend or os.environ.get("SCOUT_ANSWER_BACKEND") or (
        "api" if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")
        else "openrouter" if os.environ.get("OPENROUTER_API_KEY") else "queue")
    static, user = build_request(carrier, q, page, fact_lib.values(business, schema), schema)
    key = _key(carrier, q["question"])
    replies = _read("replies.json", {})
    if key in replies:
        reply, meta = replies[key], {"answered_by": replies[key].get("answered_by", "queue")}
    elif backend in ("api", "openrouter"):
        reply, meta = (ask_api if backend == "api" else ask_openrouter)(static, user, run=f"{carrier}/{business}")
        meta = {"answered_by": meta["model"], "usage": meta}
    else:
        pending = _read("pending.json", {})
        pending[key] = {"carrier": carrier, "recipe": str(carrier_recipe), "business": business, "question": q,
                        "page": page, "request": json.loads(user), "reply_schema": REPLY_SCHEMA,
                        "queued": datetime.datetime.now().isoformat(timespec="seconds")}
        _write("pending.json", pending)
        raise NeedsAnswer(f"queued for an AI answer: {q['question'][:80]!r} (output/answers/pending.json)")
    ok, value, problem = validate(reply, q, evaluate, schema, env_names)
    result = {"status": reply["status"], "ok": ok, "value": value, "problem": problem, "reply": reply, **meta}
    if ok:
        result["saved_to"] = str(save_learned(carrier_recipe, q, reply, meta))
        replies.pop(key, None)
        _write("replies.json", replies)
        pending = _read("pending.json", {})
        if pending.pop(key, None) is not None:
            _write("pending.json", pending)
    return result


def main(argv):
    if not argv or argv[0] not in ("pending", "prompt"):
        print(__doc__)
        return 1
    pending = _read("pending.json", {})
    if argv[0] == "pending":
        for k, p in pending.items():
            q = p["question"]
            print(f"- [{p['carrier']}] {q['question']!r} ({q['kind']}; options {q.get('options')}) — business {p['business']}")
        print(f"{len(pending)} pending; write replies to {ANSWERS / 'replies.json'} keyed as in pending.json")
        return 0
    schema = fact_lib.load_schema()                       # prompt: print what the model would see, for one key
    p = pending[argv[1]]
    static, user = build_request(p["carrier"], p["question"], p["page"], fact_lib.values(p["business"], schema), schema)
    print(static, "\n\n--- user ---\n", user)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

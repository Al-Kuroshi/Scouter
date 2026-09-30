#!/usr/bin/env python3
"""Token and cost ledger: one line per LLM call, from every part of the project, in output/usage/llm_usage.jsonl.

    python -m scout usage                         totals: overall, by day, by model, by source
    python -m scout usage --by run                totals per run (agent session, recipe run, ...)
    python -m scout usage --since 2026-09-29      only calls from that date on (UTC)
    python -m scout usage --last 10               the latest calls, one per line
    python -m scout usage --account               also show OpenRouter's own account figures, to cross-check

Each line: time (UTC), provider, source (agent / answerer / ping / ...), run, model, prompt / completion /
reasoning / cached tokens, and cost in USD. OpenRouter reports the cost of every call itself (free models
cost 0). Anthropic does not report a cost, so those lines carry tokens only (cost null).
"""
import argparse
import datetime
import json
import sys
from collections import defaultdict

from scout import paths

LEDGER = paths.OUTPUT / "usage" / "llm_usage.jsonl"


def record(provider, model, usage, source="other", run=None, request_id=None):
    """Appends one call. `usage` is the provider's usage object as a dict (OpenAI/OpenRouter or Anthropic shape).
    Never raises: a logging problem must not break a run."""
    try:
        u = usage or {}
        prompt = u.get("prompt_tokens", u.get("input_tokens", 0)) or 0
        completion = u.get("completion_tokens", u.get("output_tokens", 0)) or 0
        details_out = u.get("completion_tokens_details") or {}
        details_in = u.get("prompt_tokens_details") or {}
        entry = {
            "time": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
            "provider": provider, "source": source, "run": run, "model": model,
            "prompt_tokens": prompt, "completion_tokens": completion,
            "reasoning_tokens": details_out.get("reasoning_tokens", 0) or 0,
            "cached_tokens": details_in.get("cached_tokens", u.get("cache_read_input_tokens", 0)) or 0,
            "total_tokens": u.get("total_tokens", prompt + completion) or 0,
            "cost_usd": u.get("cost"),                 # OpenRouter: real charge; Anthropic: None (not reported)
            "request_id": request_id,
        }
        LEDGER.parent.mkdir(parents=True, exist_ok=True)
        with open(LEDGER, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry
    except Exception as e:                            # noqa: BLE001
        print(f"  (usage log: could not record a call: {e})", file=sys.stderr)
        return None


def load(since=None):
    if not LEDGER.exists():
        return []
    out = []
    for line in LEDGER.read_text(encoding="utf-8").splitlines():
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        if since and e["time"][:10] < since:
            continue
        out.append(e)
    return out


def _cost(entries):
    known = [e["cost_usd"] for e in entries if e.get("cost_usd") is not None]
    unknown = len(entries) - len(known)
    return sum(known), unknown


def _fmt_cost(total, unknown):
    s = f"${total:,.4f}"
    return s + (f" (+{unknown} calls without a reported cost)" if unknown else "")


def _table(title, groups):
    print(f"\n{title}")
    print(f"  {'':44} {'calls':>6} {'prompt':>10} {'completion':>11} {'reasoning':>10} {'cost (USD)':>11}")
    for key, es in sorted(groups.items(), key=lambda kv: str(kv[0])):
        total, unknown = _cost(es)
        cost = f"{total:.4f}" + ("*" if unknown else "")
        print(f"  {str(key)[:44]:44} {len(es):>6} {sum(e['prompt_tokens'] for e in es):>10,} "
              f"{sum(e['completion_tokens'] for e in es):>11,} {sum(e['reasoning_tokens'] for e in es):>10,} {cost:>11}")


def summary(entries, by=None):
    if not entries:
        print(f"no LLM calls recorded yet ({LEDGER})")
        return
    total, unknown = _cost(entries)
    print(f"{len(entries)} calls, {sum(e['total_tokens'] for e in entries):,} tokens "
          f"({sum(e['prompt_tokens'] for e in entries):,} prompt + {sum(e['completion_tokens'] for e in entries):,} completion), "
          f"cost {_fmt_cost(total, unknown)}")
    print(f"from {entries[0]['time']} to {entries[-1]['time']}   ledger: {LEDGER}")
    keys = [by] if by else ["day", "model", "source"]
    for k in keys:
        groups = defaultdict(list)
        for e in entries:
            groups[e["time"][:10] if k == "day" else (e.get(k) or "-")].append(e)
        _table(f"by {k}:", groups)
    if unknown:
        print("\n  * includes calls whose provider doesn't report a cost (Anthropic): tokens are counted, cost isn't")


def main(argv):
    ap = argparse.ArgumentParser(prog="python -m scout usage", description="LLM token and cost ledger.")
    ap.add_argument("--since", help="YYYY-MM-DD (UTC)")
    ap.add_argument("--by", choices=["day", "model", "source", "run", "provider"])
    ap.add_argument("--last", type=int, help="list the latest N calls")
    ap.add_argument("--account", action="store_true", help="also show OpenRouter's account usage")
    o = ap.parse_args(argv)
    entries = load(o.since)
    if o.last:
        for e in entries[-o.last:]:
            c = "?" if e.get("cost_usd") is None else f"{e['cost_usd']:.5f}"
            print(f"{e['time']}  {e['source']:9} {str(e.get('run') or '-')[:24]:24} {e['model'][:42]:42} "
                  f"{e['prompt_tokens']:>7}+{e['completion_tokens']:<6} ${c}")
    else:
        summary(entries, o.by)
    if o.account:
        from scout.llm import openrouter
        d = openrouter.key_info().get("data", {})
        free = d.get("free_model_daily_requests") or {}
        print(f"\nOpenRouter account: spent today ${d.get('usage_daily', 0):.4f}, this month ${d.get('usage_monthly', 0):.4f}, "
              f"all time ${d.get('usage', 0):.4f}; free-model requests today {free.get('used', '?')}/{free.get('limit', '?')}; "
              f"credit limit {d.get('limit')} (remaining {d.get('limit_remaining')})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

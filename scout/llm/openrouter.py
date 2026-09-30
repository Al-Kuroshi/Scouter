#!/usr/bin/env python3
"""Minimal OpenRouter client (OpenAI-compatible chat completions), tuned for the free tier.

    put OPENROUTER_API_KEY=sk-or-... in .env (or export it)
    python -m scout openrouter models           free models that support tool calling
    python -m scout openrouter key              this key's limits and today's free-model usage
    python -m scout openrouter ping             one tiny request, to check the key and the model

Free models are limited to 20 requests a minute and 50 a day (1000 a day once the account has bought $10 of
credits). Calls are spaced at least 3.2 s apart, and 429 / 5xx answers are retried with backoff.

Paid models (ids without ":free") are refused unless SCOUT_ALLOW_PAID=1, so credit on the account is never
spent by accident.

Model choice: SCOUT_LLM_MODEL="model-a,model-b,..." (the first is tried first; OpenRouter falls back to the
next when one is rate-limited or down). Default: DEFAULT_MODELS below.
"""
import json
import os
import sys
import time

import requests

from scout import usage

BASE = "https://openrouter.ai/api/v1"
# free models that support tool calling (checked against /api/v1/models on 2026-09-29; `models` lists today's)
DEFAULT_MODELS = ["qwen/qwen3.8-27b:free", "nvidia/nemotron-3-super-120b-a12b:free", "google/gemma-4-31b-it:free"]
MIN_GAP = 3.2                     # seconds between requests: stays under 20 a minute
_last_call = 0.0


def models_from_env():
    env = os.environ.get("SCOUT_LLM_MODEL", "")
    return [m.strip() for m in env.split(",") if m.strip()] or list(DEFAULT_MODELS)


def is_free(model):
    return model.endswith(":free") or model == "openrouter/free"


def _headers():
    key = os.environ.get("OPENROUTER_API_KEY")
    if not key:
        raise RuntimeError("OPENROUTER_API_KEY is not set: put it in .env (see .env.example) or export it "
                           "(create one at https://openrouter.ai/keys)")
    return {"Authorization": f"Bearer {key}", "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/scout-framework", "X-Title": "Scout"}


def chat(messages, tools=None, models=None, max_tokens=4000, temperature=0.2, response_format=None, attempts=6,
         source="other", run=None):
    """One chat completion. Returns (message dict, meta dict with model and usage).
    OpenRouter-specific: `models` gives fallbacks; `require_parameters` routes only to providers that support
    everything asked for (tools, response_format).
    Every successful call is written to the usage ledger (scout/usage.py) under `source` and `run`."""
    global _last_call
    models = models or models_from_env()
    paid = [m for m in models if not is_free(m)]
    if paid and os.environ.get("SCOUT_ALLOW_PAID") != "1":
        # the account holds credit: a model id without ":free" would spend it. Opt in explicitly.
        raise RuntimeError(f"paid model(s) {paid} refused: set SCOUT_ALLOW_PAID=1 (in .env) to allow spending credit")
    body = {"model": models[0], "messages": messages, "max_tokens": max_tokens, "temperature": temperature}
    if len(models) > 1:
        body["models"] = models
    if tools:
        body["tools"] = tools
        body["tool_choice"] = "auto"
    if response_format:
        body["response_format"] = response_format
    if tools or response_format:
        body["provider"] = {"require_parameters": True}
    err = None
    for n in range(attempts):
        wait = MIN_GAP - (time.time() - _last_call)
        if wait > 0:
            time.sleep(wait)
        _last_call = time.time()
        try:
            r = requests.post(f"{BASE}/chat/completions", headers=_headers(), json=body, timeout=180)
        except requests.RequestException as e:
            err = f"network: {e}"
            time.sleep(min(60, 5 * 2 ** n))
            continue
        if r.status_code == 429 or r.status_code >= 500:
            err = f"HTTP {r.status_code}: {r.text[:300]}"
            retry_after = r.headers.get("Retry-After")
            time.sleep(float(retry_after) if retry_after and retry_after.isdigit() else min(60, 5 * 2 ** n))
            continue
        data = r.json()
        if r.status_code != 200 or "error" in data:
            e = data.get("error", {})
            msg = e.get("message", r.text[:300]) if isinstance(e, dict) else str(e)
            if "rate" in msg.lower() or (isinstance(e, dict) and e.get("code") in (429, 502, 503)):
                err = msg
                time.sleep(min(60, 5 * 2 ** n))
                continue
            if r.status_code == 401:
                msg += " (the API key was rejected: check OPENROUTER_API_KEY in .env or your environment)"
            raise RuntimeError(f"OpenRouter error ({r.status_code}): {msg}")
        if not data.get("choices"):
            err = f"no choices in reply: {str(data)[:300]}"
            time.sleep(5)
            continue
        usage.record("openrouter", data.get("model"), data.get("usage") or {}, source=source, run=run,
                     request_id=data.get("id"))
        return data["choices"][0]["message"], {"model": data.get("model"), "usage": data.get("usage") or {}}
    raise RuntimeError(f"OpenRouter: gave up after {attempts} attempts ({err})")


def parse_json(text):
    """The JSON object in a model's reply (tolerates ```json fences and text around it)."""
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1].rsplit("```", 1)[0]
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        i, j = text.find("{"), text.rfind("}")
        if i >= 0 and j > i:
            return json.loads(text[i:j + 1])
        raise


def key_info():
    """This key's limits and usage (spend today / this month, free-model requests used today)."""
    return requests.get(f"{BASE}/key", headers=_headers(), timeout=60).json()


def free_tool_models():
    data = requests.get(f"{BASE}/models", timeout=60).json()["data"]
    free = [m for m in data if m["id"].endswith(":free") or m["id"] == "openrouter/free"]
    return [(m["id"], m.get("context_length"), "image" in m.get("architecture", {}).get("input_modalities", []))
            for m in free if "tools" in m.get("supported_parameters", [])]


def main(argv):
    cmd = argv[0] if argv else "models"
    if cmd == "models":
        for mid, ctx, img in sorted(free_tool_models(), key=lambda m: -(m[1] or 0)):
            print(f"{mid:55} {ctx or '?':>9}  {'images' if img else ''}")
    elif cmd == "key":
        print(json.dumps(key_info(), indent=1))
    elif cmd == "ping":
        msg, meta = chat([{"role": "user", "content": "Reply with the single word: ready"}], max_tokens=300, source="ping")   # reasoning models think first
        print(meta["model"], "->", (msg.get("content") or "").strip(), meta["usage"])
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

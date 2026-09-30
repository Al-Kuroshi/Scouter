#!/usr/bin/env python3
"""An LLM from OpenRouter drives a Scout browser session: it reads each page through Scout's tools (questions,
actions, messages) and answers from a business's facts.

    export OPENROUTER_API_KEY=sk-or-...
    python scout/llm_agent.py https://example.com/form --task "Fill in the contact form and stop before sending"
    python scout/llm_agent.py <login url> --business morning_fork --login pathpoint --task "Start a GL quote ..."

Options: --model a,b (fallbacks; default openrouter.DEFAULT_MODELS or SCOUT_LLM_MODEL), --max-turns 25,
--headed, --visual (also find controls in the screenshot), --allow-submit (let it press a final Submit/Bind/Pay).

Built for the free tier (20 requests a minute, 50 a day): one model call per turn, `fill_many` answers a whole
page in one call, and every action returns the updated page so the model never has to ask for it. Old page
views are trimmed from the conversation so small-context models keep working.

Everything is logged to <session dir>/llm_agent.jsonl (each turn's tool calls, results and token usage).
"""
import argparse
import asyncio
import json
import re
import time
from pathlib import Path

from playwright.async_api import async_playwright

import facts as fact_lib
import openrouter
from browser_tools import BrowserSession

HERE = Path(__file__).resolve().parent
CREDS = HERE / "credentials.json"
FINAL_SUBMIT = re.compile(r"\b(submit|bind|purchase|buy|pay|place order|confirm and send)\b", re.I)
PAGE_LIMIT = 12000                         # characters of page view sent per tool result

SYSTEM = """You operate a web browser through Scout's tools to complete a task on a website.

How Scout shows a page: a list of Questions (id, kind, current value, options, "✱" = required, ⚠ = validation
message) and Actions (buttons and links, by id). You answer questions by id and press actions by id.

Rules:
- Answer every question on a page in ONE fill_many call, then click the button that moves on (Next / Continue).
  Every tool result already includes the updated page, so you do not need to call observe after it.
- Use the business facts given below. When a yes/no question isn't covered by the facts, answer "No". When
  another required question isn't covered, choose the most conservative reasonable option and say so in finish.
- For dropdowns, give the option text exactly as listed. For search-as-you-type fields, pass `search` (what to
  type) and `value` (the option to pick).
- For usernames and passwords, use fill_secret with a credential key; you never see the values.
- If a fill result says ok=false, read its message and fix the answer once; do not loop on the same field.
- Never press a final Submit / Bind / Purchase / Pay button unless the task says so; when the form is ready to
  submit, call finish with status "ready_to_submit".
- Call finish when the task is done, or with status "stuck" and the reason if you cannot make progress.
- Keep your own messages very short; act through tools."""

TOOLS = [
    {"type": "function", "function": {
        "name": "observe", "description": "Read the current page again (questions, actions, messages).",
        "parameters": {"type": "object", "properties": {
            "visual": {"type": "boolean", "description": "also find controls only visible in the screenshot"}}}}},
    {"type": "function", "function": {
        "name": "fill_many", "description": "Answer several questions on the current page, in order.",
        "parameters": {"type": "object", "properties": {"answers": {"type": "array", "items": {
            "type": "object", "properties": {
                "qid": {"type": "string"}, "value": {"type": "string"},
                "search": {"type": "string", "description": "text to type in a search-as-you-type dropdown"}},
            "required": ["qid", "value"]}}}, "required": ["answers"]}}},
    {"type": "function", "function": {
        "name": "fill_secret", "description": "Fill a username/password field from the credentials file.",
        "parameters": {"type": "object", "properties": {
            "qid": {"type": "string"}, "key": {"type": "string", "description": "credential key, e.g. site.password"}},
            "required": ["qid", "key"]}}},
    {"type": "function", "function": {
        "name": "click", "description": "Press an action (button or link) by id, or by its visible text.",
        "parameters": {"type": "object", "properties": {"target": {"type": "string"}}, "required": ["target"]}}},
    {"type": "function", "function": {
        "name": "goto", "description": "Open a URL.",
        "parameters": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}}},
    {"type": "function", "function": {
        "name": "errors", "description": "List validation messages on the page.",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "finish", "description": "End the run.",
        "parameters": {"type": "object", "properties": {
            "status": {"type": "string", "enum": ["done", "ready_to_submit", "stuck"]},
            "summary": {"type": "string"}}, "required": ["status", "summary"]}}},
]


def credential_keys():
    if not CREDS.exists():
        return []
    out = []

    def walk(o, p=""):
        for k, v in o.items():
            if isinstance(v, dict):
                walk(v, p + k + ".")
            elif k in ("username", "password", "email", "user", "pin"):
                out.append(p + k)
    walk(json.loads(CREDS.read_text(encoding="utf-8")))
    return out


class Agent:
    def __init__(self, session, opts):
        self.s = session
        self.opts = opts
        self.models = [m.strip() for m in opts.model.split(",")] if opts.model else openrouter.models_from_env()
        self.log_path = None
        self.usage = {"prompt_tokens": 0, "completion_tokens": 0, "calls": 0}

    def _page(self, obs):
        t = obs.get("text") or json.dumps(obs, ensure_ascii=False, default=str)
        return t if len(t) <= PAGE_LIMIT else t[:PAGE_LIMIT] + "\n… (page view cut; ask for errors or scroll by answering)"

    async def run_tool(self, name, args):
        s = self.s
        if name == "observe":
            return self._page(await s.observe(visual=args.get("visual")))
        if name == "goto":
            r = await s.goto(args["url"])
            return json.dumps(r) + "\n\n" + self._page(await s.observe())
        if name == "errors":
            return (await s.errors())["text"]
        if name == "fill_secret":
            key = args["key"]
            if key not in credential_keys():
                return json.dumps({"ok": False, "error": f"unknown credential key; available: {credential_keys()}"})
            r = await s.fill_secret(args["qid"], str(CREDS), key)
            return json.dumps(r)
        if name == "fill_many":
            results = []
            for a in args.get("answers") or []:
                try:
                    r = await s.fill(a["qid"], a["value"], search=a.get("search") or None)
                except Exception as e:                        # one bad answer doesn't stop the rest
                    r = {"ok": False, "error": f"{type(e).__name__}: {e}"}
                results.append({k: r.get(k) for k in ("qid", "ok", "now", "message", "error", "new_questions") if r.get(k)}
                               | {"qid": a.get("qid"), "ok": bool(r.get("ok"))})
            obs = await s.observe()
            return json.dumps(results, ensure_ascii=False, default=str) + "\n\n" + self._page(obs)
        if name == "click":
            target = args["target"]
            a = s.actions.get(target)
            label = a["label"] if a else target
            if FINAL_SUBMIT.search(label or "") and not self.opts.allow_submit:
                return json.dumps({"ok": False, "error": f"blocked: '{label}' looks like a final submission. "
                                   "Call finish with status ready_to_submit instead (run with --allow-submit to allow)."})
            r = await s.click(target)
            keep = {k: r.get(k) for k in ("ok", "error", "clicked", "url", "navigated", "dialogs", "messages") if r.get(k)}
            return json.dumps(keep, ensure_ascii=False, default=str) + "\n\n" + self._page(await s.observe())
        return json.dumps({"ok": False, "error": f"unknown tool {name}"})

    def _log(self, entry):
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")

    @staticmethod
    def _trim(messages, keep=2):
        """Replace all but the latest `keep` page views with a stub (they're the bulk of the context)."""
        tool_msgs = [m for m in messages if m["role"] == "tool"]
        for m in tool_msgs[:-keep]:
            if len(m["content"]) > 600 and not m.get("_trimmed"):
                head = m["content"].split("\n\n", 1)[0]
                m["content"] = head[:500] + "\n[older page view removed]"
                m["_trimmed"] = True

    async def run(self, url, task):
        self.log_path = Path(self.s.session_dir) / "llm_agent.jsonl"
        facts_text = ""
        if self.opts.business:
            vals = {k: v for k, v in fact_lib.values(self.opts.business).items() if v not in (None, "", [])}
            facts_text = f"\n\nBusiness facts ({self.opts.business}):\n" + json.dumps(vals, ensure_ascii=False, default=str)
        creds = credential_keys()
        system = SYSTEM + (f"\n\nCredential keys you can use with fill_secret: {', '.join(creds)}" if creds else "") + facts_text
        first = await self.run_tool("goto", {"url": url})
        messages = [{"role": "system", "content": system},
                    {"role": "user", "content": f"Task: {task}\n\nThe browser is open at the start page:\n\n{first}"}]
        nudges = 0
        t0 = time.time()
        for turn in range(1, self.opts.max_turns + 1):
            self._trim(messages)
            wire = [{k: v for k, v in m.items() if not k.startswith("_")} for m in messages]
            msg, meta = openrouter.chat(wire, tools=TOOLS, models=self.models, max_tokens=self.opts.max_tokens)
            u = meta["usage"]
            self.usage["calls"] += 1
            self.usage["prompt_tokens"] += u.get("prompt_tokens", 0)
            self.usage["completion_tokens"] += u.get("completion_tokens", 0)
            calls = msg.get("tool_calls") or []
            print(f"[turn {turn}] {meta['model']}: {(msg.get('content') or '').strip()[:160]}"
                  f"{'  → ' + ', '.join(c['function']['name'] for c in calls) if calls else ''}", flush=True)
            messages.append({k: v for k, v in msg.items() if k in ("role", "content", "tool_calls")} | {"role": "assistant"})
            entry = {"turn": turn, "model": meta["model"], "usage": u, "text": msg.get("content"), "tools": []}
            if not calls:
                nudges += 1
                if nudges > 2:
                    self._log(entry)
                    return self._end("stuck", "the model stopped calling tools", t0)
                messages.append({"role": "user", "content": "Act with a tool call (fill_many, click, ...) or call finish."})
                self._log(entry)
                continue
            for c in calls:
                name = c["function"]["name"]
                try:
                    args = json.loads(c["function"].get("arguments") or "{}")
                except json.JSONDecodeError:
                    args, result = None, json.dumps({"ok": False, "error": "arguments were not valid JSON; try again"})
                if args is not None:
                    if name == "finish":
                        entry["tools"].append({"name": name, "args": args})
                        self._log(entry)
                        return self._end(args.get("status", "done"), args.get("summary", ""), t0)
                    try:
                        result = await self.run_tool(name, args)
                    except Exception as e:
                        result = json.dumps({"ok": False, "error": f"{type(e).__name__}: {e}"})
                print(f"    {name}({json.dumps(args, ensure_ascii=False)[:150] if args else ''}) → {result.split(chr(10))[0][:150]}",
                      flush=True)
                entry["tools"].append({"name": name, "args": args, "result": result[:3000]})
                messages.append({"role": "tool", "tool_call_id": c.get("id") or name, "content": result})
            self._log(entry)
        return self._end("stuck", f"reached --max-turns {self.opts.max_turns}", t0)

    def _end(self, status, summary, t0):
        out = {"status": status, "summary": summary, "url": self.s.page.url, "seconds": round(time.time() - t0),
               "usage": self.usage, "log": str(self.log_path)}
        self._log({"end": out})
        return out


async def main():
    ap = argparse.ArgumentParser(description="An OpenRouter LLM drives a Scout browser session.")
    ap.add_argument("url")
    ap.add_argument("--task", default="Fill in every question on this form sensibly and stop before any final submission.")
    ap.add_argument("--business", help="business id from facts/businesses (its facts are given to the model)")
    ap.add_argument("--login", help="(informational) which credentials prefix the site uses, e.g. pathpoint")
    ap.add_argument("--model", help="comma-separated OpenRouter model ids (first = preferred)")
    ap.add_argument("--max-turns", type=int, default=25)
    ap.add_argument("--max-tokens", type=int, default=3000)
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--visual", action="store_true", help="also detect controls in the screenshot (OpenCV + OCR)")
    ap.add_argument("--allow-submit", action="store_true")
    ap.add_argument("--video", help="record a video into this folder")
    opts = ap.parse_args()
    task = opts.task + (f" Log in with the '{opts.login}' credentials first." if opts.login else "")
    async with async_playwright() as p:
        session = BrowserSession(headed=opts.headed, video_dir=opts.video, visual=opts.visual)
        info = await session.start(p)
        session.session_dir = info["session_dir"]
        try:
            result = await Agent(session, opts).run(opts.url, task)
        finally:
            closed = await session.close()
    print(json.dumps(result | {"video": closed.get("video")}, indent=1, default=str))


if __name__ == "__main__":
    asyncio.run(main())

#!/usr/bin/env python3
"""An LLM from OpenRouter drives a Scout browser session: it reads each page through Scout's tools (questions,
actions, messages) and answers from the facts you give it (any JSON object of name -> value).

    export OPENROUTER_API_KEY=sk-or-...
    python -m scout agent https://example.com/form --task "Fill in the contact form and stop before sending"
    python -m scout agent <login url> --facts my_business.json --login pathpoint --task "Start a GL quote ..."

Options: --model a,b (fallbacks; default openrouter.DEFAULT_MODELS or SCOUT_LLM_MODEL), --max-turns 25,
--headed, --visual (also find controls in the screenshot), --allow-submit (let it press a final Submit/Bind/Pay),
--video DIR --narrator NAME (record the run with on-screen captions), --notes FILE (site hints, repeatable).

Built for the free tier (20 requests a minute, 50 a day): one model call per turn, `fill_many` answers a whole
page in one call, and every action returns the updated page so the model never has to ask for it. Old page
views are trimmed from the conversation so small-context models keep working.

Everything is logged to <session dir>/llm_agent.jsonl (each turn's tool calls, results and token usage).
"""
import argparse
import asyncio
import base64
import datetime
import importlib.util
import json
import os
import re
import time
from pathlib import Path

from playwright.async_api import async_playwright

from scout import paths
from scout.llm import openrouter
from scout.tools.browser_tools import BrowserSession

CREDS = paths.CREDENTIALS
FINAL_SUBMIT = re.compile(r"\b(submit|bind|purchase|buy|pay|place order|confirm and send|checkout|check out|"
                          r"complete (my )?purchase|buy now|pay now)\b", re.I)
PAGE_LIMIT = 12000                         # characters of page view sent per tool result

SYSTEM = """You operate a web browser through Scout's tools to complete a task on a website.

How Scout shows a page: a list of Questions (id, kind, current value, options, "✱" = required, ⚠ = validation
message) and Actions (buttons and links, by id). You answer questions by id and press actions by id.

Rules:
- Ids include their prefix: questions are "q:…", actions are "a:…".
- Answer every question on a page in ONE fill_many call, then click the button that moves on (Next / Continue).
  Every tool result already includes the updated page, so you do not need to call observe after it.
- Use the business facts given below. When a yes/no question isn't covered by the facts, answer "No". When
  another required question isn't covered, choose the most conservative reasonable option and say so in finish.
- For dropdowns, give the option text exactly as listed. For search-as-you-type fields, pass `search` (what to
  type) and `value` (the option to pick).
- For usernames and passwords, use fill_secret with a credential key; you never see the values.
- If a fill result says ok=false, read its message and fix the answer once; do not loop on the same field. Some
  widgets fill themselves (picking an address suggestion also sets city, state and zip) or can't be read back: if
  the page shows no error for a field, move on with Next / Continue.
- The first page is already observed for you; only call observe when you expect the page to have changed.
- Never press a final Submit / Bind / Purchase / Pay button unless the task says so; when the form is ready to
  submit, call finish with status "ready_to_submit".
- If a result looks wrong or a control seems missing, call look to see the screenshot before retrying.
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
        "name": "look", "description": "See a screenshot of the visible page. Use it when a tool result seems to "
        "contradict what should be on screen, or when you can't find a control in the page view.",
        "parameters": {"type": "object", "properties": {
            "question": {"type": "string", "description": "what you want to check"}}}}},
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
        self.usage = {"prompt_tokens": 0, "completion_tokens": 0, "calls": 0, "cost_usd": 0.0}
        self.failed = {}                      # qid -> failed fill attempts (stops the model retrying one field forever)
        self.pending_image = None             # a screenshot from `look`, sent with the next request
        self._vision = None
        self.hook = None                      # site plug-in module (--hook), called after each action

    def _page(self, obs):
        t = obs.get("text") or json.dumps(obs, ensure_ascii=False, default=str)
        return t if len(t) <= PAGE_LIMIT else t[:PAGE_LIMIT] + "\n… (page view cut; ask for errors or scroll by answering)"

    async def run_tool(self, name, args):
        result = await self._run_tool(name, args)
        if self.hook and name in ("goto", "click", "fill_many", "fill_secret"):
            # a site plug-in (e.g. an MFA helper) gets a look after every action that can change the page
            try:
                note = await self.hook.after_action(self.s)
            except Exception as e:                           # noqa: BLE001
                note = f"site hook failed: {type(e).__name__}: {e}"
            if note:
                print(f"    [hook] {note}", flush=True)
                page = self._page(await self.s.observe())
                result = f"[site hook] {note}\n\n" + (result.split("\n\n", 1)[0] + "\n\n" + page
                                                         if "\n\n" in result else page)
        return result

    async def _run_tool(self, name, args):
        s = self.s
        if name == "observe":
            return self._page(await s.observe(visual=args.get("visual")))
        if name == "goto":
            r = await s.goto(args["url"])
            return json.dumps(r) + "\n\n" + self._page(await s.observe())
        if name == "errors":
            return (await s.errors())["text"]
        if name == "look":
            shot = await s.page.screenshot(type="jpeg", quality=60)          # the viewport: what a person sees
            self.pending_image = "data:image/jpeg;base64," + base64.b64encode(shot).decode()
            return "Screenshot of the visible page attached in the next message."
        if name == "fill_secret":
            key = args["key"]
            if key not in credential_keys():
                return json.dumps({"ok": False, "error": f"unknown credential key; available: {credential_keys()}"})
            qid = args["qid"] if args["qid"].startswith("q:") else "q:" + args["qid"]
            r = await s.fill_secret(qid, str(CREDS), key)
            return json.dumps(r)
        if name == "fill_many":
            results = []
            for a in args.get("answers") or []:
                if a.get("qid") and not a["qid"].startswith("q:") and "q:" + a["qid"] in s.questions:
                    a["qid"] = "q:" + a["qid"]               # models often drop the prefix
                if self.failed.get(a.get("qid"), 0) >= 2:
                    results.append({"qid": a.get("qid"), "ok": False, "skipped": True,
                                    "error": "this field already failed twice; not retrying. The read-back may simply not "
                                             "see its value: check the page's own messages (errors tool), then move on "
                                             "(Next / Continue). Only come back to it if the page reports it missing."})
                    continue
                try:
                    r = await s.fill(a["qid"], a["value"], search=a.get("search") or None)
                except Exception as e:                        # one bad answer doesn't stop the rest
                    r = {"ok": False, "error": f"{type(e).__name__}: {e}"}
                keep = ("qid", "ok", "now", "chose", "message", "error", "new_questions", "replaced_by")
                item = {k: r.get(k) for k in keep if r.get(k)}
                if not r.get("ok") and r.get("suggestions"):
                    item["options_seen"] = r["suggestions"][:25]     # so the model can pick one exactly next time
                results.append(item | {"qid": a.get("qid"), "ok": bool(r.get("ok"))})
                if not r.get("ok"):
                    self.failed[a.get("qid")] = self.failed.get(a.get("qid"), 0) + 1
            obs = await s.observe()
            return json.dumps(results, ensure_ascii=False, default=str) + "\n\n" + self._page(obs)
        if name == "click":
            target = args["target"]
            if not target.startswith("a:") and "a:" + target in s.actions:
                target = "a:" + target                         # models often drop the prefix
            a = s.actions.get(target)
            label = a["label"] if a else target
            if FINAL_SUBMIT.search(label or "") and not self.opts.allow_submit:
                return json.dumps({"ok": False, "error": f"blocked: '{label}' looks like a final submission. "
                                   "Call finish with status ready_to_submit instead (run with --allow-submit to allow)."})
            r = await s.click(target)
            keep = {k: r.get(k) for k in ("ok", "error", "hint", "clicked", "url", "navigated", "dialogs", "messages") if r.get(k)}
            return json.dumps(keep, ensure_ascii=False, default=str) + "\n\n" + self._page(await s.observe())
        return json.dumps({"ok": False, "error": f"unknown tool {name}"})

    def vision_models(self):
        """Models for a request that carries a screenshot: SCOUT_LLM_VISION_MODEL, else the configured models that
        accept images, else today's free image-capable tool models."""
        if self._vision is None:
            env = [m.strip() for m in os.environ.get("SCOUT_LLM_VISION_MODEL", "").split(",") if m.strip()]
            if env:
                self._vision = env
            else:
                try:
                    img = [m for m, _, has_img in openrouter.free_tool_models() if has_img]
                except Exception:                              # model list unavailable: try the configured ones
                    img = []
                self._vision = [m for m in self.models if m in img] or img[:3] or self.models
        return self._vision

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
        if self.opts.facts:
            vals = json.loads(Path(self.opts.facts).read_text(encoding="utf-8"))
            vals = {k: v for k, v in vals.items() if v not in (None, "", []) and not k.startswith("_")}
            facts_text = f"\n\nFacts ({Path(self.opts.facts).stem}):\n" + json.dumps(vals, ensure_ascii=False, default=str)
        for n in self.opts.notes:                         # site hints: what a recipe knows, as advice
            facts_text += f"\n\nSite notes ({Path(n).name}):\n" + Path(n).read_text(encoding="utf-8")
        creds = credential_keys()
        system = SYSTEM + (f"\n\nCredential keys you can use with fill_secret: {', '.join(creds)}" if creds else "") + facts_text
        first = await self.run_tool("goto", {"url": url})
        messages = [{"role": "system", "content": system},
                    {"role": "user", "content": f"Task: {task}\n\nThe browser is open at the start page (already observed; act on it directly):\n\n{first}"}]
        nudges = 0
        t0 = time.time()
        for turn in range(1, self.opts.max_turns + 1):
            self._trim(messages)
            wire = [{k: v for k, v in m.items() if not k.startswith("_")} for m in messages]
            with_image = any(m.get("_image") and isinstance(m["content"], list) for m in messages)
            try:
                msg, meta = openrouter.chat(wire, tools=TOOLS, models=self.vision_models() if with_image else self.models,
                                            max_tokens=self.opts.max_tokens, source="agent", run=Path(self.s.session_dir).name)
            except RuntimeError as e:
                if not with_image:
                    raise
                for m in messages:                            # no image model available: carry on without it
                    if m.get("_image") and isinstance(m["content"], list):
                        m["content"] = f"[screenshot could not be viewed: {str(e)[:120]}]"
                continue
            for m in messages:                                # a screenshot is looked at once, then dropped
                if m.get("_image") and isinstance(m["content"], list):
                    m["content"] = "[screenshot viewed]"
            u = meta["usage"]
            self.usage["calls"] += 1
            self.usage["prompt_tokens"] += u.get("prompt_tokens", 0)
            self.usage["completion_tokens"] += u.get("completion_tokens", 0)
            self.usage["cost_usd"] += u.get("cost") or 0
            calls = msg.get("tool_calls") or []
            print(f"[turn {turn}] {meta['model']}: {(msg.get('content') or '').strip()[:160]}"
                  f"{'  → ' + ', '.join(c['function']['name'] for c in calls) if calls else ''}", flush=True)
            messages.append({k: v for k, v in msg.items() if k in ("role", "content", "tool_calls")} | {"role": "assistant"})
            if self.s.narrator:                               # captions for recordings: what the model decided
                said = (msg.get("content") or "").strip()
                plan = ", ".join(c["function"]["name"] for c in calls)
                await self.s.narrate(f"turn {turn} ({meta['model'].split('/')[-1]}): {said[:90] + ' → ' if said else ''}{plan or 'no tool call'}")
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
            if self.pending_image:
                messages.append({"role": "user", "_image": True, "content": [
                    {"type": "text", "text": "Screenshot of the visible page (from look):"},
                    {"type": "image_url", "image_url": {"url": self.pending_image}}]})
                self.pending_image = None
            self._log(entry)
        return self._end("stuck", f"reached --max-turns {self.opts.max_turns}", t0)

    def _end(self, status, summary, t0):
        out = {"status": status, "summary": summary, "url": self.s.page.url, "seconds": round(time.time() - t0),
               "usage": self.usage, "log": str(self.log_path)}
        self._log({"end": out})
        # the run's own summary: runtime, LLM calls, tokens and cost, next to its logs
        run = {"run": Path(self.s.session_dir).name, "status": status, "summary": summary,
               "started": datetime.datetime.fromtimestamp(t0).isoformat(timespec="seconds"),
               "runtime_seconds": out["seconds"], "llm_calls": self.usage["calls"],
               "prompt_tokens": self.usage["prompt_tokens"], "completion_tokens": self.usage["completion_tokens"],
               "cost_usd": round(self.usage["cost_usd"], 6), "models": self.models, "final_url": out["url"]}
        (Path(self.s.session_dir) / "run_summary.json").write_text(json.dumps(run, indent=1))
        print(f"run {run['run']}: {status} · runtime {run['runtime_seconds']}s · {run['llm_calls']} LLM calls · "
              f"{run['prompt_tokens'] + run['completion_tokens']:,} tokens · ${run['cost_usd']:.4f}", flush=True)
        return out


async def main():
    ap = argparse.ArgumentParser(description="An OpenRouter LLM drives a Scout browser session.")
    ap.add_argument("url")
    ap.add_argument("--task", default="Fill in every question on this form sensibly and stop before any final submission.")
    ap.add_argument("--facts", help="JSON file of facts ({name: value}) the model answers from")
    ap.add_argument("--notes", action="append", default=[],
                    help="Markdown file of site hints (flow, quirks) added to the model's instructions; repeatable")
    ap.add_argument("--login", help="(informational) which credentials prefix the site uses, e.g. pathpoint")
    ap.add_argument("--model", help="comma-separated OpenRouter model ids (first = preferred)")
    ap.add_argument("--max-turns", type=int, default=25)
    ap.add_argument("--max-tokens", type=int, default=3000)
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--visual", action="store_true", help="also detect controls in the screenshot (OpenCV + OCR)")
    ap.add_argument("--allow-submit", action="store_true")
    ap.add_argument("--video", help="record a video into this folder")
    ap.add_argument("--hook", help="site plug-in (a .py file with `async def after_action(session) -> str | None`), "
                                   "called after each action; e.g. an MFA helper that clears a code screen")
    ap.add_argument("--cdp-port", type=int, help="open the browser's debugging port (for a hook that attaches to it)")
    ap.add_argument("--narrator", help="show on-screen captions (for recordings), prefixed with this name")
    opts = ap.parse_args()
    task = opts.task + (f" Log in with the '{opts.login}' credentials first." if opts.login else "")
    async with async_playwright() as p:
        session = BrowserSession(headed=opts.headed, video_dir=opts.video, narrator=opts.narrator, visual=opts.visual,
                                 cdp_port=opts.cdp_port)
        info = await session.start(p)
        session.session_dir = info["session_dir"]
        agent = Agent(session, opts)
        if opts.hook:
            spec = importlib.util.spec_from_file_location("site_hook", opts.hook)
            agent.hook = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(agent.hook)
            print(f"site hook: {opts.hook}", flush=True)
        try:
            result = await agent.run(opts.url, task)
        finally:
            closed = await session.close()
    print(json.dumps(result | {"video": closed.get("video")}, indent=1, default=str))


if __name__ == "__main__":
    asyncio.run(main())

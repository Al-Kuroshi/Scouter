#!/usr/bin/env python3
"""Deterministic form filler: replays a site recipe with the browser tools. No LLM involved.

A recipe (recipes/*.json) has:
  steps   the flow: goto, fill_secret, click, wait, answer_page, form_loop, check_no_warnings, extract_quote
  rules   question-text regex -> value expression over the truth data (or skip)
  cards   option-label regex -> which card/option to pick (for choices drawn as clickable cards)

On every page the runner observes the questions, answers each one a rule matches, answers "No" to any
required Yes/No question no rule covers (the recipe's default_answer), and stops with a report on any
other required question it can't answer. Every answer is logged with where it came from.

    python -m apps.insurance.recipe_runner recipes/pathpoint_gl.json facts --business morning_fork
    python -m apps.insurance.recipe_runner recipes/pathpoint_gl.json facts --business morning_fork --headed
(recipe paths are relative to apps/insurance/; "facts" = the fact library in apps/insurance/fact_library/)

Steps marked "final": true (the click that submits or generates the quote) are not run unless --allow-submit
is given; the run then ends with status "ready_to_submit" on the page just before it.
"""
import argparse
import asyncio
import datetime
import json
import re
import sys
import time
from pathlib import Path

from playwright.async_api import async_playwright, Error as PlaywrightError

from apps.insurance import answerer, form_check
from apps.insurance import facts as fact_lib
from scout import paths
from scout.tools.browser_tools import BrowserSession, match_score

HERE = Path(__file__).resolve().parent

US_TIMEZONES = {
    "America/Los_Angeles": "CA WA OR NV", "America/Phoenix": "AZ", "America/Denver": "CO UT NM WY MT ID",
    "America/Chicago": "TX IL MN WI IA MO KS NE OK AR LA MS AL TN SD ND", "America/Anchorage": "AK",
    "Pacific/Honolulu": "HI",
    "America/New_York": "NY NJ PA MA CT RI VT NH ME MD DE DC VA WV NC SC GA FL OH MI IN KY",
}
STATE_TZ = {st: tz for tz, states in US_TIMEZONES.items() for st in states.split()}


class RecipeError(RuntimeError):
    pass


def helpers(constants):
    def yesno(b):
        return "Yes" if b else "No"

    def mdy(iso):
        y, m, d = str(iso)[:10].split("-")
        return f"{m}{d}{y}"                      # digits in field order; the tool types them like a person

    def short_money(n):
        """1000000 -> "$1m", 500000 -> "$500k" (how some forms write limits)."""
        n = float(n)
        return f"${n / 1e6:g}m" if n >= 1e6 else f"${n / 1e3:g}k" if n >= 1e3 else f"${n:g}"

    def add_years(iso, n):
        """"2026-10-01" + 1 year -> "2027-10-01" (a policy period's end date)."""
        y, rest = str(iso)[:4], str(iso)[4:10]
        return f"{int(y) + int(n)}{rest}"

    def nth(items, i, key=None):
        """items[i][key], or None when the list is shorter (rows of a grid the applicant doesn't need)."""
        if not items or i >= len(items):
            return None
        return items[i] if key is None else items[i].get(key)
    return dict(constants, yesno=yesno, mdy=mdy, add_years=add_years, nth=nth, short_money=short_money, re_escape=re.escape, round=round, bool=bool, str=str, int=int, float=float,
                len=len, max=max, min=min, sum=sum, None_=None, True_=True)


class RecipeRunner:
    def __init__(self, recipe, truth, headed=False, max_minutes=20, video_dir=None, narrator=None,
                 business=None, allow_submit=False, ai_fallback=None, resume="auto"):
        self.video_dir, self.narrator = video_dir, narrator
        self.recipe, self.truth = recipe, truth
        self.business, self.allow_submit = business, allow_submit
        if truth.get("_fact_library"):                       # facts/: the fact library (derived facts included)
            if business not in fact_lib.business_ids():
                raise SystemExit(f"--business must be one of: {', '.join(fact_lib.business_ids())}")
            self.ns = fact_lib.values(business)
        elif "businesses" in truth:                          # carrier_info.legacy.json (old format)
            if business not in truth["businesses"]:
                raise SystemExit(f"--business must be one of: {', '.join(truth['businesses'])}")
            self.ns = dict(truth["businesses"][business]["answers"])
        else:                                                # truth.json
            root = truth.get(recipe.get("truth_root", "canonical_answers"), {})
            extra = (truth.get("tarzan_request") or {}).get("answers") or {}
            self.ns = {**extra, **root}                      # the recipe's own root wins
        self.env = helpers(recipe.get("constants", {}))
        self.headed = headed
        self.deadline = time.monotonic() + max_minutes * 60
        self.answers, self.defaults, self.skipped, self.problems = [], [], [], []
        self.result = {}
        self.form_map = form_check.load_map(recipe["_path"]) if recipe.get("_path") else None
        self.ai_fallback = ai_fallback                       # None (off), "api", "openrouter" or "queue"
        self.resume_mode = resume                            # auto | never | force (see plan_steps)
        self.state_path = (paths.OUTPUT / "run_state" / Path(recipe.get("_path", recipe["name"])).stem /
                           f"{business or 'default'}.json")
        self.state = json.loads(self.state_path.read_text()) if self.state_path.exists() else {}
        self.resuming, self.draft = False, None
        self.stop_at_url = None
        self.show_visual, self._shown = False, set()     # demo: draw what OpenCV + OCR see on each new page
        self.capture_bench = None                          # save screenshots + ground truth for the visual benchmark (python -m scout bench)
        self.ai_answers = []
        self.load_learned()
        self.page_checks = {}                                # page -> latest comparison with the form map
        self.stop_question, self.stop_check = None, None

    # ------------------------------------------------------------ expressions

    def value(self, expr, question=None):
        try:                                                 # `question` = the question's text, for shared rules
            return eval(expr, {"__builtins__": {}, **self.env, **self.ns, "question": question})   # trusted config
        except Exception as e:
            raise RecipeError(f"rule expression {expr!r} failed: {type(e).__name__}: {e}")

    def load_learned(self):
        """Rules the AI answerer wrote earlier (recipes/<carrier>.learned.json), used after the recipe's own."""
        self.learned = []
        if self.recipe.get("_path"):
            p = Path(self.recipe["_path"]).with_suffix(".learned.json")
            if p.exists():
                self.learned = json.loads(p.read_text())["rules"]

    def rule_for(self, question):
        q = question.lower()
        for rule in self.recipe["rules"] + self.learned:
            if re.search(rule["match"], q, re.I):
                return rule
        return None

    def ask_ai(self, q, obs):
        """No rule for a required question: ask the AI answerer for a rule over the fact library."""
        page = {"url": obs["url"], "headings": obs["headings"],
                "other_questions": [x["question"] for x in obs["questions"] if x["id"] != q["id"]][:40]}
        try:
            res = answerer.answer(self.recipe["_path"], self.business, q, page,
                                  lambda e: self.value(e, q["question"]), list(self.env), backend=self.ai_fallback)
        except answerer.NeedsAnswer as e:
            raise RecipeError(f"required question with no rule: {q['question']!r} ({q['kind']}); {e}")
        self.ai_answers.append({"question": q["question"], **{k: res.get(k) for k in
                                ("status", "ok", "value", "problem", "answered_by", "saved_to")},
                                "rule": res["reply"].get("rule"), "facts_used": res["reply"].get("facts_used")})
        if res["status"] == "missing_fact":
            mf = res["reply"]["missing_fact"]
            raise RecipeError(f"required question with no rule: {q['question']!r} ({q['kind']}); "
                              f"AI says a fact is missing: {mf['name']} ({mf['type']}): {mf['description']}")
        if not res["ok"]:
            raise RecipeError(f"required question with no rule: {q['question']!r} ({q['kind']}); "
                              f"AI rule rejected: {res['problem']}")
        print(f"    AI rule for {q['question'][:60]!r}: {res['reply']['rule']}  (saved for review)")
        self.load_learned()
        return res["value"]

    # ------------------------------------------------------------ run

    async def run(self):
        started = datetime.datetime.now()
        async with async_playwright() as p:
            self.s = BrowserSession(out_dir=paths.SESSIONS, headed=self.headed,
                                    video_dir=self.video_dir, narrator=self.narrator)
            await self.s.start(p)
            print(f"session folder: {self.s.run_dir}")
            try:
                if self.recipe.get("timezone_from_state") and self.ns.get("state") in STATE_TZ:
                    tz = STATE_TZ[self.ns["state"]]
                    await self.s.set_timezone(tz)
                    print(f"browser time zone: {tz} (applicant state {self.ns['state']})")
                steps = self.plan_steps()
                for i, step in enumerate(steps, 1):
                    self.note_draft()
                    if time.monotonic() > self.deadline:
                        raise RecipeError("time budget exceeded")
                    if step.get("final") and not self.allow_submit:
                        await self.s.screenshot("ready_to_submit")
                        obs = await self.s.observe()
                        blank = [q["question"] for q in obs["questions"] if q["kind"] == "choice" and not q["value"]
                                 and (q["required"] or self.recipe.get("all_questions_required"))]
                        self.result.update(status="incomplete" if blank else "ready_to_submit", url=self.s.page.url,
                                           held_back=self._describe(step), unanswered=blank)
                        if blank:
                            print(f"    still unanswered: {blank}")
                        print(f"[{i}/{len(steps)}] HOLDING: not running final step {step['do']} "
                              f"{self._describe(step)} (use --allow-submit)")
                        await self.s.narrate("Stopped before the final step: everything is filled in, nothing submitted")
                        await self.s.page.wait_for_timeout(4000)
                        break
                    print(f"[{i}/{len(steps)}] {step['do']} {self._describe(step)}")
                    await getattr(self, f"step_{step['do']}")(step)
                self.note_draft()
                self.result["status"] = self.result.get("status", "completed")
            except (RecipeError, PlaywrightError) as e:
                kind = form_check.classify(str(e)) if isinstance(e, RecipeError) else "browser_error"
                self.result.update(status="stopped", reason=str(e), url=self.s.page.url, failure={
                    "type": kind, "next_step": form_check.NEXT_STEP.get(kind, "ai_fallback"),
                    "question": self.stop_question, "page_check": self.stop_check,
                    "diagnosis": form_check.diagnose(kind, str(e), self.stop_question, self.stop_check)})
                print(f"STOPPED: {e}")
                print(f"    failure: {kind} -> {self.result['failure']['next_step']}"
                      + (f" ({self.result['failure']['diagnosis']})" if self.result['failure']['diagnosis'] else ""))
            finally:
                self.note_draft()
                self.save_state()
                self.result.update(recipe=self.recipe["name"], business=self.business, started=started.isoformat(timespec="seconds"),
                                   finished=datetime.datetime.now().isoformat(timespec="seconds"),
                                   answers=self.answers, defaulted_no=self.defaults, skipped=self.skipped,
                                   problems=self.problems, form_check=self.page_checks, ai_answers=self.ai_answers,
                                   session_dir=str(self.s.run_dir))
                (self.s.run_dir / "result.json").write_text(json.dumps(self.result, indent=2, ensure_ascii=False))
                print(f"result: {self.s.run_dir / 'result.json'}")
                closed = await self.s.close()
                if closed.get("video"):
                    self.result["video"] = closed["video"]
                    (self.s.run_dir / "result.json").write_text(json.dumps(self.result, indent=2, ensure_ascii=False))
                    print(f"video: {closed['video']}")
        return self.result

    # ------------------------------------------------------------ drafts: reopen after a failure

    def plan_steps(self):
        """The recipe's steps, or, when the last run of this business left a failed draft, the same steps with the
        'start a new draft' part replaced by the recipe's 'reopen the draft' steps (recipe["resume"])."""
        steps = self.recipe["steps"]
        res = self.recipe.get("resume")
        st = self.state
        if not res or self.resume_mode == "never":
            return steps
        failed_draft = st.get("status") == "failed" and st.get("draft")
        tries = st.get("resume_attempts", 0)
        if self.resume_mode == "force" and st.get("draft") or failed_draft and tries < res.get("max_attempts", 2):
            self.resuming, self.draft = True, st["draft"]
            skip = set(res["replace_steps"])
            first = next(i for i, s in enumerate(steps) if s.get("id") in skip)
            fmt = lambda v: v.format(draft_url=self.draft.get("url", "")) if isinstance(v, str) else v
            reopen = [{k: fmt(v) for k, v in s.items()} for s in res["steps"]]
            print(f"reopening the draft from the {'failed ' if st.get('status') == 'failed' else ''}run of {st.get('last_run')} "
                  f"(resume attempt {tries + 1} of {res.get('max_attempts', 2)}) instead of starting a new one")
            return steps[:first] + reopen + [s for s in steps[first:] if s.get("id") not in skip]
        if failed_draft:
            print(f"the previous draft failed {tries} resume attempt(s): starting a new draft")
        return steps

    def note_draft(self):
        """Records the draft once the site has one (recipe resume.draft_exists_when_url), with its URL if it has an id."""
        res = self.recipe.get("resume")
        if not res or not getattr(self, "s", None) or not self.s.page:
            return
        url = self.s.page.url
        if re.search(res["draft_exists_when_url"], url):
            if self.draft is None:
                self.draft = {"created": datetime.datetime.now().isoformat(timespec="seconds"), "session": str(self.s.run_dir)}
                print("    (a draft now exists on the site)")
            if res.get("draft_url_pattern"):
                m = re.search(res["draft_url_pattern"], url)
                if m:
                    self.draft["url"] = m.group(1)

    def save_state(self):
        if not self.recipe.get("resume") or not self.business:
            return
        ok = self.result.get("status") in ("completed", "ready_to_submit")
        st = {"last_run": datetime.datetime.now().isoformat(timespec="seconds"), "status": "ok" if ok else "failed",
              "draft": self.draft, "session": str(self.s.run_dir),
              "reason": None if ok else self.result.get("reason")}
        if self.resuming and not ok:
            st["resume_attempts"] = self.state.get("resume_attempts", 0) + 1
        self.result["draft"] = {"reopened": self.resuming, **(self.draft or {})}
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(json.dumps(st, indent=2, ensure_ascii=False))

    @staticmethod
    def _describe(step):
        return " ".join(f"{k}={v!r}" for k, v in step.items() if k not in ("do", "final"))

    # ------------------------------------------------------------ steps

    async def step_goto(self, step):
        await self.s.goto(step["url"])

    async def step_fill_secret(self, step):
        for attempt in range(4):                       # a login form can render a few seconds after the page loads
            obs = await self.s.observe()
            try:
                q = self._find_question(obs, step["question"])
                break
            except RecipeError:
                if attempt == 3:
                    raise
                await self.s.page.wait_for_timeout(3000)
        cred = self.recipe["credentials"]
        res = await self.s.fill_secret(q["id"], paths.CREDENTIALS, f"{cred['key']}.{step['key']}")
        if not res["ok"]:
            raise RecipeError(f"could not fill {step['question']}: {res}")

    async def step_click(self, step):
        if "action_expr" in step:                               # the button's text depends on the business
            step = dict(step, action=self.value(step["action_expr"]))
        obs = await self.s.observe()
        action = self._find_action(obs, step["action"])
        if action is None:
            if step.get("optional"):
                print("    (not present, skipped)")
                return
            raise RecipeError(f"no action matching {step['action']!r}; actions: {[a['label'] for a in obs['actions']][:30]}")
        res = await self.s.click(action["id"])
        if not res["ok"]:                                     # an overlay may still have been fading out
            await self.s.page.wait_for_timeout(4000)
            action = self._find_action(await self.s.observe(), step["action"]) or action
            res = await self.s.click(action["id"])
        if not res["ok"]:
            raise RecipeError(f"click {action['label']!r} failed: {res.get('error')}")
        print(f"    clicked {action['label']!r} -> {res['url']}")

    async def step_wait(self, step):
        if "action_expr" in step:
            step = dict(step, action=self.value(step["action_expr"]))
        end = time.monotonic() + step.get("timeout", 30)
        last_reload = time.monotonic()
        while time.monotonic() < end:
            if step.get("reload_every") and time.monotonic() - last_reload > step["reload_every"]:
                await self.s.page.reload(wait_until="domcontentloaded")   # results that only show after a refresh
                await self.s._settle(5000)
                last_reload = time.monotonic()
                print("    (reloaded, still waiting)")
            url = self.s.page.url
            ok = True
            if "url" in step:
                ok &= step["url"] in url
            if "url_not" in step:
                ok &= step["url_not"] not in url
            if "heading" in step or "action" in step:
                obs = await self.s.observe()
                if "heading" in step:
                    ok &= any(re.search(step["heading"], h, re.I) for h in obs["headings"] + [obs["title"]])
                if "action" in step:
                    ok &= self._find_action(obs, step["action"]) is not None
            if ok:
                return
            await self.s.page.wait_for_timeout(2000)
        raise RecipeError(f"timed out waiting for {self._describe(step)} (now at {self.s.page.url})")

    async def step_answer_page(self, step):
        for _ in range(10):                                   # the page may still be loading its questions
            if (await self.s.observe())["questions"]:
                break
            await self.s.page.wait_for_timeout(2000)
        await self.answer_page()
        if step.get("then"):
            await self.step_click({"action": step["then"]})

    async def step_form_loop(self, step):
        retries = {}
        for page in range(step.get("max_pages", 8) + 4):
            if step["until_url"] in self.s.page.url:
                return
            url = self.s.page.url
            print(f"    page {page + 1}: {url.split('/')[-1]}")
            if self.stop_at_url and re.search(self.stop_at_url, url):
                raise RecipeError(f"stopped on purpose at {url} (--stop-at-url, for testing resume)")
            action = None
            for attempt in range(5):                          # the page may still be loading its content
                if step.get("dismiss"):                       # pop-ups that cover the form ("No businesses found")
                    obs = await self.s.observe()
                    pop = self._find_action(obs, step["dismiss"])
                    if pop is not None:
                        await self.s.click(pop["id"])
                        print(f"    dismissed {pop['label']!r}")
                await self.answer_page()
                obs = await self.s.observe()
                action = self._find_action(obs, step["next"])
                if action is not None:
                    break
                print(f"    no enabled {step['next']!r} yet; waiting for the page (attempt {attempt + 1})")
                await self.s.page.wait_for_timeout(4000)
            if action is None:
                errs = await self.s.errors()
                raise RecipeError(f"no enabled {step['next']!r} button on {url}: {errs['text']}")
            res = await self.s.click(action["id"])
            for _ in range(int(step.get("advance_wait", 20) / 2)):   # some sites look things up before moving on
                if self.s.page.url != url:
                    break
                await self.s.page.wait_for_timeout(2000)
            res["url"] = self.s.page.url
            if self.s.page.url == url:
                errs = await self.s.errors()
                if errs["question_messages"] or errs["page_messages"]:
                    raise RecipeError(f"'{action['label']}' did not advance from {url}: {errs['text']}")
                fallback = self._find_action(await self.s.observe(), step["fallback"]) if step.get("fallback") else None
                if fallback is None and retries.get(url, 0) < 2:
                    # no errors shown: the page was probably still loading when it was answered; answer it again
                    retries[url] = retries.get(url, 0) + 1
                    print(f"    '{action['label']}' did not advance and no errors shown; answering the page again")
                    await self.s.page.wait_for_timeout(3000)
                    continue
                if fallback is None:
                    raise RecipeError(f"'{action['label']}' did not advance from {url} and shows no errors")
                print(f"    '{action['label']}' did not advance and no errors shown; using '{fallback['label']}'")
                res = await self.s.click(fallback["id"])
            print(f"    -> {res['url'].split('/')[-1]}")
        raise RecipeError("form_loop exceeded max_pages")

    async def step_flow_loop(self, step):
        """State-driven screens: answer what's there, press whichever advance button exists, wait while the
        site is processing, until the URL says we've arrived. Tolerates skipped or reordered screens."""
        end = time.monotonic() + step.get("timeout", 300)
        forced = {}                                           # pages whose blank questions are treated as required
        since, last_url = time.monotonic(), None
        while time.monotonic() < end:
            if step["until_url"] in self.s.page.url:
                return
            if self.s.page.url != last_url:
                since, last_url = time.monotonic(), self.s.page.url
            elif time.monotonic() - since > step.get("stall", 180):
                obs = await self.s.observe()                   # stuck: say what the page wants instead of timing out
                blank = [q["question"][:70] for q in obs["questions"] if q["value"] in (None, "")][:5]
                raise RecipeError(f"no progress on {self.s.page.url} for {step.get('stall', 180)}s; blank: {blank}; "
                                  f"buttons: {[a['label'] for a in obs['actions'] if not a['disabled']][:12]}")
            obs = await self.s.observe()
            page_text = " ".join(obs["headings"] + [a["label"] for a in obs["actions"]])
            if step.get("wait_while") and re.search(step["wait_while"], page_text, re.I):
                print("    (site is processing, waiting)")
                await self.s.page.wait_for_timeout(5000)
                continue
            pop = await self._popup_to_dismiss(obs, step)
            if pop is not None:                               # pop-ups and tips that cover the page
                await self.s.click(pop["id"])
                print(f"    dismissed {pop['label']!r}")
                continue
            await self.answer_page(force=forced.get(self.s.page.url, False))
            obs = await self.s.observe()
            advance = step["advance"]
            for key, pattern in (step.get("advance_by_page") or {}).items():   # each page's own forward button
                if key in self.s.page.url:
                    advance = pattern
            action = self._find_action(obs, advance)
            if action is None:
                blank = [q for q in obs["questions"] if q["value"] in (None, "")]
                if blank and not forced.get(self.s.page.url):
                    # no way forward yet and questions left blank: they are what blocks the page, so answer them
                    # as if required (rules, the default No, or the AI fallback)
                    forced[self.s.page.url] = True
                    print(f"    no way forward: answering {len(blank)} blank question(s) as required")
                    continue
                await self.s.page.wait_for_timeout(3000)
                continue
            url = self.s.page.url
            res = await self.s.click(action["id"])
            print(f"    clicked {action['label']!r} -> {res['url']}")
            if self.s.page.url == url and not res.get("navigated"):
                await self.s.page.wait_for_timeout(2000)
        raise RecipeError(f"flow_loop timed out before reaching {step['until_url']!r} (at {self.s.page.url})")

    async def step_check_no_warnings(self, step):
        obs = await self.s.observe()
        warnings = [m for m in obs["messages"] if re.search(r"incomplete|required|must|error|invalid", m, re.I)]
        if warnings:
            raise RecipeError(f"review page shows warnings: {warnings}")

    async def step_extract_quote(self, step):
        text = (await self.s.text())["text"]
        head = next((h for h in (await self.s.observe())["headings"] if re.search("quot|declin|refer", h, re.I)), "")
        quote = {"status_heading": head, "url": self.s.page.url}
        m = re.search(r"\n([^\n]+)\n+AM Best Rating ([A-Z+\-]+)\n+(\$[\dMK/$.,]+)\n+([^\n]+)\n+(\$[\d,]+\.\d{2})\n+Policy total cost", text)
        if m:
            quote.update(carrier=m.group(1).strip(), am_best=m.group(2), limits=m.group(3), limits_basis=m.group(4).strip(),
                         premium_total=m.group(5))
        else:
            prices = re.findall(r"\$[\d,]+\.\d{2}", text)
            quote["premiums_found"] = prices
        self.result["quote"] = quote
        print(f"    QUOTE: {json.dumps(quote)}")
        await self.s.narrate(f"QUOTED — {quote.get('carrier')} {quote.get('limits')} · {quote.get('premium_total')} total")
        await self.s.page.wait_for_timeout(6000)             # hold the final frame in the recording

    # ------------------------------------------------------------ page answering

    OVERLAY = ("[role=dialog],[role=alertdialog],[aria-modal=true],dialog,[class*=modal i],[class*=popover i],"
               "[class*=tooltip i],[class*=toast i],[class*=banner i],[class*=snackbar i],[class*=cookie i]")

    async def _popup_to_dismiss(self, obs, step):
        """A dismiss button to press: one the runs pressed (step["dismiss"]), or one matching the generic pattern
        (step["dismiss_generic"]) that sits inside a pop-up. A page's own "close" link (exit the wizard) is not."""
        if step.get("dismiss"):
            pop = self._find_action(obs, step["dismiss"])
            if pop is not None:
                return pop
        if step.get("dismiss_generic"):
            for a in obs["actions"]:
                if a["disabled"] or not re.search(step["dismiss_generic"], a["label"].strip(), re.I):
                    continue
                try:
                    loc = await self.s._loc(self.s.actions[a["id"]]["_el"])
                    if await loc.evaluate(f"e => !!e.closest({json.dumps(self.OVERLAY)})"):
                        return a
                except Exception:                              # noqa: BLE001
                    continue
        return None

    async def answer_page(self, force=False):
        """Answers every question on the current page; repeats while answers reveal new questions."""
        if self.capture_bench:
            page_key = "cap:" + self.s.page.url.split("?")[0]
            if page_key not in self._shown:
                self._shown.add(page_key)
                from scout.vision import bench as visual_bench
                await self.s.observe()
                n = len([k for k in self._shown if k.startswith("cap:")])
                await visual_bench.capture_page(self.s.page, visual_bench.BENCH / self.capture_bench,
                                                f"{self.business}_{n:02d}_", screens=6)
        if self.show_visual:
            page_key = self.s.page.url.split("?")[0]
            if page_key not in self._shown:
                self._shown.add(page_key)
                await self.s.observe()
                await self.s.show_visual()
        done = set()
        for _ in range(5):
            obs = await self.s.observe()
            progressed = False
            seen_counts = {}
            for q in obs["questions"]:
                rule = self.rule_for(q["question"])
                n = seen_counts.get(id(rule), 0) if rule else 0
                if rule:
                    seen_counts[id(rule)] = n + 1
                if q["id"] in done:
                    continue
                if rule and rule.get("skip"):
                    done.add(q["id"])
                    continue
                source = "rule"
                if rule and "values" in rule:
                    if n >= len(rule["values"]):
                        continue
                    wanted = self.value(rule["values"][n], q["question"])
                elif rule:
                    wanted = self.value(rule["value"], q["question"])
                elif (q["required"] or force or self.recipe.get("all_questions_required")) and q["value"] in (None, "") \
                        and q["kind"] == "choice" and \
                        any(o.strip().lower() == "no" for o in q["options"] or []):
                    wanted, source = self.recipe.get("default_answer", "No"), "default"
                elif (q["required"] or force or self.recipe.get("all_questions_required")) and q["value"] in (None, ""):
                    self.stop_question = q["question"]
                    self.stop_check = self.check_against_map(obs)
                    if not self.ai_fallback:
                        self.problems.append({"url": obs["url"], "question": q["question"], "id": q["id"], "kind": q["kind"]})
                        raise RecipeError(f"required question with no rule: {q['question']!r} ({q['kind']})")
                    try:
                        wanted, source = self.ask_ai(q, obs), "ai"
                    except RecipeError:
                        self.problems.append({"url": obs["url"], "question": q["question"], "id": q["id"], "kind": q["kind"]})
                        raise
                    self.stop_question = self.stop_check = None
                else:
                    continue
                if wanted is None:
                    self.skipped.append(q["question"])
                    done.add(q["id"])
                    continue
                if q["value"] not in (None, "") and self.s._value_matches(q, wanted):
                    done.add(q["id"])
                    continue
                context = [self.value(c) for c in rule.get("context", [])] if rule else []
                search = self.value(rule["search"]) if rule and rule.get("search") else None
                res = await self.s.fill(q["id"], wanted, context, search)
                if not res.get("ok") and q["kind"].startswith("dropdown"):
                    # a first search can come back empty while the site loads its option list: try once more
                    await self.s.page.wait_for_timeout(2000)
                    res = await self.s.fill(q["id"], wanted, context, search)
                entry = {"page": obs["url"].split("/")[-1].split("?")[0], "question": q["question"], "value": wanted,
                         "source": source, "now": res.get("now"), "ok": res.get("ok")}
                self.answers.append(entry)
                if source == "default":
                    self.defaults.append(q["question"])
                tail = " (default)" if source == "default" else ""
                if not res.get("ok"):
                    tail += f" -> now {res.get('now')!r}"
                print(f"    {'✓' if res.get('ok') else '✗'} {q['question'][:70]!r} = {wanted!r}{tail}")
                done.add(q["id"])
                progressed = True
                if res.get("new_questions"):
                    break                                   # re-observe: the page changed shape
            progressed |= await self.answer_cards()
            progressed |= await self.tick_none_of_the_above()
            if not progressed:
                self.check_against_map(await self.s.observe())
                return

    NONE_OPTION = re.compile(r"^(none of the above|none|none apply|none of these|not applicable|n/?a)\W*$", re.I)

    async def tick_none_of_the_above(self):
        """A list of checkboxes with nothing ticked and a "None of the above" option: tick it. The same policy
        as answering "No" to a yes/no question the facts don't cover. Consecutive checkboxes form a list."""
        obs = await self.s.observe()
        ticked_any, changed = False, False
        for q in obs["questions"]:
            if q["kind"] != "checkbox":
                ticked_any = False                            # a different kind of question ends the list
                continue
            if self.NONE_OPTION.match(q["question"].strip()):
                if not ticked_any and not q["value"]:
                    res = await self.s.fill(q["id"], True)
                    self.answers.append({"page": obs["url"].split("/")[-1].split("?")[0], "question": q["question"],
                                         "value": True, "source": "default", "ok": res.get("ok")})
                    self.defaults.append(q["question"])
                    print(f"    {'✓' if res.get('ok') else '✗'} {q['question']!r} = True (default: nothing else ticked)")
                    changed = True
                ticked_any = False                            # "None of the above" closes its list
                continue
            ticked_any = ticked_any or bool(q["value"])
        return changed

    def check_against_map(self, obs):
        """Compares this page with the form map; prints what differs; keeps the latest result per page."""
        chk = form_check.check_page(self.form_map, obs["url"], obs["questions"])
        self.page_checks[chk["page"]] = chk
        for f in chk["findings"]:
            print(f"    {'!' if f.get('severity') == 'warn' else 'i'} form map: {f['type']}: {f['question'][:80]!r}")
        return chk

    async def answer_cards(self):
        """Choices drawn as clickable cards (class codes, experience ranges): click the one the truth says."""
        obs = await self.s.observe()
        labels = [(a["id"], a["label"]) for a in obs["actions"]] + \
                 [(q["id"], q["question"]) for q in obs["questions"] if q["kind"] == "choice" and len(q["options"] or []) == 1]
        clicked = False
        for card in self.recipe.get("cards", []):
            if card.get("when_url") and card["when_url"] not in obs["url"]:
                continue
            group = [(i, l) for i, l in labels if re.search(card["options"], l.strip(), re.I)]
            if not group:
                continue
            wanted = self.value(card["value"])
            exact_only = False
            if wanted is None and card.get("fallback"):
                # no table entry for this business yet: an option showing the fact's own value ("16910") is it
                wanted, exact_only = self.value(card["fallback"]), True
            if wanted is None:
                continue                                     # no entry for this business (a table not yet learned)
            best = max(group, key=lambda x: match_score(x[1], wanted))
            for _ in range(8 if card.get("when_url") and match_score(best[1], wanted) < 1000 else 0):
                await self.s.page.wait_for_timeout(3000)          # the list of cards may still be loading
                obs = await self.s.observe()
                labels = [(a["id"], a["label"]) for a in obs["actions"]]
                group = [(i, l) for i, l in labels if re.search(card["options"], l.strip(), re.I)]
                best = max(group, key=lambda x: match_score(x[1], wanted))
                if match_score(best[1], wanted) >= 1000:
                    break
            if match_score(best[1], wanted) < 1000:
                if exact_only:
                    continue                                 # the fact's value isn't among the options: leave it
                raise RecipeError(f"no card exactly matching {wanted!r} among {[l for _, l in group][:10]}")
            already = any(q["id"] == best[0] and q["value"] for q in obs["questions"])
            if already or ("card:" + str(wanted)) in [a.get("question") for a in self.answers]:
                continue
            if best[0].startswith("a:") and await self.s.is_selected(best[0]):
                self.answers.append({"page": obs["url"].split("/")[-1].split("?")[0], "question": "card:" + str(wanted),
                                     "value": wanted, "source": "card", "ok": True, "already_selected": True})
                print(f"    = card {best[1]!r} (already selected)")
                continue
            target = best[0] if best[0].startswith("a:") else "a:" + best[0][2:]
            res = await self.s.click(target if target in {a["id"] for a in obs["actions"]} else best[1])
            self.answers.append({"page": obs["url"].split("/")[-1].split("?")[0], "question": "card:" + str(wanted),
                                 "value": wanted, "source": "card", "ok": res.get("ok")})
            print(f"    {'✓' if res.get('ok') else '✗'} card {best[1]!r}")
            clicked = True
        return clicked

    # ------------------------------------------------------------ lookup

    @staticmethod
    def _find_question(obs, pattern):
        for q in obs["questions"]:
            if re.search(pattern, q["question"], re.I):
                return q
        raise RecipeError(f"no question matching {pattern!r}")

    @staticmethod
    def _find_action(obs, pattern):
        for a in obs["actions"]:
            if re.search(pattern, a["label"].strip(), re.I) and not a["disabled"]:
                return a
        return None


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("recipe")
    ap.add_argument("truth")
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--max-minutes", type=float, default=20)
    ap.add_argument("--video", help="record a video into this folder")
    ap.add_argument("--narrator", help="show the showcase overlay with this name in captions")
    ap.add_argument("--business", help="which business in the fact library (fact_library/businesses/<id>.json) to use")
    ap.add_argument("--allow-submit", action="store_true", help="also run the final (submit / get quote) step")
    ap.add_argument("--resume", choices=["auto", "never", "force"], default="auto",
                    help="auto: reopen the draft a failed run left (up to the recipe's max_attempts), else start new; "
                         "never: always start a new draft; force: reopen the last draft even if that run succeeded")
    ap.add_argument("--stop-at-url", help="fail on purpose when a page URL matches this regex (to test resuming)")
    ap.add_argument("--capture-bench", metavar="NAME", help="save screenshots + ground truth of each page for the visual benchmark (python -m scout bench)")
    ap.add_argument("--show-visual", action="store_true",
                    help="demo: on each new page, draw what the visual pass (OpenCV shapes + OCR) recognises, for recordings")
    ap.add_argument("--ai-fallback", choices=["api", "openrouter", "queue"],
                    help="ask the AI answerer for questions with no rule (api = Claude; openrouter = OpenRouter model, "
                         "SCOUT_LLM_MODEL; queue = output/answers/pending.json)")
    opts = ap.parse_args()
    rpath = HERE / opts.recipe if not Path(opts.recipe).exists() else Path(opts.recipe)
    recipe = dict(json.loads(rpath.read_text()), _path=str(rpath))
    tpath = HERE / opts.truth if not Path(opts.truth).exists() else Path(opts.truth)
    if opts.truth in ("facts", "fact_library"):
        tpath = HERE / "fact_library"
    truth = {"_fact_library": True} if tpath.is_dir() else json.loads(tpath.read_text())
    runner = RecipeRunner(recipe, truth, opts.headed, opts.max_minutes, opts.video, opts.narrator,
                          opts.business, opts.allow_submit, opts.ai_fallback, opts.resume)
    runner.stop_at_url = opts.stop_at_url
    runner.show_visual = opts.show_visual
    runner.capture_bench = opts.capture_bench
    result = asyncio.run(runner.run())
    q = result.get("quote") or {}
    print(f"\n{result['status'].upper()}" + (f": {q.get('carrier')} {q.get('premium_total')}" if q else
                                           f": {result.get('reason') or result.get('held_back')}"))
    return 0 if (result["status"] == "completed" and q) or result["status"] == "ready_to_submit" else 1


if __name__ == "__main__":
    sys.exit(main())

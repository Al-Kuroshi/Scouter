#!/usr/bin/env python3
"""Writes a recipe from driven runs: turns session logs (an LLM agent's exploration, or any run of the browser
tools) into a recipe the recipe runner can replay for any business, with no LLM.

    python -m apps.insurance.recipe_writer --run output/sessions/<run>:morning_fork --name pathpoint_auto
    python -m apps.insurance.recipe_writer --run <session>:morning_fork --run <session>:harborline_electric \\
        --name pathpoint_auto --ai openrouter

Each --run is one session folder (with actions.jsonl) and the business whose facts it used. More runs make a
better recipe: every rule must give *each* run's business the answer that run gave, which weeds out rules that
only fit one business by coincidence, and runs of different kinds of business fill in their own pages.

  flow     the login steps (goto, fill_secret, sign-in click), then one flow_loop that answers each page and
           presses that page's own forward button (learned per page from the runs). Pop-ups that the runs
           dismissed are dismissed. The final Submit is added as a held-back final step.
  answers  each question becomes a rule "question text -> expression over facts", tried in this order and kept
           only if it reproduces every run's answer:
             - yes/no from a boolean fact, or from a comparison of a number fact ("more than 50% of receipts from
               liquor?" -> yesno(alcohol_sale_pct > 50)), chosen by how well the question matches the fact's
               description and example questions
             - a fact with the same value (city, zip, revenue, "CA" ~ "California", "LLC" ~ ...), or a date built
               from a date fact (the policy end = effective date + 1 year)
             - an option named by a fact's value (restaurant -> "Restaurants"), via a small table
             - with --ai openrouter: an LLM rule, told the answers the runs gave, checked the same way
             - the literal answer when every run gave the same one (flagged for review); otherwise no rule
  cards    options picked by clicking (class codes, experience ranges) become card rules on the fact the page's
           question is about: a number in the option's range, or a table fact -> label built from all runs.

The recipe records where it came from ("generated_from") and lists what to review ("review").
"""
import argparse
import datetime
import json
import re
import sys
from pathlib import Path

from apps.insurance import facts as fact_lib
from apps.insurance.recipe_runner import HERE, STATE_TZ, helpers
from scout.page import probe
from scout.tools.browser_tools import as_bool, in_range, match_score

ADVANCE = re.compile(r"^(next|continue|enter|start submission|start|review|sign in|log ?in|save( and continue)?|"
                     r"proceed|get (a )?quote|done|finish|apply)$", re.I)
DISMISS = re.compile(r"^(got it|no thanks|(close|dismiss|hide)\b.*|skip( for now)?|ok|okay|accept( all)?( cookies)?|"
                     r"not now|later|x|×)$", re.I)
FINAL = re.compile(r"^(submit|bind|purchase|buy|pay|place order|submit application)$", re.I)
STOP = {"the", "a", "an", "of", "or", "and", "to", "is", "are", "in", "on", "for", "does", "do", "any", "has", "have",
        "your", "you", "applicant", "applicants", "insured", "business", "this", "that", "with", "be", "what",
        "which", "how", "many", "it", "as", "at", "by", "if", "there", "please", "select", "all", "apply", "than",
        "establishment", "s", "ever", "other", "such", "e", "g"}
GENERIC = re.compile(r"^(none of the above|other|n/?a|yes|no|none|not applicable|all of the above)\W*$", re.I)
WAIT_WHILE = "analyzing|processing|hold tight|loading|please wait|one moment"


def tokens(text):
    return {w for w in re.findall(r"[a-z0-9]+", probe.norm(str(text))) if w not in STOP and len(w) > 1}


def page_key(url):
    """A stable name for a page: the last path segment that is a word ('classOfBusiness'), ids dropped."""
    segs = [s for s in re.sub(r"[?#].*", "", url).split("/") if s]
    words = [s for s in segs[2:] if re.fullmatch(r"[A-Za-z][A-Za-z_-]*", s)]
    return words[-1] if words else ""


def exact(label):
    return "^" + re.escape(label.strip().lower()) + "$"


class Writer:
    def __init__(self, runs, name, ai=None):
        self.runs = [(Path(s), b) for s, b in runs]
        self.name, self.ai = name, ai
        self.schema = fact_lib.load_schema()["facts"]
        self.ns = {b: fact_lib.values(b) for _, b in self.runs}
        self.constants = {}
        self.env = helpers(self.constants)
        self.review, self.how = [], {}

    # ------------------------------------------------------------ facts

    def fact_score(self, key, question):
        d = self.schema.get(key, {})
        q = probe.norm(question)
        if not GENERIC.match(q) and any(probe.norm(x) == q for x in d.get("example_questions", [])):
            return 100                                          # this exact wording was answered by this fact
        text = " ".join([key.replace("_", " "), d.get("description", "")] + d.get("example_questions", [])[:6])
        return len(tokens(question) & tokens(text))

    def evaluate(self, expr, question, business, extra=None):
        try:
            return eval(expr, {"__builtins__": {}, **self.env, **self.constants, **(extra or {}), **self.ns[business],
                               "question": question})
        except Exception:
            return None

    @staticmethod
    def same(got, want):
        if got is None:
            return False
        if isinstance(want, bool) or isinstance(got, bool):
            return as_bool(got) == as_bool(want)
        if str(got) == str(want):
            return True
        digits = lambda s: re.sub(r"\D", "", str(s))
        if digits(want) and len(digits(want)) >= 4 and digits(got) == digits(want):
            return True                                         # 850000 vs 850,000
        iso = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", str(got))
        if iso and digits(want) in (iso[2] + iso[3] + iso[1], iso[1] + iso[2] + iso[3]):
            return True                                         # 2027-10-01 vs 10012027 / 10/01/2027
        return match_score(str(got), want) >= 900 or match_score(str(want), got) >= 900

    def fits(self, expr, group, extra=None):
        """True when `expr` gives every run's business the answer that run gave."""
        return all(self.same(self.evaluate(expr, a["question"], a["business"], extra), a["value"]) for a in group)

    def candidates(self, group):
        """Expressions worth trying for a question, best first: [(expr, how)]."""
        a0 = group[0]
        q, v, b0 = a0["question"], a0["value"], a0["business"]
        facts = {k: x for k, x in self.ns[b0].items() if not k.startswith("_")}
        out = []
        yes_no = isinstance(v, bool) or (isinstance(v, str) and v.strip().lower() in ("yes", "no"))
        if yes_no:
            wrap = (lambda e: f"yesno({e})") if isinstance(v, str) else (lambda e: e)
            asked = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", q.replace(",", ""))]
            nums = list(dict.fromkeys(asked + [0.0]))          # the question's own numbers first, then "any"
            ql = q.lower()
            ops = ([">="] if re.search(r"at least|or more|minimum", ql) else []) + \
                  ([">"] if re.search(r"more than|over|exceed|greater|above|after", ql) else []) + \
                  (["<"] if re.search(r"less than|under|below|fewer|before", ql) else [])
            ops = list(dict.fromkeys(ops + [">", ">=", "<"]))   # the wording's operator first
            exprs = []
            for k, x in facts.items():
                score = self.fact_score(k, q)
                if score < 3:                                   # weak: any false fact "reproduces" a No
                    continue
                if isinstance(x, bool):
                    exprs += [(score, wrap(k)), (score, wrap(f"not {k}"))]
                elif isinstance(x, (int, float)):
                    own = k + " " + self.schema.get(k, {}).get("description", "")
                    for i, n in enumerate(nums):
                        n = int(n) if n == int(n) else n
                        if n and re.search(rf"(?<!\d){n}(?!\d)", own):
                            continue                             # part of the fact's meaning (gl_claims_5yr), not a threshold
                        exprs += [(score - 0.01 * (i * 3 + j), wrap(f"{k} {op} {n}")) for j, op in enumerate(ops)]
                elif isinstance(x, (str, list)) or x is None:
                    exprs.append((score, wrap(f"bool({k})")))
            return [(e, f"fact (match {s})") for s, e in sorted(exprs, key=lambda t: -t[0])]
        for k, x in facts.items():
            if isinstance(x, list) and x and not isinstance(x[0], (dict, list)) and self.same(x[0], v):
                out.append((f"nth({k}, 0)", "first item of a list fact", self.fact_score(k, q)))
            if isinstance(x, (dict, list, bool)) or x in (None, ""):
                continue
            if self.same(x, v):
                out.append((k, "fact with the same value", self.fact_score(k, q)))
            if self.schema.get(k, {}).get("type") == "date" or re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(x)):
                for e in (f"mdy({k})", f"add_years({k}, 1)", f"mdy(add_years({k}, 1))"):
                    if self.same(self.evaluate(e, q, b0), v):
                        out.append((e, "date from a fact", self.fact_score(k, q)))
        comp = self.composite(v, b0)
        if comp:
            out.append((comp, "several facts combined", 1))
        out.sort(key=lambda t: -t[2])
        common = isinstance(v, (int, float)) and abs(v) < 10 or str(v).strip() in ("0", "1")
        out = [(e, h) for e, h, s in out if s > 0 or not common or len(out) == 1]
        if isinstance(v, str) and len({a["value"] for a in group}) > 1 or (isinstance(v, str) and a0.get("options")):
            out += self.table_candidates(group)
        return out

    def composite(self, v, business):
        """A value made of several facts with separators ("2201 East 6th Street, Austin, TX 78702" ->
        address_line + ', ' + city + ', ' + state + ' ' + str(zip_code)), or None."""
        text = str(v)
        if len(text) < 6:
            return None
        facts = sorted(((k, str(x)) for k, x in self.ns[business].items() if not k.startswith("_")
                        and isinstance(x, (str, int)) and not isinstance(x, bool) and len(str(x)) >= 2),
                       key=lambda kv: -len(kv[1]))
        spans = []
        for k, x in facts:
            for m in re.finditer(re.escape(x), text, re.I):
                if not any(m.start() < e and m.end() > s0 for s0, e, _ in spans):
                    spans.append((m.start(), m.end(), k))
                    break
        spans.sort()
        if len(spans) < 2:
            return None
        parts, pos = [], 0
        for s0, e, k in spans:
            if text[pos:s0]:
                parts.append(repr(text[pos:s0]))
            parts.append(f"str({k})")
            pos = e
        if text[pos:]:
            parts.append(repr(text[pos:]))
        literal = "".join(text[a:b] for a, b in zip([0] + [e for _, e, _ in spans], [s0 for s0, _, _ in spans] + [len(text)]))
        return " + ".join(parts) if not re.sub(r"[\W_]", "", literal) else None   # only separators left over

    def table_candidates(self, group):
        """A lookup table fact value -> answer, learned from the runs ("sole_proprietor" -> "Individual"). A fact
        qualifies when it determines the answer in every run (same fact value, same answer) and it is about the
        question, or its values visibly name the answers ("restaurant" -> "Restaurants")."""
        q = group[0]["question"]
        out = []
        for k in self.ns[group[0]["business"]]:
            if k.startswith("_"):
                continue
            vals = [self.ns[a["business"]].get(k) for a in group]
            if any(isinstance(x, (dict, list, float)) or x in (None, "") or isinstance(x, bool) for x in vals):
                continue
            table = {}
            if any(table.setdefault(str(x), a["value"]) != a["value"] for x, a in zip(vals, group)):
                continue                                         # the same fact value got different answers
            if len(group) > 1 and len(set(table.values())) == 1 and len(table) > 1:
                continue                                         # the fact varies but the answer doesn't
            named = sum(match_score(a["value"], str(x)) >= 300 for x, a in zip(vals, group))
            if len({a["value"] for a in group}) == 1 and not named:
                continue                                         # one answer: any fact "explains" it unless it names it
            score = self.fact_score(k, q) + 2 * named + (1 if self.schema.get(k, {}).get("type") == "enum" else 0)
            if score >= 2:
                out.append((score, k, table))
        out.sort(key=lambda t: -t[0])
        result = []
        for score, k, table in out[:3]:
            name = next((n for n, t in self.constants.items() if t == table), None)   # the same table: reuse it
            if name is None:
                name = f"MAP_{k.upper()}"
                i = 2
                while name in self.constants:                    # another question's table on the same fact
                    name, i = f"MAP_{k.upper()}_{i}", i + 1
            result.append((f"{name}.get(str({k}))", f"table learned from the runs (match {score})", {name: table}))
        return result

    def ask_llm(self, group):
        """One LLM call: a rule over the facts that gives the answers the runs gave. Kept only if it fits them all."""
        from apps.insurance import answerer
        a0 = group[0]
        q = {"question": a0["question"], "kind": a0["kind"], "options": a0.get("options"), "required": True}
        static, user = answerer.build_request(self.name, q, {"url": a0["url"], "other_questions": []},
                                              self.ns[a0["business"]], fact_lib.load_schema())
        req = json.loads(user)
        req["answers_given_in_exploration"] = {a["business"]: a["value"] for a in group}
        req["facts_of_other_explored_businesses"] = {a["business"]: {k: v for k, v in self.ns[a["business"]].items()
                                                                      if not k.startswith("_")} for a in group[1:]}
        req["note"] = ("Earlier runs answered this question with answers_given_in_exploration (per business). Write "
                       "one rule over the facts that produces each of those answers, and the right answer for other "
                       "businesses. Use comparisons (x > 50), bool(x), yesno(...), mdy(...), add_years(iso, n).")
        try:
            reply, _ = answerer.ask_openrouter(static, json.dumps(req, ensure_ascii=False, default=str),
                                               run=f"recipe_writer/{self.name}")
        except Exception as e:                                   # noqa: BLE001
            print(f"    (LLM unavailable for {a0['question'][:50]!r}: {e})")
            return None
        rule = reply.get("rule") if reply.get("status") == "answered" else None
        return rule if rule and self.fits(rule, group) else None

    # ------------------------------------------------------------ the logs

    def read(self, session, business):
        events = [json.loads(l) for l in (session / "actions.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
        run = {"login": [], "advance": {}, "dismiss": set(), "answers": [], "cards": [], "final": None,
               "final_page": None, "timezone": False, "cred": None}
        hist, seen = [], {}                                     # observations, and every question seen by id
        occurrence = {}                                         # (page, wording) -> qids in page order
        logged_in = False
        for e in events:
            tool, args, res = e.get("tool"), e.get("args") or {}, e.get("result") or {}
            if tool == "observe" and res.get("questions") is not None:
                hist = (hist + [res])[-3:]
                for q in res["questions"]:
                    seen[q["id"]] = q
                continue
            obs = hist[-1] if hist else {}
            before = hist[-2] if len(hist) > 1 else obs          # a fill observes the page itself before it's logged
            url = before.get("url") or obs.get("url", "")
            if tool == "set_timezone":
                st = self.ns[business].get("state")
                run["timezone"] = STATE_TZ.get(st) == args.get("timezone_id")
            elif tool == "goto" and res.get("ok") and not logged_in and not run["login"]:
                run["login"].append({"do": "goto", "url": args["url"]})
            elif tool == "fill_secret" and res.get("ok"):
                q = seen.get(args["qid"])
                prefix, _, key = args["key"].rpartition(".")
                run["cred"] = prefix or run["cred"]
                run["login"].append({"do": "fill_secret", "question": exact(q["question"]) if q else args["qid"], "key": key})
            elif tool == "fill" and args.get("value") not in ("", None):          # a cleared field isn't an answer
                q = next((x for x in before.get("questions", []) if x["id"] == args["qid"]), None) or seen.get(args["qid"])
                if not q:
                    continue
                same_words = [x["id"] for x in before.get("questions", []) if x["question"] == q["question"]]
                ids = occurrence.setdefault((page_key(url), q["question"]), [])
                for i in same_words or [q["id"]]:                # the same wording twice (start and end date)
                    if i not in ids:
                        ids.append(i)
                run["answers"].append({"url": url, "page": page_key(url), "question": q["question"], "kind": q["kind"],
                                       "occ": ids.index(q["id"]) if q["id"] in ids else 0,
                                       "options": q.get("options"), "value": args["value"], "before": q.get("value"),
                                       "ok": bool(res.get("ok")), "context": args.get("context") or [], "chose": res.get("chose"),
                                       "business": business})
            elif tool == "click" and res.get("ok"):
                amap = {x["id"]: x for x in obs.get("actions", [])}
                label = (res.get("clicked") or amap.get(args["target"], {}).get("label") or args["target"]).strip()
                page = page_key(obs.get("url", ""))
                if not logged_in and any(s["do"] == "fill_secret" for s in run["login"]):
                    run["login"] += [{"do": "wait", "action": exact(label), "timeout": 60},
                                     {"do": "click", "action": exact(label)},
                                     {"do": "wait", "url_not": "/" + (page or "login"), "timeout": 60}]
                    logged_in = True
                elif DISMISS.match(label):
                    run["dismiss"].add(label.lower())
                elif ADVANCE.match(label) or res.get("navigated"):
                    run["advance"].setdefault(page, []).append(label.lower())
                else:                                           # an option picked by clicking it: a card
                    run["cards"].append({"url": obs.get("url", ""), "label": label, "business": business,
                                         "questions": [x["question"] for x in obs.get("questions", [])],
                                         "headings": obs.get("headings", []),
                                         "others": [x["label"] for x in obs.get("actions", [])]})
        if hist:
            final = next((x for x in hist[-1].get("actions", []) if FINAL.match(x["label"].strip())), None)
            if final:
                run["final"], run["final_page"] = final["label"].strip(), page_key(hist[-1]["url"])
        return run

    # ------------------------------------------------------------ the recipe

    def rule_for(self, group):
        a0 = group[0]
        prefilled = all(a["before"] not in (None, "") and (self.same(a["before"], a["value"])
                            or probe.norm(str(a["before"])) in probe.norm(str(a["value"]))) for a in group)
        rule = {"match": "^" + re.escape(a0["question"].strip().lower()) + "$"}   # the whole wording: sub-fields share prefixes
        expr = how = None
        for cand in self.candidates(group):
            e, h, extra = (cand + (None,))[:3]
            if self.fits(e, group, extra):
                expr, how = e, h
                self.constants.update(extra or {})             # a table is kept only when its rule is chosen
                break
        if expr is None and self.ai:
            expr = self.ask_llm(group)
            how = "LLM rule (checked)" if expr else None
        if expr is None and prefilled:                         # the site filled it and the runs kept it: leave it
            rule["value"], how = "None", "left as the site fills it"
            self.how[how] = self.how.get(how, 0) + 1
            return rule
        if expr is None:
            values = {json.dumps(a["value"]) for a in group}
            if len(values) > 1:
                self.review.append(f"no rule: answers differ by business and no fact explains them: {a0['question'][:80]!r} "
                                   f"{ {a['business']: a['value'] for a in group} }")
                self.how["none"] = self.how.get("none", 0) + 1
                return None
            expr, how = repr(a0["value"]), "literal"
            self.review.append(f"literal (same in {len(group)} run(s), not tied to a fact): {a0['question'][:80]!r} = {a0['value']!r}")
        if not all(a["ok"] for a in group):
            self.review.append(f"a run could not confirm this answer: {a0['question'][:80]!r}")
        rule["value"] = expr
        ctx = self.context_for(a0, expr)
        if ctx:
            rule["context"] = ctx
        self.how[how] = self.how.get(how, 0) + 1
        return rule

    def context_for(self, a, expr):
        """Facts that tell a search-as-you-type pick apart ("1111 21st Street" in Sacramento, not Santa Monica):
        the ones the run passed as context, else the ones that appear in the suggestion it chose but not in the
        typed value."""
        ns = self.ns[a["business"]]
        plain = {k: x for k, x in ns.items() if not k.startswith("_") and isinstance(x, (str, int)) and not isinstance(x, bool)
                 and str(x).strip() and k != expr}
        if a["context"]:
            names = [next((k for k, x in plain.items() if self.same(x, c)), None) for c in a["context"]]
            return names if all(names) else None
        chose, typed = probe.norm(str(a.get("chose") or "")), probe.norm(str(a["value"]))
        if not chose or not a["kind"].startswith("dropdown"):
            return None
        found = [(chose.find(probe.norm(str(x))), k) for k, x in plain.items()
                 if len(str(x)) >= 2 and re.search(rf"\b{re.escape(probe.norm(str(x)))}\b", chose)
                 and probe.norm(str(x)) not in typed]
        return [k for _, k in sorted(found)[:3]] or None

    def card_for(self, group, n):
        """Cards picked on one page. The page's question about them (the one sharing most words with the option
        labels) decides the fact: a number in the option's range, else a table fact -> label from all runs."""
        c0 = group[0]
        labels = {c["label"] for c in group}
        words = set().union(*(tokens(l) for l in labels))
        topic = max(c0["questions"] or [""], key=lambda q: len(tokens(q) & words))
        about = topic + " " + " ".join(c0["headings"][:3])
        card = {"options": ".+", "when_url": "/" + page_key(c0["url"]) if page_key(c0["url"]) else None}
        facts0 = {k: x for k, x in self.ns[c0["business"]].items() if not k.startswith("_") and x not in ("", None)
                  and not isinstance(x, (bool, dict, list))}
        if all(in_range(probe.norm(c["label"]), 1) is not None for c in group):
            ranged = [k for k, x in facts0.items() if isinstance(x, (int, float)) and self.fact_score(k, about) >= 2
                      and all(isinstance(self.ns[c["business"]].get(k), (int, float))
                              and in_range(probe.norm(c["label"]), self.ns[c["business"]][k]) for c in group)]
            if ranged:
                k = max(ranged, key=lambda k: self.fact_score(k, about))
                sibs = [l for l in c0["others"] if in_range(probe.norm(l), 1) is not None]
                card.update(options="^(" + "|".join(re.escape(l.strip().lower()) for l in sibs[:8]) + ")$" if len(sibs) > 1 else ".+",
                            value=k, _note=f"range option chosen by {k}")
                self.how["card (range)"] = self.how.get("card (range)", 0) + 1
                return {kk: v for kk, v in card.items() if v is not None}
        scored = sorted(((self.fact_score(k, about), k) for k in facts0 if not isinstance(facts0[k], float)), reverse=True)
        key = scored[0][1] if scored and scored[0][0] >= 2 else None
        if key and len({str(self.ns[c["business"]].get(key)) for c in group}) == len(labels):
            table = f"CARD_{n}_{key.upper()}"
            self.constants[table] = {str(self.ns[c["business"]].get(key)): c["label"] for c in group}
            card.update(value=f"{table}.get(str({key}))", fallback=key,     # no entry yet: try the fact's own value
                        _note=f"{key} -> label; add entries as other businesses are explored")
            self.how["card (table)"] = self.how.get("card (table)", 0) + 1
        elif len(labels) == 1:
            card["value"] = repr(c0["label"])
            self.review.append(f"card picked by its literal label: {c0['label'][:80]!r}")
            self.how["card (literal)"] = self.how.get("card (literal)", 0) + 1
        else:
            self.review.append(f"no card rule: different picks and no fact explains them: {sorted(labels)[:4]}")
            return None
        return {k: v for k, v in card.items() if v is not None}

    def write(self, out):
        runs = [self.read(s, b) for s, b in self.runs]
        first = runs[0]
        advance = {}
        for r in runs:
            for page, labels in r["advance"].items():
                advance.setdefault(page, set()).update(labels)
        dismiss = set().union(*(r["dismiss"] for r in runs))
        final_page = next((r["final_page"] for r in runs if r["final_page"]), None)
        final = next((r["final"] for r in runs if r["final"]), None)
        alt = lambda ls: "^(" + "|".join(sorted(re.escape(l) for l in ls)) + ")$"
        loop = {"do": "flow_loop", "until_url": "/" + (final_page or "review"),
                "advance": alt({l for ls in advance.values() for l in ls if l != "review"} or {"next"}),
                "advance_by_page": {"/" + p: alt(ls) for p, ls in advance.items() if p},
                "dismiss": alt(dismiss) if dismiss else None,             # the pop-ups the runs dismissed
                "dismiss_generic": DISMISS.pattern,                       # others, only inside a pop-up
                "wait_while": WAIT_WHILE, "timeout": 900}
        steps = list(first["login"]) + [{k: v for k, v in loop.items() if v is not None}]
        if final:
            steps += [{"do": "check_no_warnings"}, {"do": "wait", "action": exact(final), "timeout": 60},
                      {"do": "click", "action": exact(final), "final": True}]
        groups = {}
        for r in runs:                                          # the last answer each run gave to each question
            last = {}
            for a in r["answers"]:
                k = (a["page"], a["question"].strip().lower(), a.get("occ", 0))
                if a["ok"] or k not in last:
                    last[k] = a
            for k, a in last.items():
                groups.setdefault(k, []).append(a)
        rules, merged = [], {}
        for key in sorted(groups, key=lambda k: (k[0], k[1], k[2])):
            r = self.rule_for(groups[key])
            if r is None:
                continue
            if key[2] or (key[0], key[1], 1) in groups:         # asked more than once: one value per occurrence
                m = merged.setdefault(r["match"], {"match": r["match"], "values": []})
                m["values"] += ["None"] * (key[2] - len(m["values"])) + [r["value"]]
                if m not in rules:
                    rules.append(m)
            else:
                rules.append(r)
        card_groups = {}
        for r in runs:
            for c in r["cards"]:
                card_groups.setdefault(page_key(c["url"]), []).append(c)
        cards = [c for c in (self.card_for(g, i + 1) for i, g in enumerate(card_groups.values())) if c]
        recipe = {
            "name": self.name,
            "description": f"Written by recipe_writer from {len(runs)} run(s): " + ", ".join(f"{s.name} ({b})" for s, b in self.runs),
            "credentials": {"file": "credentials.json", "key": first["cred"]} if first["cred"] else None,
            "timezone_from_state": True if all(r["timezone"] for r in runs) else None,
            "default_answer": "No",
            "steps": steps,
            "rules": rules,
            "cards": cards,
            "constants": self.constants,
            "generated_from": {"runs": [{"session": str(s), "business": b} for s, b in self.runs],
                               "written": datetime.datetime.now().isoformat(timespec="seconds"), "how": self.how},
            "review": self.review,
        }
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({k: v for k, v in recipe.items() if v is not None}, indent=2, ensure_ascii=False))
        return recipe


def main(argv):
    ap = argparse.ArgumentParser(description="Write a recipe from driven runs' session logs.")
    ap.add_argument("--run", action="append", required=True, metavar="SESSION:BUSINESS",
                    help="a session folder (with actions.jsonl) and the business it used; repeat for more runs")
    ap.add_argument("--name", required=True, help="recipe name (written to recipes/<name>.json)")
    ap.add_argument("--out", help="output path (default: apps/insurance/recipes/<name>.json)")
    ap.add_argument("--ai", choices=["openrouter"], help="ask an LLM for rules the facts don't give directly")
    o = ap.parse_args(argv)
    runs = [tuple(r.rsplit(":", 1)) for r in o.run]
    out = Path(o.out) if o.out else HERE / "recipes" / f"{o.name}.json"
    r = Writer(runs, o.name, o.ai).write(out)
    print(f"wrote {out}")
    print(f"  {len(r['steps'])} steps, {len(r['rules'])} rules, {len(r['cards'])} cards from {len(runs)} run(s)")
    print(f"  by source: {r['generated_from']['how']}")
    for item in r["review"]:
        print(f"  review: {item}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

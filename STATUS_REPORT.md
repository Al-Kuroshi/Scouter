# Quote Automation: Status Report

*27 September 2026*

## Summary

The system can take a business's facts and fill a US insurance carrier's online application by itself, stopping just before submit or get-quote. It works on **two carriers**:
- **Pathpoint**: General Liability, demo site;
- **Pie Insurance**: Workers' Comp, live partner portal.

It has been run for **5 test businesses**, and **all 10 business/carrier pairs reach the stopping point**. Earlier, with submitting allowed, it produced a real Pathpoint quote ($11,333.26, Navigators) by both the AI-agent method and the no-AI recipe method.

Since then we've added:
- a **fact library** holding neutral facts;
- a **branch explorer** that maps where a form changes depending on the answers;
- **failure detection** against those maps;
- an **AI fallback** that writes new rules. It's tested offline but not connected to the API yet.

---

## What it can do

### Read and operate any web page (the Scout)
- Finds every question and button on a page, including shadow DOM, same-origin frames, scrolling panels, custom React/Vue controls, table grids ("Class Code (row 1)"), and field labels read by OCR when the page has none.
- Tells field types apart: text, date, Yes/No choice, dropdown, search-as-you-type dropdown, checkbox, cards.
- Fills fields like a person would, then reads each value back to confirm it took. It can also:
  - pick address suggestions in context;
  - type a short search term and then pick the full option;
  - match a number to a range option (70 → "51–75%");
  - open pick-only dropdowns;
  - wait for slow option lists;
  - survive redirects.
- Probe mode hovers and clicks elements to find hidden menus, with guardrails: it won't click delete, pay or logout, and can undo what it changed.
- Records videos with a visible cursor and captions (used for the showcase).

### Fill applications without AI (recipes)
- One recipe per carrier: the flow steps plus rules that map each question to facts.
  - **Pathpoint recipe:** about 90 rules and a 165-entry class-code table.
  - **Pie recipe:** about 50 rules.
- Deterministic and free to run. Every answer is logged with the rule that produced it.
- House rule: a required Yes/No question with no fact is answered "No", and that's logged.
- **Stops before the final step** (Pathpoint Submit, Pie's quote-generating Next) unless `--allow-submit` is given.
- Handles slow sites and pop-ups: waits, retries, re-answers a page that didn't advance, dismisses "No businesses found".
- **Retries reopen the same draft.** Each run records its draft in `scout/run_state/<recipe>/<business>.json`. The next run of that business reopens it and walks its pages again, without changing answers that are already right or unticking cards that are already selected. Only after 2 failed reopen attempts does it start a new draft. Pathpoint reopens by the draft's `/risk/<id>` address; Pie reopens from the newest "… Draft" row for the business on its dashboard. `--resume never|force` overrides.

### Keep one source of facts (fact library)
- 110 fact definitions, each with a description, type, unit, allowed values and example carrier questions.
- 5 businesses, and every value records its source: `truth.json` or `made_up`.
- Derived facts (food sales, total payroll, founding year, …) are computed in code.
- A validation command checks every business against the definitions.

### Know what's asked (question set)
- Generated report of every fact the carriers ask for, each carrier's wording, and gaps.
- **Today: 102 facts in use, 9 asked by both carriers, 0 required questions without a rule** (including questions found only on explored branches).

### Map where forms branch (branch explorer + form maps)
- Tries every alternative answer on a page, records what appears or disappears, and puts the page back.
- **Pathpoint Eligibility (restaurant version)** is mapped: 43 questions, 7 branch points, 11 follow-up questions.

### Detect and name failures
- Each page is compared with its form map. Unexpected questions and changed options are warnings.
- Each stop gets a type and a next step:
  - `no_rule`, `not_advancing`, `option_missing` → AI fallback;
  - `timeout`, `browser_error` → retry;
  - `rule_error` → fix the recipe;
  - plus a diagnosis, such as "known branch, recipe has no rule" or "not in the map: form changed?".

### Write new rules with AI (answerer)
- For a question with no rule, the AI proposes a rule over facts. Code checks that it only uses real facts, evaluates for this business, and matches an offered option. The rule is saved as unreviewed and reused with no AI afterwards.
- If no fact fits, it proposes a new fact instead of guessing.
- Two modes: **API** (Claude) or **queue** (an agent or person answers a JSON file).

---

## What we're using

### Software and services
| Item | Use |
|---|---|
| Python 3.12 (`/home/daslaptop/OCR/.venv`) on WSL2 Linux | Everything |
| Playwright + Chromium (headless shell; full Chromium via WSLg for headed/video) | Browser automation |
| Local copies of `libnss3`/`libnspr4` in `~/.cache/scout-libs` (no sudo) | Needed for Chromium to start; `scout.py` sets the library path itself |
| RapidOCR (PP-OCRv5, English) | Reading labels a page doesn't expose |
| ffmpeg | Showcase video conversion |
| `anthropic` Python SDK 1.8.0 | AI answerer (API backend). **Not used live yet: no credentials** |
| Claude (in this Claude Code session) | Scouting new carriers, answering queued questions, building the tools |

### Carrier accounts (in `scout/credentials.json`, git-ignored, never printed)
| Carrier | Environment | Line | Notes |
|---|---|---|---|
| Pathpoint | `demo.pathpoint.dev`, demo | General Liability | Unlimited test submissions allowed |
| Pie Insurance | `partner.pieinsurance.com`, **live** partner portal | Workers' Comp | Every run leaves a draft (**about 33 so far**) |

### Files
| Path | What |
|---|---|
| `scout/scout.py`, `browser_tools.py`, `probe.py`, `classify.py`, `ocr.py`, `imaging.py`, `llm_view.py`, `js/*.js` | The Scout (page reading and operation) |
| `scout/session_server.py`, `agent_cli.py` | Drive a live browser tool by tool (the agent method) |
| `scout/recipe_runner.py`, `recipes/pathpoint_gl.json`, `recipes/pie_wc.json` | Recipe method |
| `scout/facts.py`, `facts/schema.json`, `facts/businesses/*.json` | Fact library |
| `scout/question_set.py` → `question_set.json` | Question set |
| `scout/branch_explorer.py` → `form_maps/pathpoint_gl.json` | Form maps |
| `scout/form_check.py` | Page check against form maps, failure types |
| `scout/answerer.py` → `recipes/*.learned.json`, `answers/` | AI fallback |
| `scout/truth.json` | The original real applicant (The Morning Fork). Source for its facts, never changed |
| `scout/carrier_info.legacy.json` | Old profiles, superseded; kept for reference |
| `scout/sessions/` (81 runs, 1.4 GB) | Per-run logs, screenshots, results |
| `scout/showcase/` (+ `C:\Users\DASLAPTOP\Videos\Scout showcase\`) | Showcase videos |

### Docs (project root)
`OCR_SYSTEM_OVERVIEW.md`, `INTERACTION_CRAWLER_DESIGN.md`, `SCOUT_USAGE.md`, `QUOTE_AUTOMATION_EXPLAINED.md` (management), `QUOTE_AUTOMATION_TECHNICAL.md` (technical), `FACT_LIBRARY_AND_QUESTION_SET.md` (current data model), `STATUS_REPORT.md` (this file).

### Test businesses
| Business | Place | Type | Data |
|---|---|---|---|
| The Morning Fork | Sacramento, CA | Restaurant, beer/wine, table service | Real (`truth.json`) + invented WC details |
| Lantern Street Noodle House | Denver, CO | Restaurant | Fictional |
| Riverbend Coffee Roasters | Austin, TX | Coffee shop, no alcohol | Fictional |
| Harborline Electric | San Diego, CA | Electrical contractor | Fictional |
| Blue Heron Bakery | Portland, OR | Bakery-café, sole proprietor, new venture | Fictional |

---

## Results

| | Pathpoint GL | Pie WC |
|---|---|---|
| All 5 businesses | ✅ reach review page (Submit held back) | ✅ reach Eligibility (quote step held back) |
| Real quote obtained | ✅ **all 5 quoted** (27 Sep, Navigators): Morning Fork $11,333.26 · Lantern Street $14,868.55 · Riverbend $10,308.59 · Harborline $14,456.52 · Blue Heron $4,370.03 | Not submitted: "Submit to Pie" certifies the information is true, and our test data is invented. The recipe fills everything up to that button |
| Run time per business | ~6–7 min | ~3–4 min |

---

## Issues and limits

### Risks and decisions to make
1. **Pie is a live portal.** About 33 test drafts sit on the agency dashboard under your login, with fictional businesses and invented FEINs. The dashboard has no delete or archive option, so removing them needs Pie's agency support (agencyservice@pieinsurance.com / subs@pieinsurance.com). "Submit to Pie" includes a certification that the information is true, so Pie quotes need real data, a Pie sandbox, or Pie's explicit OK for test submissions. Automated exploration of a live portal may also conflict with Pie's terms of use.
2. **Most data is invented.** Everything marked `made_up` is test data: all of the four fictional businesses, and the Morning Fork's workers'-comp details. 66 of the facts in use weren't in `truth.json`. These are the fields a real data source would need to supply.
3. **House rule "No".** Required Yes/No questions with no fact get "No". That's safe for most eligibility questions but not guaranteed for every carrier.
4. **Credentials** sit in a local file. Production would need a secrets store.

### Not built or not connected yet
5. **AI API not connected** (no credentials), so AI cost per run is still an estimate, not a measurement.
6. **Form maps cover one page.** Not explored yet:
   - Pathpoint's contractor Eligibility page, General Information, Exposures, Coverage Details, and the start flow (where business type changes whole pages);
   - all of Pie.
7. **Explorer gaps:**
   - it only varies choice and checkbox answers, not numeric thresholds or text;
   - it doesn't follow how an answer changes the *next* page;
   - it doesn't retry answers that were already selected in the starting answers;
   - card groups (experience ranges) are treated as separate one-option questions;
   - it's slow: about 65 minutes for one 43-question page, mostly spent re-answering the page after each checkbox trial.
8. **Learned rules need a review step.** It's a manual move from `.learned.json` into the recipe.
9. **Quote extraction** is hard-coded to Pathpoint's results layout inside the runner. It should live in each recipe.
10. **No automated test suite or CI.** There are only a few local test pages and manual regression runs.

### Tool quirks (known, not blocking)
11. **Read-back ✗ on some dropdowns** (address, state, multi-select): the value is accepted by the site but can't be read back.
12. **Pie's class table:** once a class is picked, the empty extra rows can get poor labels. Harmless, since those rows are optional.
13. **Junk labels on icon buttons** ("Mui Svg font Size Medium"), and **full-page screenshots** that repeat sticky headers.
14. **Page reading takes a few seconds**, so long forms are slow (Pathpoint ~6–7 min).
15. **The form check** reports a missing question only as information, because earlier answers can remove questions. A question the carrier really deleted would show up only as information.

### Coverage
16. Two carriers, two lines (GL, WC), US only, English only. Business types: restaurants and one contractor. Not yet seen:
    - older server-rendered portals, required file uploads, CAPTCHAs or two-factor login, calendar date pickers;
    - multi-location applications;
    - non-US sites.

---

## Suggested next steps

1. **Connect the AI API** (`ant auth login` or an API key). Measure the real cost per question and per new carrier, and run the AI fallback live.
2. **Clean up Pie drafts**, and decide how much live exploration is acceptable there.
3. **Explore the remaining Pathpoint pages**, including the contractor variant and the start flow. It's a demo site, so this is safe. Then make the explorer faster.
4. **Add a third carrier**, ideally an older-style portal, and count how many engine changes it needs versus recipe-only work.
5. **Build a regression suite** of local test pages for every pattern fixed so far, plus a scheduled canary run per carrier.

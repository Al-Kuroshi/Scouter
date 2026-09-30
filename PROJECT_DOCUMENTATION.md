# Insurance Quote Automation: Project Documentation

*28 September 2026 · covers everything in `/home/daslaptop/OCR` up to today*

---

## Contents

1. [What the system is](#1-what-the-system-is)
2. [How it fits together](#2-how-it-fits-together)
3. [Technology stack](#3-technology-stack)
4. [AI and models: what is used where](#4-ai-and-models-what-is-used-where)
5. [Modules, one by one](#5-modules-one-by-one)
6. [Data files](#6-data-files)
7. [The two ways of running: agent and recipe](#7-the-two-ways-of-running-agent-and-recipe)
8. [How a run works, step by step](#8-how-a-run-works-step-by-step)
9. [Timings](#9-timings)
10. [Results so far](#10-results-so-far)
11. [Safety and guardrails](#11-safety-and-guardrails)
12. [Limitations, problems and probable solutions](#12-limitations-problems-and-probable-solutions)
13. [How to run things](#13-how-to-run-things)
14. [Other documents](#14-other-documents)
15. [Glossary](#15-glossary)

---

## 1. What the system is

A set of Python tools that **fill a US insurance carrier's online application by themselves**, using facts about the business being insured, and bring back a quote.

It has three layers:

| Layer | What it does | Knows about insurance? |
|---|---|---|
| **The Scout** | Reads and operates any web page like a person: finds questions and buttons, types, picks, clicks, checks its own work | No: works on any site |
| **Recipes + the fact library** | One recipe per carrier, mapping each question to facts about the business; a runner that follows it without AI | Yes, per carrier |
| **Mapping and fallback tools** | Explore where a form branches, detect when a run fails and why, and let an AI write missing rules | Partly |

It currently works on **two carriers**:
- **Pathpoint**: General Liability, on their demo site.
- **Pie Insurance**: Workers' Comp, on their live partner portal.

It has been run for **five test businesses**. All five got real quotes from Pathpoint. On Pie, all five reach the last page before submitting and are deliberately not submitted (see §11).

The project started as an OCR pipeline for screenshots, which still exists in the project root (see §5.1). The quote automation lives in `scout/`.

---

## 2. How it fits together

```
                          ┌────────────────────────────────────────────┐
                          │ FACT LIBRARY  scout/facts/                 │
                          │ schema.json: 110 fact definitions          │
                          │ businesses/*.json: values + their sources  │
                          └───────────────┬────────────────────────────┘
                                          │ facts (derived ones computed)
                                          ▼
 recipes/<carrier>.json ─────►  RECIPE RUNNER  ◄──── recipes/<carrier>.learned.json
 (flow steps + rules that         recipe_runner.py          (rules the AI wrote)
  turn facts into answers)             │   ▲                        ▲
                                       │   │ no rule for a question │
                                       │   └──── AI ANSWERER ───────┘
                                       │         answerer.py (Claude, or a queue)
                                       ▼
                          ┌────────────────────────────┐
                          │ THE SCOUT                  │   observe / fill / click / errors
                          │ browser_tools.py, scout.py │   on a real Chromium browser
                          │ probe.py, js/*.js, ocr.py  │   (Playwright)
                          └──────────────┬─────────────┘
                                         ▼
                                  carrier website
                                         │
          ┌──────────────────────────────┼─────────────────────────────┐
          ▼                              ▼                             ▼
 sessions/<run>/  (log, screenshots,   form_check.py (compares each   run_state/  (the draft this
  result.json, video)                  page with the form map, names  business's last run left,
                                       failures)                      for reopening)
          │
          ▼
 question_set.py ──► question_set.json (what carriers ask, gaps) + example_questions in the schema
 branch_explorer.py ──► form_maps/<carrier>.json (where the form branches)
```

---

## 3. Technology stack

| Item | Version | Used for |
|---|---|---|
| Machine | WSL2 Linux on Windows, 16 CPU threads, ~7 GB RAM | Everything runs locally |
| Python | 3.12, virtualenv at `/home/daslaptop/OCR/.venv` | All code |
| Playwright (Python) | 1.63.0 | Controlling the browser |
| Chromium | build 1243 (headless shell for normal runs; full Chromium through WSLg for visible/recorded runs) | The browser |
| `libnss3` / `libnspr4` | Unpacked into `~/.cache/scout-libs` (no admin rights); `scout.py` sets `LD_LIBRARY_PATH` itself | Needed for Chromium to start on this machine |
| RapidOCR | 3.9.2, with ONNX Runtime 1.30.0 | OCR fallback for labels (see §4) |
| OpenCV (`opencv-python`) | 5.0 | Image handling (and box detection in the original OCR pipeline) |
| Pillow, NumPy | 12.3, 2.5 | Screenshots, crops, pixel diffs, annotated images |
| ffmpeg | Playwright's bundled build | Converting and speeding up showcase videos |
| Anthropic Python SDK (`anthropic`) | 1.8.0 | The AI answerer's API mode (**installed, not yet used live: no credentials**) |
| Transformers + Donut model | n/a | Only in the original OCR pipeline (§5.1), not in the Scout |

Carrier sites:

| Carrier | Address | Environment | Line |
|---|---|---|---|
| Pathpoint | `demo.pathpoint.dev` | Demo; unlimited test submissions allowed | General Liability |
| Pie Insurance | `partner.pieinsurance.com` | **Live** partner portal | Workers' Comp |

Credentials are in `scout/credentials.json` (not in git, file mode 600). They're read only by `fill_secret`, and are never printed, logged or shown in videos.

---

## 4. AI and models: what is used where

| Where | Model | Status | What it does |
|---|---|---|---|
| **Building the tools, scouting new carriers, the "agent" runs, answering queued questions** | **Claude (Opus 5.5), working interactively in this Claude Code session** | Used throughout | Wrote all the code. Scouted Pathpoint and Pie page by page. Did the recorded AI-agent showcase run by calling the browser tools one at a time. Chose made-up values for missing facts. |
| **AI answerer, API mode** (`answerer.py`) | Default **`claude-opus-5`** at **low effort**; set `SCOUT_ANSWER_MODEL=claude-haiku-4-5` (or `claude-sonnet-5`) to change | Built, tested offline, **not called live**: no API key or `ant auth login` yet | Turns an unknown question into a reusable rule over the facts. Uses JSON-schema structured output, the instructions and fact definitions as a cached prompt prefix, and server-side refusal fallback. |
| **OCR in the Scout** (`ocr.py`) | **RapidOCR, PP-OCRv5 English, "mobile" models**, on ONNX Runtime, CPU only | In use, only as a fallback | Reads a label off a screenshot when the page gives none (icon buttons, unlabeled fields). Loads in ~4 s on first use; each small crop takes under a second. |
| **Original OCR pipeline** (`ocr_processor.py`) | **Donut**: `naver-clova-ix/donut-base-finetuned-cord-v2` (Hugging Face Transformers) | Pre-existing, not used by the Scout | Reads text from content blocks cropped out of page screenshots, into `output.csv` |

**Nothing in the recipe method uses AI.** Recipes are plain rules run by code, so a recipe run costs nothing beyond the machine.

**AI cost** (estimates, not measured, since no API calls have been made):

| Approach | Rough cost per quote |
|---|---|
| Recipe | $0 |
| Recipe + AI answerer only for unknown questions | Cents, and only the first time a question is seen |
| A fully AI-driven run, model deciding every step | about $0.20–$1 with a code-driven loop; about $0.60–$5 if the model drives everything (Haiku at the low end, Opus at the high end) |

List prices (per million tokens, input/output): Opus 5 $5/$25, Sonnet 5 $2/$10, Haiku 4.5 $1/$5.

---

## 5. Modules, one by one

Line counts are current. All paths are relative to `/home/daslaptop/OCR`.

### 5.1 The original OCR pipeline (project root)

| File | What it does | Tech |
|---|---|---|
| `pipeline.py` | Runs the three stages for one hard-coded URL and writes `output.csv` | Python |
| `screenshotter.py` | Takes full-page screenshots in viewport slices | Playwright |
| `box_detector.py` | Finds rectangular content blocks using edge detection at several thresholds | OpenCV (Canny, contours) |
| `ocr_processor.py` | Reads each block's text | Donut model (see §4) |

It's documented in `OCR_SYSTEM_OVERVIEW.md`. The Scout was designed to work alongside it but doesn't depend on it.

### 5.2 The Scout: reading and operating any page

#### `scout/scout.py` (1,145 lines): page discovery and the stand-alone crawler
- **Loading:** opens the page, waits for it to settle, and closes cookie banners and overlays (`js/dismiss.js`).
- **Scrolling:** scrolls through lazy-loaded pages. It also detects pages that scroll inside an inner panel instead of the window (`js/scroller.js`); Pathpoint does this. It then discovers each part of the panel in turn and stitches one full-page screenshot.
- **Discovery:** runs `js/discover.js` inside the page (see below) and turns the result into element records: type, label, state, position, form, field question, skip reason.
- **Stand-alone modes:** `--scout-only` (list and screenshot every interactive element), probe mode (interact with each one, see `probe.py`), and OCR label fixing. Output goes to `runs/<time>_<site>/page.json`, a readable `page.md`, annotated screenshots and a report.
- **Safety flags:** `--deny`, `--allow-submit`, `--allow-destructive`, `--allow-unrestorable`, `--max-elements`, `--max-minutes`.
- **Browser setup:** creates the run folder, retrying if two runs start in the same second. It sets `LD_LIBRARY_PATH` for the local Chromium libraries.

#### `scout/js/discover.js` (484 lines): what counts as interactive, and what each field is asking
- **Where it looks:** walks the whole page, including shadow DOM and same-origin frames.
- **What it flags as interactive:**
  - native controls and ARIA roles;
  - click listeners registered through `addEventListener` (caught by `js/listeners.js` at page start) or by React (`__reactProps$`) and Vue (`_vei`);
  - pointer cursor, tabindex, contenteditable, and labels for hidden controls.
- **Merging duplicates:** nested matches are merged, e.g. a wrapper around a single text field counts as that field.
- **Labels:** from aria-label, aria-labelledby, `<label>`, the value on buttons, alt text, SVG titles, icon names, placeholder, title, name or id.
- **Field questions** (`fieldContext`): the text just before a control, found by walking up the page structure. It also records help text, error messages and whether the field is required.
- **Own label:** the field's own `<label>`, found even when the field is discovered as its wrapper element.
- **Table grids:** the column header above a control, when it sits in a row of headers. This produces "Payroll (row 1)".
- **Skipped:** anything marked `data-scout-ignore`, such as the showcase overlay.

#### `scout/js/*` (the other page scripts)
| File | Lines | Purpose |
|---|---|---|
| `listeners.js` | 23 | Installed before page code runs; records which elements get click, mouse or keyboard listeners |
| `scroller.js` | 28 | Finds the element that actually scrolls |
| `dismiss.js` | 33 | Closes cookie and consent banners |
| `state.js` | 47 | A fingerprint of the page (structure, text, values, open dialogs), to tell whether an action changed anything |
| `showcase.js` | 42 | Visible cursor and caption bar for recordings (videos otherwise have no cursor) |

#### `scout/probe.py` (796 lines): interacting like a person to learn how things behave
- **Trying each element:** hover, click, type, Escape, choose, leave. It records what appeared, including new content revealed from clipped areas and hover menus. It reaches into zero-size wrapper elements and groups option lists (menus, listboxes).
- **Summarising behaviour:** e.g. "opens a list of 12 options", "reveals 3 fields", "navigates".
- **Undoing:** puts things back and checks them, including server-side values detected through the site's own requests (GraphQL mutations).
- **Guardrails:** skips Delete, Pay, Logout, clear-field buttons and file uploads, and won't make changes it can't undo.

#### `scout/classify.py` (237 lines)
- Decides each element's type: button, link, text input, combobox, checkbox, radio, toggle button, tab, menu item, …
- Decides whether to skip it: disabled, file input, non-web link (mailto, tel, …), download, destructive or denied words, clears a field, part of another field, form submit.

#### `scout/ocr.py` (78 lines)
RapidOCR wrapper (§4). It gives two things:
- a label for an element with no usable name;
- the question text above an unlabeled field.

#### `scout/imaging.py` (168 lines)
Pixel and region diffs, crops, and screenshots annotated with boxes and ids. It also writes the probe report.

#### `scout/llm_view.py` (139 lines)
Writes `page.md`, a compact text view of a page meant for an AI to read.

#### `scout/browser_tools.py` (660 lines): the tool set an agent or recipe calls
`BrowserSession` keeps one browser open and offers:

| Tool | What it does |
|---|---|
| `goto(url)` | Opens a page |
| `observe()` | Reads the page and returns **questions**, each with a stable id (`q:legal-entity-type`), question text, kind (text / date / choice / dropdown / checkbox / long text), required flag, current value, options, help and message. Also returns **actions** (`a:next`), headings, messages and an annotated screenshot. If the page navigates mid-read, it reads the new page. |
| `fill(qid, value, context, search)` | Answers one question like a person. Details below. |
| `fill_secret(qid, file, key)` | Types a password or username from `credentials.json` without logging it |
| `click(target)` | Clicks by id or label. Handles overlays (hit-test, then force-click), and reports navigation, dialogs, new tabs and downloads. |
| `errors()` | Validation messages on the page and under questions |
| `text()` | The page's visible text |
| `set_timezone(tz)` | Browser time zone. Pathpoint rejected a 12-month policy period when the browser clock was in Pakistan time. |
| `is_selected(target)` | Whether a card or option is already chosen, found via a hidden checkbox or aria-checked/pressed/selected |
| `screenshot`, `narrate`, `click_field`, `close()` | Screenshot; caption for videos; open a field; close the browser and finish the video |

How `fill` works:
- **Choices** are clicked. Selects are picked.
- **Checkboxes** are ticked or unticked.
- **Dates** are typed in the field's own format.
- **Search-as-you-type dropdowns:**
  1. type (a short `search` term if given);
  2. wait for suggestions, and look again if they're slow;
  3. rank the suggestions against the wanted value and nearby context. A number can match a range option: 70 matches "51–75%", and 7 matches "6 years or more".
  4. click the best one, or use the keyboard (↓ … Enter) if the click doesn't register;
  5. if typing shows nothing or "No options", clear the field, open the list and pick from it.
- **Read-back:** it then reads the value back and reports `ok`, `now`, the suggestions it saw, and any new questions that appeared.

Every call is logged to `sessions/<run>/actions.jsonl`.

#### `scout/session_server.py` (69 lines) and `scout/agent_cli.py` (75 lines)
- **Server:** keeps one `BrowserSession` alive on port 8765 and runs whatever tool is sent to it (`--headed`, `--video`, `--narrator`).
- **CLI:** calls one tool per command: `goto`, `observe`, `fill`, `click`, `errors`, … This is how the interactive AI-agent runs were driven.

#### `scout/pathpoint_scout.py`, `pathpoint_full_run.py`, `pathpoint_probe.py` (185 / 34 / 72 lines)
The first Pathpoint-specific scripts: log in, open a named submission, then scout or probe one page. They're kept for reference; recipes replaced them.

### 5.3 Filling applications: recipes and the runner

#### `scout/recipe_runner.py` (616 lines)
Runs a recipe for one business, with no AI unless `--ai-fallback` is given.

**Steps:**

| Step | What it does |
|---|---|
| `goto`, `fill_secret`, `click`, `wait` | Basic actions. `wait` waits for a URL, heading or button, and can reload while waiting. `click` and `wait` accept `action_expr`: a button label built from facts. |
| `flow_loop` | Screens that come in a variable order (Pathpoint's start pages): answer what's there, press whatever advance button exists, wait while the site is processing |
| `form_loop` | Page by page: close pop-ups, answer the page, press Next, and wait for the page to change (up to 20 s). If Next doesn't advance and no errors are shown, answer the page again (twice) before failing. |
| `answer_page` | Answers every question the recipe covers; repeats while answers reveal new questions. Also handles cards. |
| `check_no_warnings`, `extract_quote` | Check the review page; read the quote (Pathpoint pattern built in; per-recipe patterns supported) |
| any step marked `"final": true` | **Not run unless `--allow-submit` is given.** The run stops before it with status `ready_to_submit`, or `incomplete` if a question is still blank. |

**Answering each question:**
- **Rules:** the first rule whose `match` pattern fits the question text wins. Its `value` is a Python expression over the facts, e.g. `yesno(operations_after_2am)`.
- **Helpers available to rules:** `yesno`, `mdy`, `nth`, `short_money`, `re_escape`, `sum`, `len`, `min`, `max`, …, the question text itself, and the recipe's constant tables.
- **House rule:** a required Yes/No question with no rule gets "No", which is logged. Anything else required with no rule stops the run, or goes to the AI answerer.
- **Dropdown retry:** a dropdown that didn't take is tried once more, because a site's first search can come back empty.

**Cards** (choices drawn as clickable tiles, like Pathpoint's class list): the recipe names the card, and the runner clicks it only if it isn't already selected.

**Reopening drafts:**
- Each run records the draft it created in `run_state/<recipe>/<business>.json`.
- If the last run failed, the next run reopens that draft instead of starting a new one. It uses the recipe's `resume` steps: Pathpoint by its `/risk/<id>` address, Pie by its dashboard row.
- After two failed reopen attempts it starts a new draft. `--resume never|force` overrides.

**Also:** it sets the browser time zone from the business's state, compares each page with the form map (`form_check.py`), and writes `result.json`. That file holds status, quote, every answer with its source, defaults, skips, problems, the failure type and next step, page checks, AI answers and draft info.

#### `scout/recipes/pathpoint_gl.json`: Pathpoint General Liability
- **17 steps:** log in → start submission → start screens (flow loop) → form pages → review → **Submit (final)** → wait for quote → read quote.
- **86 rules**, including 21 activity checkboxes covered by one rule, and the 11 follow-up questions found by the explorer.
- **Constant tables:** entity types, lines of business ("verticals"), 165 ISO class codes → Pathpoint card labels, activity checkbox → activity, state names.
- **Resume config:** reopen by `/risk/<id>`.

#### `scout/recipes/pie_wc.json`: Pie Workers' Comp
- **15 steps:** log in → Get a Quote → Business Info → Workforce Details → Insurance History → Eligibility → Customize Policy → Review Submission.
- **52 rules**, with `all_questions_required`, because Pie doesn't mark required fields.
- **Constant tables:** entity types, coverage statuses, employee-history ranges, class code → search word.
- **Resume config:** reopen from the newest "… Draft" row on the dashboard.
- **The final "Submit to Pie" step is not in the recipe**, deliberately (§11).

### 5.4 The fact library

#### `scout/facts.py` (136 lines), `scout/facts/schema.json`, `scout/facts/businesses/*.json`
- **Schema:** 110 facts, each with a category, type, description, and where relevant a unit, allowed values, range, whether it can be null, and a derivation. Each also lists the carrier questions it has answered (`example_questions`).
- **Businesses:** one file each, `{"value", "source", "note"}` per fact. Source is `truth.json`, `made_up` or `research`.
- **Neutral values:** facts hold no carrier wording. That means ISO class code "16910" not Pathpoint's card text, workers'-comp class "9080" not Pie's option text, limits as numbers, activities as a list.
- **Derived facts:** computed on load, e.g. alcohol and food sales, total payroll, full-time and part-time totals, founding year, claim counts.
- **Commands:** `python scout/facts.py check` validates types, allowed values, ranges, missing facts and sources for every business. `show <business>` lists one business's facts.

### 5.5 Knowing what's asked

#### `scout/question_set.py` (151 lines) → `scout/question_set.json`
Rebuilt from the recipes (and learned rules), the latest recipe-run logs, and the form maps. Per fact, it records:
- which carrier questions read it, in each carrier's exact wording;
- whether they were required;
- whether it came from `truth.json`;
- for which businesses it is made up.

It also lists unmapped questions per carrier (the gaps) and facts no recipe uses yet, and writes carrier wordings back into the schema as `example_questions`. **Today:** 102 facts in use, 9 shared by both carriers, and no required question without a rule.

### 5.6 Mapping branches and detecting failures

#### `scout/branch_explorer.py` (237 lines) → `scout/form_maps/<carrier>.json`
1. Uses the recipe to reach a target page with a working business's answers.
2. For every choice or checkbox on the page, tries each other answer one at a time. It records questions that appear or disappear, options that change, messages and navigation.
3. Explores revealed questions while holding the answer that revealed them.
4. Puts the page back after each trial. It undoes the one answer, or re-answers the page (and re-applies the held answer during nested trials). Ticking a locked checkbox first unticks an exclusive "None of the above".

It saves after every question, stops cleanly at its time limit, never presses Next on the page it's exploring, and never runs a final step. `--only` limits it to some questions.

**Mapped so far:** Pathpoint Eligibility, restaurant version: 43 questions, 7 branch points, 11 follow-up questions.

#### `scout/form_check.py` (123 lines)
- **Page check:** compares each answered page with the map. Unexpected questions and changed options are warnings. Missing questions are only information, because earlier answers can remove them. It also reports unmapped variant and unmapped page.
- **Failure types:** names each stop and gives the next step:

| Failure type | Next step |
|---|---|
| `no_rule`, `not_advancing`, `option_missing`, `review_warnings` | AI fallback |
| `action_missing` | Retry, then AI |
| `timeout`, `time_budget`, `browser_error` | Retry |
| `rule_error` | Fix the recipe |

- **Diagnosis:** e.g. "known branch, recipe has no rule" or "not in the map: form changed or unexplored branch".

### 5.7 The AI fallback

#### `scout/answerer.py` (255 lines)
Called when a required question has no rule and the run has `--ai-fallback api` or `queue`.
1. **Request:** it sends the question, field type, options, the page's other questions, the fact definitions and this business's facts.
2. **Reply:** a **rule**, not an answer (e.g. `yesno('live_entertainment' in premises_activities)`), plus the facts used, reasoning and confidence. Or `missing_fact`, with a proposed fact definition, or `skip`.
3. **Check:** code confirms the rule only uses known facts and helpers, lists every fact it reads, evaluates for this business, and gives one of the options or fits a range.
4. **Save:** rules that pass go to `recipes/<carrier>.learned.json`, marked unreviewed, and are used by every later run, for every business, with no AI.

**Modes:** `api` (Claude, §4) or `queue`. In queue mode, `answers/pending.json` gets an entry, the run stops, and a reply in `answers/replies.json` is picked up on the next run. `python scout/answerer.py pending` lists what's waiting; `prompt <key>` shows exactly what the model would receive.

---

## 6. Data files

| Path | What | Written by |
|---|---|---|
| `scout/truth.json` | The original real applicant, The Morning Fork: canonical answers plus the request format | Given; never changed |
| `scout/facts/schema.json` | Fact definitions (+ example questions) | Us / `question_set.py` |
| `scout/facts/businesses/*.json` | Five businesses' facts with sources | Us |
| `scout/carrier_info.legacy.json` | The old profiles, superseded by the fact library | Kept for reference only |
| `scout/recipes/*.json` | Carrier recipes | Us |
| `scout/recipes/*.learned.json` | AI-written rules awaiting review (none yet) | `answerer.py` |
| `scout/question_set.json` | What carriers ask; gaps | `question_set.py` |
| `scout/form_maps/pathpoint_gl.json` | Branch map, Pathpoint Eligibility | `branch_explorer.py` |
| `scout/run_state/<recipe>/<business>.json` | The draft the last run left, and whether it failed | `recipe_runner.py` |
| `scout/answers/pending.json`, `replies.json` | Queued AI questions and replies | `answerer.py` / an agent |
| `scout/sessions/<run>/` | Per run: `actions.jsonl` (every tool call), `interactions/*.png` (annotated screenshots), `result.json`, video if recorded. About 80 runs, 1.4 GB. | Runner / tools |
| `scout/runs/<run>/` | Stand-alone Scout output (page.json, page.md, report) | `scout.py` |
| `scout/showcase/` (+ `C:\Users\DASLAPTOP\Videos\Scout showcase\`) | Showcase videos: AI agent run, recipe run, side by side, Pie agent run | Recorded runs + ffmpeg |
| `scout/fixtures/*.html` | Small local test pages: generic controls, a grid, labels | Us |
| `scout/credentials.json` | Carrier logins (git-ignored, mode 600) | You |

The five test businesses:

| Key | Business | Place | Type | Data |
|---|---|---|---|---|
| `morning_fork` | The Morning Fork | Sacramento, CA | Restaurant, beer/wine under 30%, table service | Real (`truth.json`); workers'-comp details invented |
| `lantern_street` | Lantern Street Noodle House LLC | Denver, CO | Restaurant, beer/wine, table service | Fictional |
| `riverbend_coffee` | Riverbend Coffee Roasters LLC | Austin, TX | Coffee shop, no alcohol, counter service | Fictional |
| `harborline_electric` | Harborline Electric Inc | San Diego, CA | Electrical contractor | Fictional |
| `blue_heron` | Blue Heron Bakery | Portland, OR | Bakery-café, sole proprietor, new venture | Fictional |

Fictional businesses use real street addresses (so address lookups work), invented FEINs, 555-01xx phone numbers and made-up web domains.

---

## 7. The two ways of running: agent and recipe

| | Agent method | Recipe method |
|---|---|---|
| Who decides each answer | An AI reading each page (so far: Claude in this session, calling `agent_cli.py`) | Rules in the recipe, run by code |
| Needs a recipe first | No: works on a site it's never seen | Yes |
| Cost per run | AI time (estimates in §4) | $0 |
| Speed | 8–9 min for Pathpoint (showcase run) | 6.5–7 min for Pathpoint |
| Repeatable | Can take slightly different paths | Same input gives the same answers |
| Handles surprises | Yes: it spotted the time-zone problem and the wrong-city address | Stops with a named failure, or asks the AI answerer |

**Combined, as it's built now:**
1. For a new carrier, an agent scouts it and a recipe is written from that run.
2. The branch explorer maps its branches.
3. Every run uses the recipe.
4. Unknown questions go to the AI answerer, and its rule is saved so the next run doesn't need it.

---

## 8. How a run works, step by step

An example: `recipe_runner.py recipes/pie_wc.json facts --business lantern_street`.

1. **Load:** the recipe, any learned rules, the form map, and the business's facts (derived ones computed). It checks `run_state` for a failed draft to reopen.
2. **Browser:** starts Chromium and sets the browser time zone from the business's state (CO → America/Denver).
3. **Log in:** types the username and password from `credentials.json` and waits for the dashboard.
4. **Start or reopen:** clicks "Get a Quote", or reopens the "Lantern Street … Draft" row if the last run failed.
5. **Each page** (form loop):
   1. close pop-ups;
   2. `observe`: questions and actions;
   3. match each question to a rule and evaluate it over the facts, e.g. `ENTITY_TYPES['llc']` → "Limited Liability Company";
   4. `fill` it and read it back;
   5. re-observe if new questions appeared;
   6. compare the page with the form map;
   7. press Next and wait for the page to change.
6. **Stop:** at the step marked final (Pathpoint Submit), or at the recipe's end (Pie Review Submission). It records status and screenshots and saves the draft state.
7. **With `--allow-submit` on Pathpoint:** submits, waits for the quote (reloading every 30 s), and reads carrier, rating, limits and premium.

---

## 9. Timings

Measured from `result.json` start and finish times across all runs.

| What | Typical time | Range |
|---|---|---|
| **Pathpoint, full run to quote** (fill + submit + wait for quote) | **6.9 min** (median of 7) | 6.5–9.6 min |
| Pathpoint, fill to review page (stop before Submit) | 6.4 min (median of 15) | 1.8–9.1 min |
| Pathpoint, reopened draft to review page | about 5 min | n/a |
| **Pie, fill to Review Submission** (all six pages) | **3.4 min** (median of 11) | 2.8–4.8 min |
| Pie, fill to Eligibility | 2.9 min (median of 13) | 2.1–3.6 min |
| Pathpoint, AI agent run to quote (showcase) | 8–9 min | n/a |
| One `observe` (read a page) | a few seconds; up to ~20 s on a long, scrolling page | n/a |
| One `fill` (answer + read back + re-observe) | ~3–20 s | n/a |
| OCR model load / per crop | ~4 s once / under 1 s | n/a |
| **Branch explorer, one page** (Pathpoint Eligibility, 43 questions, 64 trials) | **about 65 min** (~1 min per trial; checkbox trials cost most, because "None of the above" has to be re-answered after each one) | n/a |
| Branch explorer, targeted rerun (7 branching questions, 29 trials) | 24 min | n/a |
| Stand-alone scout-only run of one page | under a minute to a few minutes | n/a |

---

## 10. Results so far

**Pathpoint General Liability: all five businesses quoted** (27 Sep 2026, all Navigators, A+, $1M/$2M):

| Business | Annual premium |
|---|---|
| The Morning Fork | $11,333.26 (same as the first quote on 24 Sep, by both the agent and the recipe method) |
| Lantern Street Noodle House | $14,868.55 |
| Riverbend Coffee Roasters | $10,308.59 |
| Harborline Electric | $14,456.52 |
| Blue Heron Bakery | $4,370.03 |

**Pie Workers' Comp: all five businesses reach Review Submission**, the last page before "Submit to Pie". None was submitted (§11).

**Knowledge built:**
- 110 facts defined, 102 used by recipes, 9 asked by both carriers.
- 66 of the facts in use weren't in `truth.json`.
- Pathpoint's restaurant Eligibility page is mapped: 7 branch points, 11 follow-up questions.
- Three quoted Pie submissions were read: Pacific 3 Electric, Queen Sheba and Jalisco Jewelers. That showed what Customize Policy and the contractor and retail eligibility pages ask.

---

## 11. Safety and guardrails

- **Nothing irreversible by default.** Steps marked final (submit, get quote) run only with `--allow-submit`. The stand-alone Scout won't click submit or destructive buttons unless allowed.
- **Pie is live, so we don't submit there.** "Submit to Pie" certifies that "the information provided … is true, correct and complete". Our test data is invented, so the recipe stops before that button. Claude Code's safety check also blocked adding that step.
- **No extra Pie runs.** Each Pie run leaves a draft that can't be deleted from our side (the dashboard has no delete or archive option). Rule: only the runs you ask for; after a failure, stop and ask before any rerun. Retries reopen the existing draft.
- **Never clicked:** delete, pay, logout, "Request to Bind", clear-field buttons, file uploads.
- **Credentials:** read only by `fill_secret`, never printed or logged.
- **House rule:** unknown required Yes/No questions are answered "No", and every such default is listed in `result.json`.

---

## 12. Limitations, problems and probable solutions

### 12.1 Risks and decisions

| # | Problem | Impact | Probable solution |
|---|---|---|---|
| 1 | **Pie is a live portal**; ~40 test drafts under your login | Clutter on a real agency dashboard; possible terms-of-use concern | Ask Pie agency support to remove them (agencyservice@ / subs@pieinsurance.com). Ask Pie for a sandbox. The draft-reopen feature now prevents new clutter. |
| 2 | **Pie quotes need a true certification** | Can't get Pie quotes with invented data | Use real businesses with accurate details, get a Pie sandbox, or get Pie's written OK for test submissions |
| 3 | **Most data is invented** (66 facts not in `truth.json`; 4 businesses fictional) | Results show the mechanics, not real pricing | Connect a real data source; `question_set.json` lists exactly which facts it must supply |
| 4 | **House rule "No"** | Could be wrong for an applicant who would actually answer Yes | Give each such question a named fact (done for most); review the `defaulted_no` list per carrier |
| 5 | **Credentials in a local file** | Not production-grade | Move to a secrets store or vault |

### 12.2 Not built or not connected yet

| # | Problem | Probable solution |
|---|---|---|
| 6 | **AI API not connected**, so AI costs aren't measured and the answerer hasn't run live | Run `ant auth login` or set `ANTHROPIC_API_KEY`, then run the answerer on a batch of known questions and compare with existing rules. Measure cost per question. |
| 7 | **Form maps cover one page** (Pathpoint restaurant Eligibility) | Explore Pathpoint's other pages and variants (contractor Eligibility, General Information, Exposures, Coverage Details, start flow). It's a demo site, so this is safe. For Pie, explore only with permission, reusing one draft. |
| 8 | **Explorer is slow** (~65 min per page) | Skip re-answering the page when the trial answer can be undone on its own. Batch independent checkboxes. Explore only questions the question set flags as possible branch points. Run pages in parallel sessions. |
| 9 | **Explorer gaps:** no numeric or text thresholds, no next-page effects, starting answers not re-tried, card groups not grouped | Add boundary values from the fact schema's ranges. After each trial, press Next and record the next page, then go back. Group single-option cards into one question. |
| 10 | **Form maps are single-variant** (explored with one business) | Store one map variant per business type (keyed by `business_category`); pick the variant during the page check |
| 11 | **Learned rules need a manual review step** | A small review command that lists unreviewed rules with example answers per business and moves approved ones into the recipe |
| 12 | **Quote reading:** Pathpoint pattern built into the runner | Move it into the Pathpoint recipe's `extract_quote.patterns` (the mechanism exists) |
| 13 | **No automated test suite or CI** | Grow `fixtures/` into a page per fixed pattern (grids, pick-only dropdowns, ranges, pop-ups, labels, selected cards); add a script that runs them all; schedule one canary run per carrier |
| 14 | **Pie draft reopening untested live** | One reopen run on an existing Pie draft, when you approve it |

### 12.3 Tool quirks (known, not blocking)

| # | Problem | Probable solution |
|---|---|---|
| 15 | Some dropdowns show ✗ in logs (address, state, multi-select) although the site accepted the value | Read the chosen value from the dropdown's chip or hidden input instead of the text box |
| 16 | Pie's class table: empty extra rows can get poor labels once a class is picked | Fix the column-header search for fields whose nearest text above changes after a pick |
| 17 | Junk labels on icon buttons ("Mui Svg font Size Medium") | Treat framework class names as weak labels and fall back to OCR or a nearby text |
| 18 | Full-page screenshots repeat sticky headers | Hide fixed and sticky elements after the first slice when stitching |
| 19 | Page reading is slow on long pages (~20 s) | Re-read only the changed part of the page after a fill; cache unchanged elements |
| 20 | "Missing question" findings are informational only, so a question the carrier deletes would be missed | Per-variant maps (#10) let a missing question become a warning when the variant matches |
| 21 | Some field labels needed several fixes (page header picked up as a question, label equal to a column header) | Keep adding each case to the fixtures (#13) so it stays fixed |

### 12.4 Coverage

| # | Not yet covered | Probable solution |
|---|---|---|
| 22 | Only two carriers, two lines (GL, WC), US, English; restaurants plus one contractor | Add a third carrier, ideally an older server-rendered portal. Count engine changes versus recipe-only work to measure how generic it is. |
| 23 | Not seen yet: required file uploads, CAPTCHAs or two-factor login, calendar date pickers, multi-location applications, non-US sites | Handle each when first met; CAPTCHA and two-factor need a human step |

---

## 13. How to run things

```bash
cd /home/daslaptop/OCR/scout
source ../.venv/bin/activate

# Fill an application for one business (stops before submit / get-quote)
python recipe_runner.py recipes/pathpoint_gl.json facts --business harborline_electric
python recipe_runner.py recipes/pie_wc.json       facts --business harborline_electric
#   --allow-submit       also run the final step (Pathpoint: submit and read the quote)
#   --headed             visible browser     --video DIR   record    --narrator NAME   captions
#   --ai-fallback queue|api   ask the AI answerer for questions with no rule
#   --resume auto|never|force   reopen the last failed draft (default auto)

# Facts
python facts.py check                      # validate all businesses
python facts.py show morning_fork          # list one business's facts

# Question set (after changing recipes or running new businesses)
python question_set.py

# Explore where a page branches
python branch_explorer.py recipes/pathpoint_gl.json facts --business morning_fork --pages eligibility

# AI answerer queue
python answerer.py pending

# Drive the browser tool by tool (agent method)
python session_server.py --port 8765 [--headed] [--video DIR]
python agent_cli.py observe | fill q:… value | click a:… | errors | shutdown

# Stand-alone scout of any page
python scout.py https://example.com --scout-only
```

---

## 14. Other documents

| File | Contents |
|---|---|
| `OCR_SYSTEM_OVERVIEW.md` | The original OCR pipeline |
| `INTERACTION_CRAWLER_DESIGN.md` | The Scout's original design (proof of concept, generalised scout) |
| `SCOUT_USAGE.md` | Scout command-line modes |
| `QUOTE_AUTOMATION_EXPLAINED.md` | Plain-English explanation for management (recipe vs agent) |
| `QUOTE_AUTOMATION_TECHNICAL.md` | Intermediate technical explanation |
| `FACT_LIBRARY_AND_QUESTION_SET.md` | The fact library, question set, form maps and AI fallback in detail |
| `STATUS_REPORT.md` | Short status report |
| `CARRIER_INFO_AND_QUESTION_SET.md` | Superseded; points to the fact-library document |
| `PROJECT_DOCUMENTATION.md` | This document |

---

## 15. Glossary

| Term | Meaning |
|---|---|
| **Scout** | The page reader and operator: finds questions and buttons, fills and clicks like a person |
| **Question / action ids** | Stable names like `q:legal-entity-type` and `a:next` that `observe` gives each field and button |
| **Recipe** | A carrier's flow steps plus rules mapping its questions to facts; runs without AI |
| **Rule** | `match` (question pattern) + `value` (expression over facts), e.g. `yesno(operations_after_2am)` |
| **Fact library** | Neutral facts about each business, with definitions and sources |
| **Derived fact** | Computed from other facts (food sales, total payroll, …) |
| **Question set** | Report of every fact carriers ask for, their wordings, and the gaps |
| **Form map** | Where a carrier's form branches: which answers reveal which questions |
| **Branch explorer** | The tool that builds form maps by trying answers and undoing them |
| **Failure type** | The named reason a run stopped, with the next step (retry, AI, fix recipe) |
| **AI answerer** | Writes a rule for a question no rule covers; code checks it; it's saved for reuse |
| **Learned rule** | A rule written by the AI answerer, saved in `*.learned.json`, pending review |
| **Final step** | The submit or get-quote click; held back unless `--allow-submit` |
| **Draft reopening** | A retry reopens the draft a failed run left instead of creating a new one |
| **House rule ("default No")** | Unknown required Yes/No questions are answered "No" and logged |
| **ISO class code** | Standard general-liability classification (e.g. 16910 restaurant with alcohol under 30%, table service) |
| **WC class code** | Workers'-comp rating class from the state's rating bureau (e.g. 9080 in California, 9082 in Colorado) |

# Automated Insurance Quoting: Technical Overview

*24 September 2026 · Proof of concept on the Pathpoint demo · companion to `QUOTE_AUTOMATION_EXPLAINED.md`*

This document explains how the system is built: the components, how they talk to each other, the two execution modes (**recipe** and **agent**) and how they combine. It assumes familiarity with Python, web pages and JSON, but not with the code itself.

---

## 1. Architecture at a glance

```
                         truth.json  (applicant data)
                              │
          ┌───────────────────┴────────────────────┐
          ▼                                        ▼
  ┌───────────────┐                        ┌───────────────┐
  │ recipe_runner │  (deterministic)       │   AI agent    │  (LLM decides)
  │  + recipe.json│                        │  tool calls   │
  └───────┬───────┘                        └───────┬───────┘
          │  observe / fill / click / errors / text│
          └───────────────────┬────────────────────┘
                              ▼
                  ┌───────────────────────┐
                  │  browser_tools.py     │  BrowserSession: agent-facing tools
                  │  (question model,     │
                  │   widget handling)    │
                  └───────────┬───────────┘
                              ▼
                  ┌───────────────────────┐
                  │  scout.py + probe.py  │  discovery, scroll panels, OCR,
                  │  js/*.js (in-page)    │  change detection, restore
                  └───────────┬───────────┘
                              ▼
                     Playwright + Chromium
```

Both modes use **the same tool layer**. The only difference is who decides each answer: a rule file (recipe) or a language model (agent).

---

## 2. Components and files (`~/OCR/scout/`)

| File | Role |
| --- | --- |
| `scout.py` | Core scout: page loading, lazy-content scrolling, **scroll-panel detection**, element discovery across frames and shadow DOM, stitched full-page screenshots, state fingerprints, resets |
| `js/discover.js` | Runs inside the page: finds interactable elements and extracts label, **question text**, state, selectors and position |
| `js/listeners.js` | Injected before page scripts; records `addEventListener` calls so plain `<div onClick>` elements are detectable |
| `js/scroller.js`, `js/state.js`, `js/dismiss.js` | Inner scroll-panel finder · page fingerprint (hash + open modals) · generic cookie/consent dismissal |
| `probe.py` | Human-style **behaviour probes** (hover → click → type → Escape → choose → leave) and field **restore** logic |
| `ocr.py` | RapidOCR (PP-OCRv5 English, ONNX, CPU) for labels the page doesn't expose |
| `classify.py` | Object types (link, button, combobox, toggle…) and **guardrails** (skip delete/pay/logout, POST submits, clear buttons…) |
| `browser_tools.py` | **`BrowserSession`**: the tool API used by both modes |
| `session_server.py` / `agent_cli.py` | Keeps one browser alive and exposes the tools over a local socket (used for interactive or agent control) |
| `recipe_runner.py` | Deterministic engine that executes a recipe |
| `recipes/pathpoint_gl.json` | The Pathpoint General Liability recipe |
| `truth.json` | Applicant data (`canonical_answers` plus a carrier-shaped `tarzan_request`) |
| `credentials.json` | Carrier login (git-ignored; filled via `fill_secret`, never logged) |

Other scout entry points from earlier phases are still available: `scout.py <url> [--scout-only | --probe]` for general page mapping, and the Pathpoint helper scripts `pathpoint_scout.py`, `pathpoint_full_run.py` and `pathpoint_probe.py`.

---

## 3. The Scout layer: turning a page into structured data

### 3.1 Finding interactable elements (`discover.js`)
Discovery walks the whole DOM, including open shadow roots and same-origin iframes, and keeps any visible element that shows one of these signals:

| Signal | Example |
| --- | --- |
| Native control | `a[href]`, `button`, `input`, `select`, `textarea`, `summary` |
| ARIA role | `role=combobox`, `role=tab`, … |
| JS listener | recorded by `listeners.js`, or React/Vue handler props (`__reactProps$…onClick`) |
| Own `cursor:pointer`, `tabindex≥0`, `contenteditable` | styled clickable divs |
| Label for a visually hidden control | custom checkboxes |

Nested duplicates are merged with generic geometry rules. A wrapper around a single text field counts as that field; a pointer `<span>` inside a button is dropped; a container holding many controls is treated as event delegation, not a control.

### 3.2 Question context
For form controls, discovery walks up the DOM to find the **question text** above the field: text-only siblings, skipping levels that hold other controls. It also extracts required markers (`*`), help text and validation messages. When several inputs share one question (street / city / ZIP), each gets a sub-label from its own placeholder or label.

### 3.3 Scroll panels
Many single-page apps (Pathpoint included) keep the window fixed and scroll an inner `<main>`. `scroller.js` finds the largest scrollable panel. Discovery then runs **one pass per scroll position** and merges the results, and positions are reported in "unrolled" page coordinates. The full-page screenshot is **stitched** from the scrolled panel.

### 3.4 OCR fallback (`ocr.py`)
Used only when the DOM label is empty or junk (`:r6:`, `radio-input-5433`): it reads the element's crop, or the strip above a field for the question text. It's skipped for text inputs, where the pixels show the value rather than the name.

### 3.5 Behaviour probing (`probe.py`), used when mapping an unknown site
This step is generic and uses only the mouse and keyboard. "What appeared" is detected by marking every visible element before an action and listing the unmarked visible elements after it. From that the probe classifies behaviour: *searchable dropdown, autocomplete, date picker, opens list, opens panel, toggle, changes content, navigates, downloads…*

Safety rules:
- Never commit a change that can't be undone (answering an empty Yes/No, filling an empty list-only field).
- Restore every field afterwards.
- Detect autosave (GraphQL `mutation` requests) and verify against the server by reloading.

---

## 4. The tool layer: `BrowserSession` (`browser_tools.py`)

These are the only operations either mode needs.

| Tool | Returns / does |
| --- | --- |
| `goto(url)` | Loads, settles, dismisses consent banners, scrolls lazy content |
| `observe()` | **The page as questions + actions.** Each question has `id` (stable, from the question text, e.g. `q:insured-entity-type`), `question`, `kind` (text / choice / checkbox / dropdown / date…), `required`, `value`, `options`, `message`. Actions: buttons and links with `id`, `label`, `disabled`. Also headings, page messages and an annotated screenshot |
| `fill(qid, value, context)` | Sets the answer **the right way for that widget** (below), then re-observes and returns `now` (read-back), `message` and any `new_questions` it revealed |
| `fill_secret(qid, file, key)` | Fills from `credentials.json` without the value passing through the caller |
| `click(target)` | By action id, or best text match; waits for SPA navigations; reports URL change, dialogs, downloads, new tabs |
| `errors()` | Page alerts plus per-question validation messages |
| `text()` | Visible page text (used to read the quote) |
| `set_timezone(tz)` | Emulates the browser time zone through CDP |
| `narrate(text)` | Caption overlay (showcase recordings only) |

**How `fill` handles different widgets:**
- **Choice groups** (Yes/No, cards): booleans map to Yes/No; otherwise it clicks the option with the best text match.
- **Native `<select>`:** best-matching option.
- **Checkbox:** set to true or false, clicking only if needed.
- **Dates:** ISO dates are converted to the field's `MM/DD/YYYY` digit order.
- **Text / autocomplete / searchable dropdown:**
  1. Click the field, type the value, and detect any suggestion list that appeared.
  2. **Rank the suggestions** by text match plus overlap with the `context` values, e.g. city/state/ZIP for an address.
  3. Click the best one.
  4. If the field didn't take it, **fall back to the keyboard**: ↓ × n, then Enter.

Every call is appended to `sessions/<run>/actions.jsonl`.

---

## 5. Method A: the deterministic recipe

### 5.1 Recipe format (`recipes/pathpoint_gl.json`)
```jsonc
{
  "truth_root": "canonical_answers",   // merged over tarzan_request.answers
  "timezone_from_state": true,         // CA → America/Los_Angeles
  "default_answer": "No",              // required Yes/No questions with no rule
  "steps": [
    {"do": "goto", "url": "https://demo.pathpoint.dev/login"},
    {"do": "fill_secret", "question": "^email$", "key": "username"},
    {"do": "click", "action": "^sign in$"},
    {"do": "flow_loop", "until_url": "/edit/", "advance": "^(enter|next|start submission)$",
     "wait_while": "analyzing|hold tight|processing"},
    {"do": "form_loop", "next": "^next$", "until_url": "/edit/review", "fallback": "^review$"},
    {"do": "check_no_warnings"}, {"do": "click", "action": "^submit$"},
    {"do": "wait", "heading": "quoted|declined|referred", "timeout": 600, "reload_every": 30},
    {"do": "extract_quote"}
  ],
  "rules": [                            // question-text regex → value expression over truth data
    {"match": "insured entity type", "value": "ENTITY_TYPES.get(corporation_type.lower(), corporation_type)"},
    {"match": "more than 50% .* receipts from liquor", "value": "yesno(alcohol_sale_pct > 50)"},
    {"match": "^alcohol sales$", "value": "round(annual_revenue * alcohol_sale_pct / 100)"},
    {"match": "requested policy period", "values": ["mdy(effective_date)", "mdy(policy_end_date)"]},
    {"match": "^requested .* limit$", "skip": true}
  ],
  "cards": [                            // choices rendered as clickable cards
    {"options": "^restaurant - ", "value": "carrier_class_label"}
  ]
}
```
Value expressions are small Python expressions evaluated over the truth data, with helpers (`yesno`, `mdy`, `round`) and constants such as `ENTITY_TYPES`. Rules are matched in order, so specific ones go first.

### 5.2 Runner algorithm (`recipe_runner.py`)
- **`answer_page`** (runs on every screen), repeated while answers reveal new questions:
  1. Observe the page.
  2. For each question, find the first rule whose regex matches the question text.
  3. **No rule and required:** if it's a Yes/No question, answer `default_answer` and log it; otherwise **stop with a report** naming the question.
  4. Skip the question if it already holds the wanted value.
  5. Otherwise `fill` it.
  6. Then apply the **card rules**.
- **`flow_loop`**: state-driven handling of the pre-form screens. It answers whatever is shown, presses whichever advance button exists, and waits while the site says it's processing, so it tolerates skipped or reordered screens.
- **`form_loop`**: answers a page and presses Next. If Next isn't enabled yet, it waits and re-answers (content still loading). If Next doesn't advance, it checks for errors and then tries the fallback action.
- **Final `wait`** reloads every 30 s, because some quote results only appear after a refresh.
- **Output:** `sessions/<run>/result.json` holds the status, the quote, and every answer with its source (`rule`, `default` or `card`), plus skipped questions and problems.

### 5.3 Run it
```bash
cd ~/OCR/scout && source ../.venv/bin/activate
python recipe_runner.py recipes/pathpoint_gl.json truth.json            # headless
python recipe_runner.py recipes/pathpoint_gl.json truth.json --headed \
       --video showcase/run2_recipe --narrator "Recipe (no AI)"         # showcase mode
```

---

## 6. Method B: the AI agent

### 6.1 Loop
```
system: task + guardrails + answering policy ("truth first, derive second, else No")
cached: tool definitions + truth.json
loop:
  observe()                      → questions/actions for the current screen (+ screenshot if needed)
  model maps questions → answers, citing the truth field used
  fill(...) per answer           → check `now` / `message`, re-plan on mismatch
  click(Next | Submit)           → on no navigation: errors() → fix → retry
until quote page → text() → structured quote output
```

### 6.2 What it has to decide, and why a model helps
- **Semantic mapping** between the carrier's wording and our fields ("Insured Entity Type" ↔ `corporation_type`).
- **Derived answers:** revenue × percentage; thresholds ("> 50% liquor?").
- **Recovery:** a wrong suggestion picked, validation that won't clear, a blocked Next, unexpected screens.

### 6.3 Model choice and cost (to be measured)
| Model | $/M tokens in/out | Role |
| --- | --- | --- |
| Claude Haiku 4.5 | 1 / 5 | Per-page mapping (structured JSON output); cheapest |
| Claude Sonnet 5 | 2 / 10 | Mid option for mapping |
| Claude Opus 5 | 5 / 25 | Escalation when something goes wrong; hardest reasoning |

The recommended design: **code drives the loop**, a small model does per-page mapping with structured outputs, and escalation to Opus happens only on failures. Tool definitions and `truth.json` sit in a **cached prompt prefix**. The rough estimate is $0.15–$2.50 per quote, not yet measured.

### 6.4 Status
The showcase agent run was performed by Claude working interactively through `agent_cli.py`; decisions are visible in the captions and in `actions.jsonl`. Automating it needs a small Python loop on the Anthropic SDK (tool runner) calling the same `BrowserSession` methods, plus an API key.

---

## 7. Combining the two

```
recipe_runner ──► unmatched required question / page won't advance / unexpected screen
                      │
                      ▼
               agent(current page state, truth.json, the failing question)
                      │ resolves it
                      ▼
               emits a new rule  {"match": "<question regex>", "value": "<expression>"}
                      │
                      ▼
               appended to recipes/<carrier>.json → next run is deterministic again
```

- **Known carrier:** recipe only. Fast, free, reproducible.
- **Carrier change:** the recipe stops on the new element, the agent handles it, and a new rule is written.
- **New carrier:** an agent-driven first run, whose `actions.jsonl` becomes the draft recipe.

The integration points already exist. The runner stops with a structured `problems` entry (question text, id, kind, URL). The agent's fills are logged with the question text and value, which is what a rule is made from.

---

## 8. Results

| | Recipe | Agent (interactive) |
| --- | --- | --- |
| Outcome | Quoted | Quoted |
| Quote | Navigators A+, $1M/$2M, **$11,333.26** | same |
| Duration | ~7 min | ~8.5 min |
| Answers | 41 (1 defaulted No: separate liquor-liability policy) | same decisions |
| Evidence | `showcase/run2_recipe.mp4`, `sessions/…/result.json` | `showcase/run1_agent.mp4`, `actions.jsonl` |

---

## 9. Engineering lessons (all fixed generically)

| Problem found | Fix |
| --- | --- |
| The app scrolls an inner panel; the scout only saw the first screen | Scroll-panel detection, multi-pass discovery, stitched screenshots |
| Clicks refused because Playwright treated elements inside an `aria-disabled` ancestor as disabled | Hit-test the element's centre; forced click when it genuinely receives the pointer |
| Address suggestions: two lines per option, first match was the wrong city | Treat multi-line options as one; rank by context overlap; keyboard fallback |
| Exact 12-month policy period rejected | Timezone mismatch (browser in UTC+5). The browser time zone is now derived from the applicant's state |
| Flow varied between runs (category screen sometimes skipped) | State-driven `flow_loop` instead of fixed steps |
| Content loads after navigation; results appear only after a refresh | Retry loops; reload-while-waiting |
| Autosave forms persisted probe changes | No unrecoverable commits, restore loop, server-side verification via reload |
| GraphQL reads counted as saves | Classify by `mutation` in the request body |
| Clear (×) buttons wiped dependent fields | Guardrail: clear or reset buttons are not clicked by default |

---

## 10. Known limitations and next work

- **Tool gaps:**
  - dropdown read-back sometimes empty (value shown as a chip, not in the input);
  - date read-back format comparison;
  - card choices not yet grouped under their question text;
  - generic icon class names used as labels;
  - fixed-position elements mis-drawn on stitched screenshots.
- **Speed:** each `fill` re-observes the whole page (about 20 s on long pages). An incremental observe, re-scanning only the changed region, would cut run time a lot.
- **Scope:** one carrier and one line tested. Next: a second carrier plus a small benchmark (applicants × carriers) run on every change.
- **Production concerns:**
  - move secrets to a vault;
  - put Submit behind an approval setting on live sites;
  - add retries and alerting around carrier downtime;
  - install Chromium's system libraries properly (`sudo playwright install-deps chromium`); runs currently rely on a user-level copy of libnss3 in `~/.cache/scout-libs`.

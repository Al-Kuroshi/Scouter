# Scout

**Scout lets any AI agent or program read and complete web forms.** It opens a page in a real browser and finds every question and button. It works out what each one is asking and does, then answers and clicks like a person would. It reads each value back to confirm it took.

When the page's code doesn't reveal enough, Scout falls back to the screenshot:
- **OCR** reads text that isn't in the page's code.
- **OpenCV shape detection** finds controls that exist only as pixels: canvas forms, plain `<div>`s, custom widgets.

The repository has two layers:

| Layer | Folder | What it is |
|---|---|---|
| **Framework** | `scout/` | Site-independent. Maps pages, drives a browser for an agent, provides the visual fallback, and includes an LLM driver. |
| **Application** | `apps/insurance/` | Insurance quote automation built on the framework: carrier recipes, a fact library per business, and an AI answerer. It is an example of using Scout, not part of it. |

---

## Contents

1. [Repository layout](#1-repository-layout)
2. [Install](#2-install)
3. [Page Scout: map a page](#3-page-scout-map-a-page)
4. [Live Browser Tools: drive a page](#4-live-browser-tools-drive-a-page)
5. [Visual fallback: OCR + OpenCV](#5-visual-fallback-ocr--opencv)
6. [LLM driver (OpenRouter)](#6-llm-driver-openrouter)
7. [Using Scout from your own code or agent](#7-using-scout-from-your-own-code-or-agent)
8. [Insurance application](#8-insurance-application)
9. [Configuration and output](#9-configuration-and-output)
10. [Safety guardrails](#10-safety-guardrails)
11. [Tests and benchmark](#11-tests-and-benchmark)

---

## 1. Repository layout

```
scout-framework/
├── README.md                     this guide
├── requirements.txt              Python dependencies
├── pyproject.toml                package metadata (pip install -e .)
├── .env.example                  copy to .env (git-ignored) and put API keys in it
├── config/
│   └── credentials.example.json  copy to credentials.json (git-ignored) and fill in
│
├── scout/                        ── THE FRAMEWORK ─────────────────────────────────────────────
│   ├── __main__.py               `python -m scout <command>` entry point
│   ├── paths.py                  where config is read and output is written
│   ├── usage.py                  token + cost ledger of every LLM call (python -m scout usage)
│   │
│   ├── page/                     Page Scout: understand one page
│   │   ├── page_scout.py         load, settle, discover, classify, (optionally) probe; writes the report
│   │   ├── probe.py              tries form fields for their real behaviour, then restores them
│   │   ├── classify.py           what each element is (text field, dropdown, radio, button, link, ...)
│   │   ├── llm_view.py           page.md: a compact text view of a page for an AI
│   │   ├── imaging.py            annotated screenshots and per-element crops
│   │   └── js/                   in-page scripts: element discovery, labels, dialog dismissal, scrolling
│   │
│   ├── vision/                   the visual fallback
│   │   ├── ocr.py                RapidOCR (PP-OCRv5 English, ONNX Runtime, CPU)
│   │   ├── visual_detect.py      OpenCV + OCR: finds text fields, dropdowns, radios, checkboxes, buttons
│   │   └── bench.py              benchmark: scores visual detection against each page's DOM
│   │
│   ├── tools/                    Live Browser Tools: a session an agent drives one call at a time
│   │   ├── browser_tools.py      BrowserSession: goto / observe / fill / click / errors / fill_secret ...
│   │   ├── session_server.py     keeps one session open and serves tool calls on a local socket
│   │   └── agent_cli.py          calls one tool on that server from the shell
│   │
│   └── llm/                      an LLM operating the Live Browser Tools
│       ├── openrouter.py         OpenRouter client (free models; rate limits handled)
│       └── agent.py              the agent loop: tools, guardrails, logging
│
├── apps/
│   └── insurance/                ── AN APPLICATION BUILT ON SCOUT ─────────────────────────────
│       ├── recipe_runner.py      replays a carrier recipe with the browser tools (no LLM needed)
│       ├── answerer.py           AI fallback: writes a reusable rule for a question no recipe rule covers
│       ├── facts.py              the fact library: load, derive, check, export a business's facts
│       ├── form_check.py         compares each page with the known form map (new or changed questions)
│       ├── branch_explorer.py    finds which answers reveal or hide other questions
│       ├── question_set.py       the minimal set of facts every carrier asks for
│       ├── recipe_writer.py      writes a recipe from driven runs' logs (explore once, replay forever)
│       ├── autopilot.py          explore → write → replay → repair, in one command
│       ├── site_notes/           optional hints for the LLM agent, per site
│       ├── recipes/              one JSON recipe per carrier (steps, rules, cards)
│       ├── fact_library/         schema.json + one JSON file per sample business
│       └── form_maps/            questions the branch explorer found
│
├── tests/
│   ├── fixtures/                 local HTML test pages (normal forms, canvas form, div-only form, ...)
│   └── test_visual_fixtures.py   renders the visual fixtures and checks detection
├── benchmarks/visual/web/        17 benchmark screens from public sites, with their DOM answer keys
└── issues/                       open work as tickets (index: issues/README.md)
```

Everything a run produces goes to `output/`, which is git-ignored.

---

## 2. Install

Needs Python 3.10+. It is tested on Linux/WSL with Python 3.12.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
# Linux only, if Chromium complains about missing libraries:
sudo playwright install-deps chromium
```

The OCR models (a few MB) download automatically the first time OCR runs. Run every command from the repository root.

API keys (only needed for the LLM parts) go in `.env`:

```bash
cp .env.example .env          # then edit: OPENROUTER_API_KEY=sk-or-...
python -m scout openrouter ping
```

`.env` is git-ignored and read automatically. Real environment variables take precedence over it.

Check the install:

```bash
python -m scout                                   # lists the commands
python -m tests.test_visual_fixtures              # renders 3 test pages and checks visual detection
```

---

## 3. Page Scout: map a page

Maps one page completely and writes a report. Use it to **understand** a page before acting, or as an audit of what a page does.

```bash
python -m scout page https://example.com --scout-only          # find and classify everything; click nothing
python -m scout page https://example.com                       # also try each control and record what it did
python -m scout page tests/fixtures/test_page.html --scout-only # a local file works too
python -m scout page <url> --scout-only --visual               # also find controls only visible in the screenshot
python -m scout page <url> --probe-only                        # try form fields for their real behaviour, then restore
```

Useful options: `--headed` (watch the browser), `--max-elements N`, `--max-minutes N`, `--no-ocr`, `--deny word1,word2` (skip matching controls). Run `python -m scout page --help` for all of them.

**Output** (`output/runs/<time>_<page>/`):

| File | What |
|---|---|
| `page.json` | Everything: each element's kind, label, question, options, position, state, and what interacting with it did |
| `page.md` | A compact text view of the page for an AI to read |
| `report.html` | A human-readable report |
| `full_page.png`, `full_page_annotated.png` | The page, and the page with every element outlined and numbered (visual-only finds in amber) |
| `interactions/` | Before/after screenshots of each interaction |

---

## 4. Live Browser Tools: drive a page

A browser session that stays open and is driven one call at a time. Use it to **complete** a page. It is the interface an AI agent uses.

### 4.1 The tools

| Tool | What it does | Returns |
|---|---|---|
| `goto(url)` | Opens a page | url, title |
| `observe(visual=None)` | Reads the page into **questions** (by id, e.g. `q:business-name`) and **actions** (e.g. `a:continue`). `visual=True` also adds controls found in the screenshot. | questions, actions, headings, messages, screenshot path, and `text` (a compact view) |
| `fill(qid, value, search=None)` | Answers a question the way a person would (types, picks, ticks), then reads it back. `search` is what to type into a search-as-you-type dropdown. | ok, the value now shown, any validation message, questions that appeared |
| `fill_secret(qid, creds_file, key_path)` | Fills a username or password from the credentials file; the value never passes through the caller | ok |
| `click(target)` | Presses an action, by id or by visible text | whether it navigated, the new url, dialogs, new tabs, downloads, messages |
| `errors()` | Validation messages, for the page and for each question | text |
| `text()` | The visible text of the page | text |

Each call is logged with a screenshot in `output/sessions/<time>/`.

What `observe()["text"]` looks like:

```
# Business details
https://example.com/apply/step-2
## Questions (3)   ✱ required
q:business-name                ✱ text                      = —
                                 “Business name”
q:industry                     ✱ dropdown                  = —  options: Restaurant | Retail | Construction
                                 “Industry”
q:has-employees                ✱ choice                    = —  options: Yes | No
                                 “Does the business have employees?”
## Actions (2)
a:back                           button     Back
a:continue                       button     Continue
```

### 4.2 From Python

```python
import asyncio
from playwright.async_api import async_playwright
from scout.tools.browser_tools import BrowserSession

async def main():
    async with async_playwright() as p:
        s = BrowserSession(headed=True)            # visual=True to also use the screenshot fallback
        await s.start(p)
        await s.goto("https://example.com/form")
        page = await s.observe()
        print(page["text"])
        await s.fill("q:business-name", "The Morning Fork")
        await s.fill("q:has-employees", "No")
        result = await s.click("a:continue")
        print(result["navigated"], result["url"])
        await s.close()

asyncio.run(main())
```

### 4.3 From the shell, or any language (session server)

```bash
python -m scout session --headed               # start once and leave it running (port 8765)
python -m scout call goto https://example.com/form
python -m scout call observe
python -m scout call fill q:business-name "The Morning Fork"
python -m scout call fill q:industry Restaurants --search Restaurant
python -m scout call fill_secret q:password config/credentials.json pathpoint.password
python -m scout call click a:continue          # or: click "Continue"
python -m scout call errors
python -m scout call shutdown
```

The server speaks one JSON object per line over TCP `127.0.0.1:8765`, so any language can use it:

```
→ {"cmd": "fill", "args": {"qid": "q:business-name", "value": "The Morning Fork"}}
← {"ok": true, "qid": "q:business-name", "now": "The Morning Fork", ...}
```

Options: `--port`, `--headed`, `--video <folder>` (record the session). Point the client at another port with `SCOUT_PORT=<port>`.

---

## 5. Visual fallback: OCR + OpenCV

Used when the page's code doesn't expose a control: forms drawn on a `<canvas>`, plain `<div>`s with a single document-level click handler, Shadow DOM, iframes, custom widgets.

**How it works:**
1. OCR reads every line of text in the screenshot.
2. OpenCV finds shapes in three ways:
   - edge contours and line morphology give rectangles;
   - Hough circles give round shapes;
   - a fill walk from each text line finds borderless buttons and pale tabs.
3. Each shape is classified from its size, roundness, fill and the text in and around it:
   - text field, dropdown (chevron or "Select…"), date field ("MM/DD");
   - radio (ring, with a dot if selected), checkbox (tick or fill if checked);
   - button, and disabled controls.
4. Letters, icons, logos and illustrations are filtered out. Each control is labelled from the text above it or beside it.

```bash
python -m scout detect screenshot.png          # what it finds in any image
```

```python
from PIL import Image
from scout.vision.visual_detect import detect
for c in detect(Image.open("screenshot.png")):
    print(c["kind"], c["label"], c["bbox"], c["state"], c["cues"])
```

In the live tools, call `observe(visual=True)`. Controls found only in the screenshot then appear as questions and actions with ids `q:v-…` / `a:v-…` and `found_visually: true`. `fill` and `click` work on them by clicking their position and reading the result back from the next screenshot.

**Accuracy** (the page's own DOM as the answer key, with detection working on the screenshot alone):

| Screens | Recall | Precision | Kind right | Label right |
|---|---|---|---|---|
| 17 public-site screens (`benchmarks/visual/web`) | 95.3% | 92.1% | 95.0% | 87.5% |
| 43 insurance-portal screens (not included) | 97.3% | 99.0% | 97.5% | 97.3% |

About 1 s per screen on a CPU.

---

## 6. LLM driver (OpenRouter)

An LLM from [OpenRouter](https://openrouter.ai) operates the Live Browser Tools by itself. Free models work.

```bash
# OPENROUTER_API_KEY=sk-or-... in .env (§2), or export it; get one at https://openrouter.ai/keys
python -m scout openrouter models                           # today's free models that support tool calling
python -m scout openrouter ping                             # check the key and the model
python -m scout openrouter key                              # your limits and today's usage

python -m scout agent https://example.com/form --task "Fill in the contact form; stop before sending" --headed
python -m scout agent <url> --facts my_facts.json --task "..."   # facts = any JSON object {name: value}
```

| Option | Default | |
|---|---|---|
| `--model a,b,c` | `SCOUT_LLM_MODEL`, else `qwen/qwen3.8-27b:free`, then `nvidia/nemotron-3-super-120b-a12b:free`, then `google/gemma-4-31b-it:free` | Fallback order; OpenRouter moves on when a model is busy |
| `--max-turns` | 25 | One model call per turn |
| `--visual` | off | Also use the screenshot fallback |
| `--allow-submit` | off | Allow final Submit / Bind / Purchase / Pay clicks |
| `--notes FILE` | none | Site hints (flow, quirks) added to the model's instructions; repeatable. Example: `apps/insurance/site_notes/demo.pathpoint.dev.md` |
| `--headed`, `--video DIR`, `--narrator NAME` | off | Watch it, or record it (with on-screen captions of each step) |

The model's tools are:
- `observe`;
- `fill_many`: answers a whole page in one call;
- `fill_secret`: takes a credential key only, so the model never sees passwords;
- `look`: sends a screenshot of the visible page to the model when a tool result seems wrong. That request goes only to image-capable models (`SCOUT_LLM_VISION_MODEL`, else the free ones that accept images), and the image is dropped after one turn;
- `click`, `goto`, `errors`, `finish`.

A field that has failed twice is not retried. A failed dropdown fill shows the model the options it saw.

Every action returns the updated page, and older page views are trimmed from the conversation. The run ends with a status (`done`, `ready_to_submit` or `stuck`), a summary and token usage. Everything is logged in `output/sessions/<time>/llm_agent.jsonl`.

### 6.1 Token and cost log

Every LLM call made anywhere in the project is appended to **`output/usage/llm_usage.jsonl`**. That covers the agent, the insurance answerer (OpenRouter or Claude), and pings. Each line has the time, provider, source, run, model, prompt / completion / reasoning / cached tokens, and the cost in USD as reported by OpenRouter (free models cost $0; Claude reports no cost, so those lines have tokens only).

```bash
python -m scout usage                       # totals: overall, by day, by model, by source
python -m scout usage --by run              # per run (agent session id, carrier/business for the answerer)
python -m scout usage --since 2026-10-01    # from a date (UTC)
python -m scout usage --last 20             # the latest calls
python -m scout usage --account             # plus OpenRouter's own figures (spend today/month, free requests used)
```

The agent's end-of-run summary also includes `usage.cost_usd` for that run.

**Paid models are refused** unless `SCOUT_ALLOW_PAID=1`, so credit on the account is never spent by accident.

**Free-tier limits:** 20 requests a minute; **50 a day** without credits, 1,000 a day after buying $10 of credits. The client spaces its calls and retries rate limits by itself. A short form takes about 3–6 requests; a long multi-page application takes about 30–60.

---

## 7. Using Scout from your own code or agent

Pick the interface that fits:

| You have | Use |
|---|---|
| Python code | `BrowserSession` (§4.2). Everything is async Playwright. |
| An agent with tool calling (any LLM, any framework) | Expose `observe`, `fill`, `click`, `errors` as tools that call `BrowserSession` or the session server. `scout/llm/agent.py` is a complete worked example: tool schemas, loop, guardrails. |
| Another language, or a shell-driven agent | The session server (§4.3): one JSON line per call over a local socket |
| A need to understand a page without acting | Page Scout (§3): read `page.json` or `page.md` |
| Only screenshots | `scout.vision.visual_detect.detect(image)` (§5) |

Tips:
- Give the model `observe()["text"]`, not the full JSON. It carries the same information in far fewer tokens.
- Question ids (`q:business-name`) are stable across calls on the same page, and also across runs when the page doesn't change.
- `fill` reports `ok: false` together with the value it actually sees and the page's validation message. Show both to the agent so it can correct the answer.

---

## 8. Insurance application

`apps/insurance/` fills insurance quote applications for sample businesses. It shows the pattern for a production use of Scout: a **deterministic recipe** for known sites, with an **AI fallback** only for questions the recipe doesn't cover.

### 8.1 Facts

```bash
python -m apps.insurance.facts check                    # validate every business against fact_library/schema.json
python -m apps.insurance.facts show morning_fork        # one business's facts (stored + derived)
python -m apps.insurance.facts export morning_fork > output/mf.json   # plain JSON, e.g. for `scout agent --facts`
```

Sample businesses: `morning_fork`, `harborline_electric`, `blue_heron`, `lantern_street`, `riverbend_coffee` (all fictional).

### 8.2 Running a recipe

Put the site's login in `config/credentials.json`, using the same shape as `credentials.example.json`. Then:

```bash
python -m apps.insurance.recipe_runner recipes/pathpoint_gl.json facts --business morning_fork --headed
```

| Option | |
|---|---|
| `--allow-submit` | Also run the final step (submit / get quote); otherwise it stops at `ready_to_submit` |
| `--ai-fallback api \| openrouter \| queue` | Questions with no rule go to Claude (`ANTHROPIC_API_KEY`), to OpenRouter (`OPENROUTER_API_KEY`, `SCOUT_LLM_MODEL`), or to a queue in `output/answers/pending.json` for a person or agent to answer |
| `--resume auto \| never \| force` | Reopen the draft a failed run left, or always start new |
| `--show-visual`, `--capture-bench NAME` | Demos: `--show-visual` draws what OCR + OpenCV see on each page; `--capture-bench NAME` saves benchmark screens |
| `--video DIR`, `--max-minutes N` | Record the run; time limit |

A recipe (`recipes/*.json`) contains:
- `steps`: the flow (goto, log in, click, answer each page, extract the quote);
- `rules`: question-text regex → expression over facts;
- `cards`: options drawn as clickable cards.

Required yes/no questions that no rule covers are answered "No". Rules the AI answerer writes are validated first, then saved to `recipes/<carrier>.learned.json` for review.

### 8.3 Writing recipes automatically (explore → write → replay)

A new site doesn't need a hand-written recipe. One run driven by the LLM agent is turned into a recipe, which then replays with no LLM and at no cost:

```bash
# all of it in one command: explore if there's no recipe, write it, replay to prove it; repair when a replay fails
python -m apps.insurance.autopilot --url https://demo.pathpoint.dev/login --credentials pathpoint \
    --name pathpoint_auto --business morning_fork [--video] [--ai]

# or step by step: write a recipe from one or more runs' logs (any driven run works: agent or recipe runner)
python -m apps.insurance.recipe_writer --run output/sessions/<run>:morning_fork \
    --run output/sessions/<run>:harborline_electric --name pathpoint_auto [--ai openrouter]
```

What the writer produces from the logs:

| Part | How |
|---|---|
| **Flow** | The login steps, then one `flow_loop`: answer the page, dismiss pop-ups, and press *that page's* forward button (learned per page). Final Submit is held back. |
| **Rules** | Each question becomes "exact question text → expression over facts", kept only if it reproduces **every** run's answer. It tries, in order: boolean facts and comparisons (`yesno(alcohol_sale_pct > 50)`); facts with the same value; dates from date facts (`add_years(effective_date, 1)`); the first item of a list fact; lookup tables learned from the runs (`sole_proprietor` → "Individual"); an LLM rule (`--ai`), checked the same way; otherwise a literal, flagged for review. |
| **Cards** | Options picked by clicking. Range options use a number fact ("6 years or more" ← `owner_years_experience`). Others use a table on the fact the page's question is about (`gl_class_code` → class label). |
| **Review** | `review` in the recipe lists literals and anything that couldn't be tied to a fact. `generated_from` lists the runs it was learned from. |

More runs make a better recipe. Runs of different kinds of business add their own pages and table entries, and rules that only fit one business by coincidence are rejected.

### 8.4 Other tools

```bash
python -m apps.insurance.branch_explorer recipes/pathpoint_gl.json facts --business morning_fork --pages eligibility
python -m apps.insurance.question_set                  # which facts all carriers ask for (reads output/sessions)
python -m apps.insurance.answerer pending              # questions queued for an AI answer
```

---

## 9. Configuration and output

Set these in `.env` (see `.env.example`) or in the environment; the environment wins.

| Environment variable | Default | |
|---|---|---|
| `SCOUT_OUTPUT` | `output/` | Where runs, sessions, run state and queued answers go |
| `SCOUT_CREDENTIALS` | `config/credentials.json` | Site logins, used by `fill_secret` |
| `OPENROUTER_API_KEY` | — | LLM driver and the `openrouter` answerer backend |
| `SCOUT_LLM_MODEL` | see §6 | Comma-separated OpenRouter model ids |
| `ANTHROPIC_API_KEY` | — | Claude as the insurance AI answerer (`--ai-fallback api`) |
| `SCOUT_ANSWER_BACKEND` | auto | Force the answerer backend: `api`, `openrouter` or `queue` |
| `SCOUT_ALLOW_PAID` | off | `1` allows OpenRouter models that cost credit (ids without `:free`); otherwise they're refused |
| `SCOUT_LLM_VISION_MODEL` | free image-capable models | Models used for requests that carry a `look` screenshot |
| `SCOUT_PORT` | 8765 | Port `python -m scout call` talks to |

```
output/
├── runs/<time>_<page>/       Page Scout reports
├── sessions/<time>/          live sessions: actions.jsonl, screenshots, llm_agent.jsonl
├── usage/llm_usage.jsonl     every LLM call: tokens and cost
├── videos/                   recordings (--video)
├── run_state/                recipe runner: which draft to resume
└── answers/                  AI answerer queue (pending.json, replies.json)
```

---

## 10. Safety guardrails

- **Page Scout** skips submit buttons of POST forms, and delete/buy/log-out style controls, unless `--allow-submit` / `--allow-destructive` is given. Probes restore every field they change.
- **Recipe runner** and **LLM agent** stop before the final submission unless `--allow-submit` is given.
- **Credentials** are read from the credentials file by key. They are never printed, logged or sent to a model.
- `config/credentials.json`, `.env` and `output/` are git-ignored.

---

## 11. Tests and benchmark

```bash
python -m tests.test_visual_fixtures                   # canvas form, div-only form, interactive canvas: expected controls found
python -m scout page tests/fixtures/test_page.html --scout-only   # the main DOM test page: 35 elements, 5 skipped by guardrails
python -m scout bench score                            # visual detection vs. the DOM answer key (~5 s, OCR cached)
python -m scout bench score --details                  # every miss, false alarm, wrong kind or label
python -m scout bench capture <url> [<url> ...] --name mysites   # add your own benchmark screens
```

`tests/fixtures/` holds these test pages:
- `test_page.html`: every common control type, plus tricky ones (Shadow DOM, iframe, listener-only div);
- `label_page.html` and `grid_page.html`: labelling edge cases;
- `visual_*.html`: forms the page's code doesn't reveal.

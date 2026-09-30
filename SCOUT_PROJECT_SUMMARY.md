# Scout: project summary (core ideas, decisions, state)

_As of 2026-09-30._ Enough to carry on without the chat history. Details: the repo's `README.md` (usage),
`CLAUDE.md` (rules), `MEMORY.md` (history and results) and `issues/` (open work).

---

## 1. The goal

A framework that lets **any AI agent or program read and complete web forms**. Starting from OCR and a page
scout, it tells another piece of software or an LLM what a page asks, what its controls do, and how to answer
it. Insurance quoting (Pathpoint, Pie, Thimble) is the application used to prove it.

The user's later goal: **Scout scouts and fills similar sites on its own, with no Claude in the loop**, as
consistently as Claude managed on Pathpoint. **Generic fixes only**, never site-specific hacks.

## 2. Where things are

| What | Where |
|---|---|
| **Main repo** (structured, what gets used and shared) | `/home/daslaptop/scout-framework` → GitHub `Al-Kuroshi/Scouter`, branch **`main`** (private) |
| **Lab** (the original flat working dir + all docs + deck) | `/home/daslaptop/OCR/scout` and `/home/daslaptop/OCR/*.md` → branch **`lab`** |
| Run history, sessions, videos (not in git) | `/home/daslaptop/OCR/scout/{sessions,runs,showcase}`, `scout-framework/output/` |
| Recordings | `C:\Users\DASLAPTOP\Videos\Scout showcase\` (Runs 1–7) |
| Secrets (git-ignored) | `scout-framework/config/credentials.json` (pathpoint, pieinsurance, thimble), `scout-framework/.env` (OpenRouter key; **expires 2026-10-06**), `/home/daslaptop/OCR/MFA/.env` (MFA backend) |
| Site plug-ins (git-ignored) | `scout-framework/sites/thimble/` (MFA hook) |
| Python | `/home/daslaptop/OCR/.venv` (the new repo has no venv of its own yet) |

## 3. Architecture

Two layers: the **framework** (`scout/`, site-independent) and **applications** on top (`apps/insurance/`).
The framework never imports from apps.

| Part | What it does |
|---|---|
| `scout/page/` **Page Scout** | Playwright loads a page. In-page JS finds every interactive element, names it (labels, aria, context, OCR as a last resort) and classifies it. Optional probing tries each field and then restores it. Output: `page.json`, `page.md` (compact view for an LLM), an annotated screenshot and a report. |
| `scout/vision/` **Visual fallback** | RapidOCR (PP-OCRv5, CPU) + OpenCV shape detection. Finds text fields, dropdowns, radios, checkboxes and buttons that exist only as pixels (canvas, div-only, Shadow DOM, iframes). A benchmark uses each page's own DOM as the answer key. |
| `scout/tools/` **Live Browser Tools** | `BrowserSession`: `goto`, `observe` (questions by id `q:…`, actions `a:…`), `fill` (acts like a person and reads the value back), `click` (follows navigation), `errors`, `fill_secret`. Also a local socket server + CLI so any language or agent can drive it. `cdp_port=` lets a hook attach its own tools. |
| `scout/llm/` **LLM driver** | OpenRouter client (free models, rate limits, **paid models refused unless `SCOUT_ALLOW_PAID=1`**) and an agent loop: `fill_many`, `look` (screenshot to a vision model), site notes, a retry guard, a never-press guard, `--hook` for custom logins. |
| `scout/usage.py` | A ledger of every LLM call (tokens and cost): `python -m scout usage`. |
| `apps/insurance/` | Fact library (5 fictional businesses), carrier recipes, recipe runner, AI answerer, form maps, **recipe writer** and **autopilot**. |

## 4. Core ideas and decisions (and why)

**Understanding pages**
- **The DOM first, pixels as the fallback.** DOM discovery is exact and cheap. OCR and OpenCV cover what the DOM hides. The visual pass is off by default and switched on per call.
- **Questions and actions, not raw elements.** Agents get "what the page asks" (grouped, labelled, with required flags and options) and "what can be pressed". That's much smaller than HTML and easier to reason over.
- **Every action reads back.** `fill` confirms what the page now shows. **Accurate reports matter most for weaker LLMs**, because they trust tool output. Many fixes were misreports: MUI Selects read as empty, dates in other formats, address widgets that split into parts, multi-pick chips.

**Filling forms**
- **Deterministic recipes first, the LLM only as a fallback.** Recipes are repeatable and free. The AI answerer writes **rules over facts**, not answers, and every rule is **validated** before it's used or saved.
- **Facts are neutral** ("llc", 16910, 850000). A recipe turns them into each carrier's wording.
- **Missing info → "No"**, where No is an option, logged as a default. Checkbox lists with nothing ticked get **"None of the above"** (the same policy).
- **Never press a final Submit / Bind / Pay** without `--allow-submit`. The guard has to let "Quote or Bind" (an entry point) through: ISS-020.

**LLMs and cost**
- **OpenRouter free models** (qwen3.8-27b, nemotron-3-super-120b, gemma-4-31b; Inkling and Nemotron-Ultra are also good). $10 credit was bought → **1,000 free requests a day**. Everything so far has cost **$0**.
- **The agent is built to save requests:** a whole page per call, actions return the new page, old pages are trimmed, a failed field isn't retried a third time, and failed dropdowns show the options they saw.
- **Secrets never reach the model.** `fill_secret` fills by credential key.

**Learning sites (the autonomy loop)**
- **Explore once → write the recipe → replay with no LLM → repair on failure** (`apps/insurance/autopilot.py`).
- **The recipe writer** turns session logs into a recipe:
  - The flow is login steps plus a `flow_loop`, with each page's own forward button learned.
  - Pop-ups: learned dismissals, and generic ones **only inside real pop-ups**. A page's own "close" link once exited the wizard about 25 times.
  - Rules must **reproduce every run's answer** (more runs → coincidental rules get rejected). It tries: facts, comparisons using the question's own number and wording (`yesno(alcohol_sale_pct > 50)`, `>= 3` for "at least 3"), dates (`add_years`), several facts combined (full address), learned lookup tables (`sole_proprietor` → "Individual"), list items, cards keyed on the fact the page asks about (range → number fact; otherwise a table).
- **The runner copes with variation:**
  - blank questions that block the page are answered as if required;
  - it stops with a report after 180 s without progress;
  - address search narrows by city;
  - card options with no table entry try the fact's own value.

**Working rules** (the user's)
- **Pie is live:** exactly the runs asked for, no reruns or debugging without asking. Pathpoint is a demo: unlimited runs.
- **MFA / new sites:** the helper is kept outside the main code (`sites/<site>/`, git-ignored). **The form run is one attempt, recorded.** Login may be retried.
- **Docs are written as local `.md` files**, not artifacts. No commits or pushes unless asked.

## 5. Results so far

- **Visual detection** (the DOM as the answer key): web recall 95.3%, precision 92.1%, kind 95.0%, label 87.5%; Pathpoint 97.3 / 99.0 / 97.5 / 97.3. Started at 68.7 / 79.1 / 83.9 / 74.2.
- **Recipe written automatically from 5 runs:** replays Pathpoint **5/5 businesses** to ready_to_submit, first try, with no LLM.
- **LLM exploration with no site notes** (free model): completed the whole Pathpoint application twice (Riverbend 37 calls; Morning Fork 72 calls), $0.
- **The self-repair loop ran unattended** (explore → rewrite → replay). Its final replay failed on the class page because exploratory clicks were learned as picks (ISS-001–004).
- **Thimble (MFA site):**
  - Run 6: the MFA code was stale → fixed (the bridge presses Resend; login retries are allowed).
  - Run 7: cleared MFA, but the never-press guard blocked "Quote or Bind", and the agent then wandered for 24 turns (ISS-020, ISS-021).
  - Site notes: a headed browser, a saved profile with "remember this device", timezone America/Los_Angeles, a 1500×950 window, the wizard inside an iframe, and about 10 codes a day.

## 6. What's next (see `issues/README.md`)

1. **P0:** ISS-020 (the guard lets "Quote or Bind" through); ISS-008 single-attempt mode everywhere.
2. **P1:**
   - learn cleanly from messy explorations: last pick per page, forward-only navigation, ignore nav/status links, click the description in code + description rows (ISS-001–004);
   - per-run runtime and token summary (ISS-006, partly done: `run_summary.json` for agent runs);
   - detect when the agent is lost (ISS-021).
3. **P2:** fewer `observe` calls (ISS-007: about 100 per run); fuzzy rule matching (ISS-010); activity checkboxes from facts (ISS-011); live-test the AI paths (ISS-014); offline tests (ISS-015); a venv / git / key renewal (ISS-017).
4. **P3:** after-submit steps (ISS-013), remaining visual misses (ISS-016), the outdated deck and docs (ISS-018).

## 7. Picking it up somewhere else

```bash
git clone https://github.com/Al-Kuroshi/Scouter.git && cd Scouter        # main
python -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt && playwright install chromium
cp .env.example .env                        # OPENROUTER_API_KEY=... (and SCOUT_ALLOW_PAID only if wanted)
cp config/credentials.example.json config/credentials.json   # fill in the site logins
python -m tests.test_visual_fixtures        # 3 × ok
python -m scout                             # the command list
```
Then read `CLAUDE.md` → `MEMORY.md` → `issues/README.md`, and start from the lowest P number.
`sites/thimble/` and `/home/daslaptop/OCR/MFA/.env` aren't in git: copy them by hand if the MFA site is needed.

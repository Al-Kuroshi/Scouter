# Project memory

Where the project stands and how it got here, so work can continue without the original conversation. Update this file when something important changes: a result, a decision, a new open item.

_Last updated: 2026-09-29_

## Goal

The user's original plan: build a framework, with OCR and a page scout at its core, that gives any other API, software or AI agent what it needs to move through a web page and answer every question on it clearly. Insurance quoting (Pathpoint, Pie) is the application used to prove it. Presentations focus on the framework, not the agent-driven exploration around it.

## History

1. **Original simple OCR pipeline** (`/home/daslaptop/OCR/`: `screenshotter.py`, `box_detector.py`, `ocr_processor.py`, `pipeline.py`). Screenshots, then boxes, then OCR. Superseded, and not copied here.
2. **Page Scout** (`scout/page/`). Playwright + in-page JS discovery, labels, classification, then probing (try each field, restore it). OCR fills in missing labels.
3. **Live Browser Tools** (`scout/tools/`). A session driven one call at a time (observe → questions/actions by id, fill with read-back, click with navigation tracking). An external agent (Claude Code) drove it through `session_server` + `agent_cli` to explore Pathpoint and Pie.
4. **Insurance app** (`apps/insurance/`):
   - deterministic recipes per carrier;
   - a fact library (5 fictional businesses: morning_fork, harborline_electric, blue_heron, lantern_street, riverbend_coffee);
   - an AI answerer that writes reusable rules, validated before use;
   - form maps and a branch explorer;
   - resume of the same draft after a failure (`--resume auto`).

   Pathpoint GL runs reach quote / ready-to-submit for the businesses. Pie WC runs were done once per business.
5. **Visual detection** (`scout/vision/visual_detect.py`), 2026-09-28/29. OpenCV shapes + OCR find controls the DOM doesn't expose: canvas forms, div-only forms, Shadow DOM, iframes, disabled custom widgets. It's built into `observe(visual=True)` and `page --visual`, with overlay demos (`show_visual`, `--show-visual`). It was tuned against a benchmark where each page's DOM is the answer key.
6. **OpenRouter** (2026-09-29): `scout/llm/openrouter.py` + `scout/llm/agent.py`, and an `openrouter` backend for the insurance answerer.
7. **This repo** (2026-09-29) was copied from `/home/daslaptop/OCR/scout` into a structured package layout for GitHub. The original directory is untouched and still has the run history (`runs/`, `sessions/`, `showcase/` videos) and the older docs.

## Current results

Visual detection benchmark (`python -m scout bench score`):

| Set | Recall | Precision | Kind | Label |
|---|---|---|---|---|
| web, 17 screens (in repo) | 95.3% | 92.1% | 95.0% | 87.5% |
| Pathpoint, 43 screens (not in repo) | 97.3% | 99.0% | 97.5% | 97.3% |
| web, first version | 68.7% | 79.1% | 83.9% | 74.2% |

Fixtures expected by `python -m tests.test_visual_fixtures`:
- `visual_canvas`: text_field text_field dropdown date_field radio radio checkbox checkbox button button
- `visual_divs`: text_field dropdown radio radio button
- `visual_canvas_app`: text_field text_field radio radio checkbox button

Speed: about 1 s per screen for visual detection (mostly OCR). Recognition-only crop reads (`ocr.read_crop`) take about 0.24 s.

Verified from this repo on 2026-09-29:
- compile;
- the fixtures test;
- the benchmark (identical numbers);
- page scout on `test_page.html` (35 elements);
- session server goto/observe/fill;
- the LLM agent with a mocked model (the submit guard works);
- a full Pathpoint recipe run for morning_fork (ready_to_submit, no warnings).

## Key decisions and why

- **Deterministic recipes first, LLM only as a fallback.** Recipes are repeatable and free. The AI answerer writes *rules over facts*, not answers, and every rule is validated before use.
- **Visual detection is a fallback**, off by default. It's skipped on scroll-panel pages (stitched images don't map to click coordinates yet).
- **Visual heuristics that matter** (hard-won; see the comments in `visual_detect.py`):
  - The letter test takes its background from the whole OCR line and scales the letter gap with text size.
  - Round and radio tests use thresholds relative to the shape's own contrast, so faint #dee2e6 outlines are read correctly.
  - Placeholder grey means the 3rd-percentile ink is above 100, and coloured text is never a placeholder.
  - Text colour is measured on letter cores only, because of subpixel fringes.
  - The fill walk finds borderless or pale buttons and faint 1-px outlines.
- **OpenRouter free tier:** 20 requests a minute, 50 a day without credits (1,000 a day after $10 of credits). One key covers all models; limits are per account. The agent is built to save requests: `fill_many` answers a page per call, and actions return the new page.
- **Recommended free models** (not yet tested live), in `SCOUT_LLM_MODEL` in `.env`: `thinkingmachines/inkling:free`, then `nvidia/nemotron-3-ultra-550b-a55b:free`, then `qwen/qwen3.8-27b:free`. For the answerer, prefer models that support structured output (qwen3.8-27b, nemotron-3-super-120b). The code default is still qwen3.8 → nemotron-3-super → gemma-4-31b.

## First LLM-agent run on Pathpoint (2026-09-29, morning_fork)

- **Where it got to:** logged in (fill_secret), got through the start flow, chose GL coverage, the Restaurants vertical and the class code "Restaurant – alcohol <30% – table service", and reached `/edit/generalInformation` (the first application page).
- **Where it stopped:** at `--max-turns 38`, status stuck.
- **Cost:** 38 calls, about 214k prompt tokens, $0. The models mixed as the free ones got busy: mostly qwen3.8, some nemotron-3-super, one gemma.
- **17 turns were wasted** retrying the state dropdown on the start page. Picking the address suggestion fills city, zip and state, but Scout's read-back of that state dropdown returns None, so `fill` says ok=false. The recipe runner sees the same ✗ and just moves on.
- **Fixed in the agent:** it refuses a third try at a field that failed twice, and the prompt now says auto-filled or unreadable widgets are fine when the page shows no error.
- **Fixed in Scout the same day.** The widget was an MUI Select, not react-select:
  - `discover.js`: dropdowns drawn as `<div role=combobox>` now read their value from the hidden `<input>` beside them. Their chosen text is never used as their label (MUI points `aria-labelledby` at the element itself). A test marker (`data-testid` / `data-test-marker` …) is now a label source, ahead of generated name/id, and React `useId` ids (`:rg:`) are ignored. The state field is now `…-guided-basics-state` with value "CA", not `…-ca` with no value.
  - `browser_tools.fill`: when a search dropdown's suggestions don't contain the first context item (the city), it retypes with it ("1111 21st Street Sacramento"). One session had picked Santa Monica. When picking a suggestion replaces the question with its parts, fill reports ok with `replaced_by` {new field: value}.
  - The recipe's state rule relied on the old "— CA" label, and briefly let the address rule type into state (it picked "FM"). It is now `— ([a-z ]*\bstate|[a-z]{2})$`.
  - Verified: fixtures 3/3, test_page labels unchanged, benchmark unchanged, and a Pathpoint recipe run clean (Sacramento, no ✗, ready_to_submit).
- The session server has a dev command, `eval_js` (`python -m scout call eval_js "() => …"`), for inspecting a widget's DOM.
- **Recording:** `output/videos/agent_pathpoint_morning_fork*.mp4`, and `Run 5 - …` in the Windows Videos folder.
- A full quote by the agent needs about 60–100 turns at this rate, beyond the 50-a-day free limit (the account had used 46/50 after this run). Options: the $10 credit tier (1,000 a day), or the recipe runner with `--ai-fallback openrouter`.

## Agent and matching improvements (2026-09-29, after the first Pathpoint agent run)

- **Audit of 221 failed fills** in all past session logs:
  - The address/state failures were fixed as above.
  - Entity type "LLC" vs "Limited Liability Company": `match_score` now matches abbreviations by initials, plus a US state code↔name table (CO → Colorado, not Connecticut).
  - Multi-pick chips (MUI Autocomplete / react-select multi) are now read as the input's value.
  - The old checkbox click timeouts stopped after 2026-09-27.
- **Agent:**
  - `--notes FILE` adds site hints to the prompt (`apps/insurance/site_notes/demo.pathpoint.dev.md`).
  - The `look` tool sends a screenshot to image-capable models only.
  - Failed dropdown fills pass `options_seen` to the model, and fills report `chose` and `replaced_by`.
- **Recipe runner:** `fill_secret` waits up to about 9 s for the login field (a harborline run had failed on a slow login form).
- **Verified:** mock tests for look and notes; Pathpoint recipe runs for morning_fork and harborline_electric both clean (no ✗, ready_to_submit); states "California" is read back.

## Explore → write → replay (2026-09-29/30)

The goal the user set: Scout scouts and fills similar sites on its own, with no Claude in the loop, as consistently as Claude managed on Pathpoint. Generic fixes only.

- **`apps/insurance/recipe_writer.py`** turns session logs (from the agent or any driven run) into a recipe. It learns the login steps plus a `flow_loop` with a forward button per page (`advance_by_page`) and learned + generic dismissals. Rules must reproduce every run's answer. The mapping details are in README §8.3.
- **Recipe runner additions:** `add_years` helper; `flow_loop` gets `dismiss` and `advance_by_page`; numeric card values; a card table with no entry is skipped.
- **Framework fixes found along the way:**
  - Fill context is logged.
  - Dates read back as equal whatever their format (ISO vs MM/DD/YYYY).
  - `click` presses Escape and retries when something covers the target, and returns dismiss hints.
  - Dismiss patterns include "close …".
- **Result:** a recipe written from 5 runs (the morning_fork and harborline logs from today, plus lantern_street, riverbend_coffee and blue_heron from 2026-09-27) replayed morning_fork end to end, reaching ready_to_submit. Replays of the other 4 were in progress; the first real LLM exploration without site notes (riverbend) was running.
- **Scoreboard (2026-09-30):**
  - The recipe written from 5 runs (`pathpoint_auto`) replays **5/5 businesses** to ready_to_submit, each first try, 0 ✗, no LLM.
  - The first LLM exploration **without site notes** (riverbend, 37 calls, $0) completed the whole application to Review. The recipe written from it alone ties every answer to facts.
- **Generic fixes from those runs:**
  - Writer: composite values from several facts; tables only when the answer names the fact (single run) and unique table names; "prefilled" when the site's value is inside the answer; cleared fields ignored; repeated wordings get one answer per occurrence.
  - Runner: blank questions on a page with no way forward are answered as required; generic dismissals only inside pop-ups (a page's "close" link exited the Pathpoint wizard about 25 times); stall detection after 180 s; numeric card values.
  - Answerer: retries empty or unreadable replies.
  - `fill`: "street, city, ST zip" typed into a search box → types the street, narrows with the rest.
- **Sites vary between sessions:** Pathpoint sometimes asks the business type before coverage; the address suggestions differ.
- **`apps/insurance/autopilot.py`**: explore if there's no recipe → write → replay; if a replay fails, re-explore that business and rewrite from all runs.

## Usage tracking

Since 2026-09-29, every LLM call is logged to `output/usage/llm_usage.jsonl`; see the totals with `python -m scout usage --account`. The first agent run and ping were backfilled from their logs, marked `backfilled`. On 2026-09-29 the ledger matched OpenRouter's count (7/50 free requests). Everything so far has cost $0.

## Next up (user's plan, 2026-09-30)

- After the current Pathpoint tests, a break. Then **a run on another site that needs MFA**. The user will share their MFA script for that site.
- Keep the MFA script **separate from the main codebase** (for example `sites/<name>/`, git-ignored if it holds anything sensitive). Use it only for the login step.
- **Record it** (video with captions, as for the earlier showcase runs; copy to the Windows Videos/Scout showcase folder).
- **Exactly one run, pass or fail, no retries.** The recipe runner (`max_attempts`/resume) and the autopilot (re-explore on failure) both retry by default, so add and use a single-attempt option. Same spirit as the Pie rule.

## Thimble run (2026-09-30, single attempt, recorded)

- **Site:** https://broker.thimble.com/ (Auth0 at login.thimble.com). Credentials are in config/credentials.json under `thimble`; the MFA helper is in `sites/thimble/` (git-ignored). The helper is the user's mfa-otp.js, unchanged, run by otp_bridge.mjs over CDP (`--cdp-port`); it's hooked in via `--hook sites/thimble/hook.py`. carrierId = `thimble`; the backend settings are in /home/daslaptop/OCR/MFA/.env.
- **Result:** stuck at MFA. The helper switched SMS → email, but the one code from the inbox was rejected ("invalid") and no fresh code arrived in 5 minutes. See ISS-019. 9 LLM calls, 410 s, $0.
- Framework additions for it: `BrowserSession(cdp_port=)`, agent `--hook` / `--cdp-port`, `run_summary.json` per agent run (part of ISS-006), and checkout/buy-now added to the never-press list.

## Open items

The current, prioritised list is **`issues/README.md`**: 18 tickets, P0 = the MFA site's single-attempt mode and login hook. The notes below are background.


- **First real OpenRouter run (2026-09-29).** Key in `.env`; free tier, 50 requests a day; this key expires 2026-10-06. The run was on `tests/fixtures/test_page.html`:
  - served by `nvidia/nemotron-3-super-120b-a12b:free` (qwen3.8 was busy);
  - 6 requests, 171 s;
  - 11 of 12 fields filled (the file upload had no file), no submit, status done.

  Two requests were wasted: the model dropped the `q:` id prefix, and it re-observed a page it already had. Both are fixed in `agent.py` (prefix tolerated, and the first page is marked as already observed). The recording is `output/videos/agent_test_page*.mp4`, also copied to `C:\Users\DASLAPTOP\Videos\Scout showcase\Run 4 - …`. Next: compare the Inkling / Nemotron Ultra models, then try a Pathpoint run with the agent. A full quote will likely hit the 50-a-day limit.
- **Visual detection still misses:** icon-only buttons with no text, tabs cut off at the screen edge, some illustration icons. The benchmark doesn't pass `<img>` boxes for screens captured before 2026-09-29, although live use does.
- **Scroll-panel pages** have no visual pass yet (viewport-based detection is planned).
- **Presentation and docs outside this repo:** the deck (`/home/daslaptop/OCR/presentation/Scout_Framework.pptx`) still says OCR is the only visual fallback, with no OpenCV. The long-form `SCOUT_FRAMEWORK_DOCUMENTATION.md` in the old directory uses the old flat paths.
- **Repo housekeeping:** no git repo yet. `pyproject.toml` exists, but `pip install -e .` hasn't been tried. There is no venv in this repo.
- **Pie drafts:** extra drafts were created on the live Pie dashboard on 2026-09-27 (see the rule in CLAUDE.md). They can't be deleted from our side.

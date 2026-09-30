# CLAUDE.md

Guidance for Claude Code in this repository. Project history, current state and open items are in MEMORY.md, loaded here:

@MEMORY.md

## What this is

**Scout** is a framework that lets any AI agent or program read and complete web forms:
- DOM discovery via Playwright + in-page JS;
- a visual fallback, OCR + OpenCV shape detection, for controls the page's code doesn't reveal;
- live browser tools an agent drives one call at a time;
- an OpenRouter LLM driver.

`apps/insurance/` is an application built on top: insurance quote automation. It is an example user of the framework, not part of it. Keep the framework (`scout/`) free of anything insurance- or site-specific.

README.md is the user-facing usage guide. Keep it in sync when commands, options or layout change.

## Layout (see README §1 for the full tree)

| Path | Contents |
|---|---|
| `scout/page/` | Page Scout: `page_scout.py` (entry), probe, classify, llm_view, imaging, `js/` |
| `scout/vision/` | `ocr.py` (RapidOCR PP-OCRv5), `visual_detect.py` (OpenCV + OCR), `bench.py` |
| `scout/tools/` | `browser_tools.py` (`BrowserSession`), `session_server.py`, `agent_cli.py` |
| `scout/llm/` | `openrouter.py` (client), `agent.py` (agent loop) |
| `scout/paths.py` | All config and output locations. Never hard-code paths elsewhere. |
| `scout/usage.py` | Token + cost ledger. Every LLM call must go through it: `openrouter.chat(..., source=, run=)` records automatically; any new provider call must call `usage.record(...)`. |
| `scout/__main__.py` | `python -m scout <command>` dispatcher |
| `apps/insurance/` | recipe_runner, answerer, facts, form_check, branch_explorer, question_set, `recipes/`, `fact_library/`, `form_maps/` |
| `tests/` | `fixtures/*.html`, `test_visual_fixtures.py` |
| `benchmarks/visual/web/` | 17 benchmark screens + DOM answer keys + cached OCR |
| `output/` | Everything runs write (git-ignored) |

## Issues

Open work is tracked as tickets in `issues/`, with one file per ticket and the index in `issues/README.md`. Start from the lowest P number. When a ticket is fixed, set **Status: done**, add a line on what changed, and update the index. New problems found while working become new tickets.

## Commands

Run from the repo root. There is no venv in this repo yet: create one (README §2), or use the original project's `/home/daslaptop/OCR/.venv/bin/python`.

```bash
python -m scout                                     # list commands
python -m scout page <url> [--scout-only] [--visual] [--headed]
python -m scout session [--headed] [--port N]       # then: python -m scout call observe|fill|click|errors|shutdown (SCOUT_PORT=N)
python -m scout agent <url> --task "..." [--facts f.json] [--model a,b] [--allow-submit]
python -m scout openrouter models|key|ping
python -m scout detect <image.png>
python -m scout bench score [--details]
python -m scout usage [--by run|model|day|source] [--last N] [--account]   # tokens + cost of every LLM call
python -m scout call eval_js "() => ..."           # dev: run JS in the session's page (inspect a widget's DOM)
python -m apps.insurance.recipe_runner recipes/pathpoint_gl.json facts --business morning_fork [--headed] [--ai-fallback openrouter]
python -m apps.insurance.facts check|show <id>|export <id>
```

## Checks after changing code

- **Any change:** `python -m compileall -q scout apps`
- **`scout/vision/`:** `python -m tests.test_visual_fixtures` must print three `ok` lines. Also run `python -m scout bench score` and compare with the numbers in MEMORY.md; no regressions without saying so.
- **`scout/page/` or `scout/tools/`:** `python -m scout page tests/fixtures/test_page.html --scout-only` should find 35 elements with 5 skipped. Also drive a fixture through `python -m scout session` + `python -m scout call ...`.
- **`scout/llm/`:** test the loop with a scripted fake `openrouter.chat` (monkeypatch) before spending real requests. The free tier allows 50 requests a day.
- **`apps/insurance/`:** a Pathpoint run (demo site, unlimited) is the end-to-end test.

## Conventions

- Imports are absolute from the repo root: `from scout.vision import ocr`, `from scout.page import page_scout as scout_mod`, `from apps.insurance import facts as fact_lib`. Modules are run with `python -m`, never as file paths.
- The framework must not import from `apps/`. Apps pass data in (for example the agent's `--facts` JSON).
- Match the surrounding style: short docstrings that say what and why, comments at the same density, no new dependencies without a reason.
- Visual detection: every new heuristic is justified by the benchmark (`bench score --details`) and must not break the fixtures.
- Secrets are read from `config/credentials.json` (via `fill_secret`, by key) and API keys from `.env`. They are never printed, logged, sent to a model or committed.

## Standing rules from the user

- **Pie Insurance (partner.pieinsurance.com) is a live portal.** Do exactly the runs asked for. If one fails, stop and report; ask before any rerun or debugging there. Each run past Business Info creates a draft that can't be deleted. Debug with fixtures, Pathpoint or saved logs instead.
- **Pathpoint (demo.pathpoint.dev) is a demo site.** Unlimited runs are fine.
- **Missing facts:** a quote-form question the facts don't cover gets "No" where No is an option; otherwise skip it if it's optional. Log every defaulted answer.
- **Docs** are written as local `.md` files in the repo (not artifacts or shared docs) unless asked otherwise.
- Never press a final Submit / Bind / Pay without `--allow-submit` or an explicit request.
- Nothing is committed or pushed without being asked. The user will push this repo to GitHub, so keep it free of run output, personal data and one-off scripts.

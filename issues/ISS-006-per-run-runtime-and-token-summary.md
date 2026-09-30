# ISS-006: Per-run runtime and token summary

- **Status:** open
- **Priority:** P1
- **Area:** apps/insurance/recipe_runner.py, apps/insurance/autopilot.py, scout/usage.py
- **Found:** 2026-09-30, user request

## Problem
The user wants runtime and token usage logged for every run. The agent already reports seconds, calls, tokens and cost. The recipe runner doesn't total its LLM usage (AI fallback) per run, and the autopilot doesn't sum explore + write + replay.

## Evidence
The user asked during the repair test.

## Proposed fix
Give every run a run id. Record start/end/duration and summed tokens and cost (from the usage ledger by run id) in result.json and in a one-line summary. The autopilot writes a summary.json with per-step and total runtime and tokens. `python -m scout usage --by run` shows them.

## Done when
Each recipe run, agent run and autopilot run ends with `runtime Xs · N LLM calls · T tokens · $C`, and result.json holds the same.

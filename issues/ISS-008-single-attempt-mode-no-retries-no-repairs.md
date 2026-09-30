# ISS-008: Single-attempt mode (no retries, no repairs)

- **Status:** open
- **Priority:** P0
- **Area:** apps/insurance/recipe_runner.py (resume/max_attempts), apps/insurance/autopilot.py
- **Found:** 2026-09-30, user plan for the MFA site

## Problem
The next site run must be exactly one attempt, pass or fail. The runner retries on failure (resume / max_attempts, e.g. `failure: timeout -> retry`) and the autopilot re-explores. On live portals every attempt can create a draft (see the Pie rule).

## Evidence
rb2_explored.log: `failure: other -> ai_fallback`, `failure: timeout -> retry`.

## Proposed fix
Add `--once` to the runner and autopilot, and `--max-turns` stays as the agent's cap: no retry, no resume, no repair. Print clearly that it was a single attempt.

## Done when
`--once` runs make exactly one attempt; the logs show no retry lines.

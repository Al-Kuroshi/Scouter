# ISS-015: No automated tests for writer/runner

- **Status:** open
- **Priority:** P2
- **Area:** tests/
- **Found:** 2026-09-30

## Problem
The recipe writer and runner are only tested by live Pathpoint runs, which are slow and need the site.

## Evidence
tests/ only has the visual fixtures test.

## Proposed fix
Keep a few session logs as fixtures (tests/sessions/...). Unit-test the writer against expected rules (e.g. `yesno(alcohol_sale_pct > 50)`, the tables) and the matching helpers (match_score, same, composite).

## Done when
`python -m pytest tests` covers the writer and matching in under a minute, offline.

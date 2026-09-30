# ISS-004: Code + description rows: click the description, not the code link

- **Status:** open
- **Priority:** P1
- **Area:** apps/insurance/recipe_runner.py (answer_cards fallback)
- **Found:** 2026-09-30, fallback test (riverbend-only recipe replayed for morning_fork)

## Problem
Card fallback matched the fact value "16910" to a button and clicked it, but that button is the code link beside the option. The selectable option is the long description in the same row, so the class didn't register ("Class of Business 0/1").

## Evidence
output/fallback_mf.log: `✓ card '16910'`, then stall on /classOfBusiness.

## Proposed fix
When the exact match is a short code-like label, click the option label in the same row or group instead (the neighbouring long label). Check that the page registered the choice (progress counter or selected state) before moving on.

## Done when
The riverbend-only recipe replays morning_fork past the class page with no new exploration.

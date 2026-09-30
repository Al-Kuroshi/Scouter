# ISS-001: Recipe writer learns exploratory clicks as card picks

- **Status:** open
- **Priority:** P1
- **Area:** apps/insurance/recipe_writer.py (read, card_for)
- **Found:** 2026-09-30, autopilot repair run for morning_fork

## Problem
On the class page the LLM clicked the sidebar link "Class of Business 0/1", then the code link "16910" twice, and only then the real option. The writer treated every click as a pick, saw different picks, and dropped the class card. The replay then stalled on /classOfBusiness.

## Evidence
output/sessions/20260930-005516_blank/actions.jsonl (the class page clicks); output/autopilot/pathpoint_explored/20260930-005047_morning_fork/replay_2.log: `no progress on .../classOfBusiness`.

## Proposed fix
Per run and page, only the **last** option clicked before the page advanced counts as the choice. Earlier clicks on that page are exploration.

## Done when
A recipe written from the morning_fork exploration has a class card with 16910 → the long label, and replays past /classOfBusiness.

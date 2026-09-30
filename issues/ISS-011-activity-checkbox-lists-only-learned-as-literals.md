# ISS-011: Activity checkbox lists only learned as literals

- **Status:** open
- **Priority:** P2
- **Area:** apps/insurance/recipe_writer.py
- **Found:** 2026-09-30

## Problem
"None of the above" and the activity checkboxes (BBQ pits, live entertainment, ...) become literal True/False. The hand recipe maps each to `ACTIVITY in premises_activities`. A business with activities would be answered wrongly. The runner now defaults to ticking None of the above when nothing is ticked, which is safe but not fact-driven.

## Evidence
pathpoint_auto.json rules for `^none of the above$` (values True...).

## Proposed fix
For a checkbox whose label matches an item of a list fact (by tokens), generate `'<item>' in <list_fact>`. Explore at least one business with activities.

## Done when
A business with premises_activities ticks the right boxes from a generated recipe.

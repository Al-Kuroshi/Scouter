# ISS-002: Back-navigation and corrections learned as forward buttons

- **Status:** open
- **Priority:** P1
- **Area:** apps/insurance/recipe_writer.py (read, write: advance / advance_by_page)
- **Found:** 2026-09-30, same run

## Problem
The LLM went back from Review to fix a page ("Edit", "Class of Business 0/1") and opened its draft from the dashboard. Those clicks navigated, so they were learned as advances: `advance_by_page['/review'] = class of business 0/1|edit`, and the global advance included a draft title ("... draft 3 minutes ago ...").

## Evidence
The flow_loop line in replay_2.log (see ISS-001).

## Proposed fix
Learn an advance only when the click leads to a page **not visited before** in that run. Clicks that return to a visited page are corrections and are not learned.

## Done when
The recipe from that run has only Enter/Next/Start submission (and Review where it moves forward) as advances.

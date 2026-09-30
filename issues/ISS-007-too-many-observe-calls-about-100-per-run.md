# ISS-007: Too many observe calls (about 100 per run)

- **Status:** open
- **Priority:** P2
- **Area:** scout/tools/browser_tools.py, apps/insurance/recipe_runner.py
- **Found:** 2026-09-30, user question

## Problem
A Pathpoint recipe run made 104 observes for 38 fills and 15 clicks, each with a full-page screenshot, 1–3 s each. Sources: every fill re-observes, the runner re-reads the same page for questions / cards / none-of-the-above / form map / pop-ups / Next, and waits poll with observe.

## Evidence
output/sessions/20260929-223406_blank: 104 observes, 105 screenshots, 6.5 min.

## Proposed fix
Cache the observation until something acts on the page (fill/click/navigation) and reuse it for the runner's successive checks. Poll with a cheap state hash instead of full observe while waiting. Save a screenshot only when the page's fingerprint changed.

## Done when
The same run makes under 40 observes, is at least 30% faster, and has no identical screenshots in a row.

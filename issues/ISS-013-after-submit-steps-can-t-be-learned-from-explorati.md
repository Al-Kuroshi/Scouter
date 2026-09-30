# ISS-013: After-submit steps can't be learned from explorations

- **Status:** open
- **Priority:** P3
- **Area:** apps/insurance/recipe_writer.py
- **Found:** 2026-09-30

## Problem
Explorations stop before Submit, so generated recipes end at the held-back Submit: no wait for the quote and no quote extraction. With --allow-submit a generated recipe would submit and then stop.

## Evidence
Generated recipes have no extract_quote step.

## Proposed fix
Add a generic post-submit step: wait for a result-like heading (quote|declined|referred|confirmation), then save the page text and screenshot. Learn quote extraction only from runs that did submit.

## Done when
A generated recipe run with --allow-submit on Pathpoint records the result page.

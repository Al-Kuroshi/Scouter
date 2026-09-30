# ISS-005: A search/filter box is reported as answered

- **Status:** open
- **Priority:** P2
- **Area:** scout/tools/browser_tools.py (fill, _value_matches)
- **Found:** 2026-09-30

## Problem
"What type of restaurant is your applicant? Select all that apply" accepts typed "16910" and read-back says ok, but typing only filters the list; nothing is selected. This is the same class of misreport as the old state-box bug, and it misleads both the LLM and the runner.

## Evidence
replay_2.log: `✓ 'What type of restaurant ...' = '16910'`, page still 0/1.

## Proposed fix
Detect filter-style inputs (typing changes a list below; the value isn't a selection) and report ok only when a selection changed. Otherwise ok=false with the filtered options.

## Done when
fill on that field reports ok only after an option is really selected.

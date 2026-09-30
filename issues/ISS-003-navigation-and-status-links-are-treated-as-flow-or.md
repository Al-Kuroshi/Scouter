# ISS-003: Navigation and status links are treated as flow or options

- **Status:** open
- **Priority:** P1
- **Area:** apps/insurance/recipe_writer.py, scout/tools/browser_tools.py (action kinds)
- **Found:** 2026-09-30

## Problem
Sidebar progress links ("Eligibility 16/18"), "Edit", "Share Feedback" and dashboard draft rows ("... 3 minutes ago") get learned as advances or cards.

## Evidence
ISS-001/002 evidence; stall reports list them as buttons.

## Proposed fix
Classify action labels that carry progress counters (`\d+/\d+`), relative times ("minutes ago"), or sit in nav/aside landmarks as navigation. The writer never learns them. The discover.js landmark info can help.

## Done when
No nav-like label appears in any generated advance, dismiss or card.

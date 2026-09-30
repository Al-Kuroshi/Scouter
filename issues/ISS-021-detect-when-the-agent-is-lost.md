# ISS-021: Detect when the agent is lost (and tell blocked from lost)

- **Status:** open
- **Priority:** P1
- **Area:** scout/llm/agent.py (watchdog), scout/tools/browser_tools.py (fingerprints)
- **Found:** 2026-09-30, discussion after the Thimble run

## Problem
Runs burn turns when the agent is lost (the Thimble run: 24 turns with no progress) and only stop at --max-turns.

## Signals
- Progress: no new answers or new pages for K turns; page fingerprint unchanged; the site's own counters ("Step 2 of 3", "16/18") unchanged.
- Loops: the same action and arguments repeated; cycling between 2–3 pages.
- Behaviour: goto to URLs not linked from any page seen (guessing); repeated tool errors (blocked, timeout, 404, redirect back); pages unrelated to the task.
- Budget: turns per completed page above about 10.
- Kinds: blocked (our guard or tool: tell the operator), lost (guide or backtrack), dead end (the site says no: stop with the reason).

## Proposed fix
A watchdog that scores those signals each turn. When triggered it sends a short reminder (what was tried, the page's unused entry points), escalates (look, a stronger model, re-plan, backtrack to the last page with progress), or stops early with the category and reason. A Page Scout map of entry points helps the model avoid guessing.

## Done when
A replay of the Thimble run's log is flagged "blocked by guard" by turn 25, and a test site with a dead-end page stops as "dead end" instead of hitting the turn cap.

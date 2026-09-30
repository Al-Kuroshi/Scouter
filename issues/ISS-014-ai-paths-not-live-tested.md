# ISS-014: AI paths not live-tested

- **Status:** open
- **Priority:** P2
- **Area:** apps/insurance/recipe_writer.py (--ai), recipe_runner --ai-fallback openrouter
- **Found:** 2026-09-30

## Problem
The recipe writer's `--ai openrouter` and the runner's AI fallback have only been exercised in the error path (an empty reply, now retried). No successful live AI rule yet.

## Evidence
Replays show ai=0.

## Proposed fix
Run the writer with --ai on the riverbend exploration (3–6 calls), and a replay with a deliberately removed rule.

## Done when
At least one AI-written rule is validated and saved, and shows up in the usage log.

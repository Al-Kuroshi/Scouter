# ISS-010: Recipe rules match the exact full question text (brittle)

- **Status:** open
- **Priority:** P2
- **Area:** apps/insurance/recipe_writer.py (rule match), recipe_runner.rule_for
- **Found:** 2026-09-30

## Problem
Generated rules use `^<whole question>$` so sub-fields that share a prefix don't collide. A small wording change on the site (punctuation, an added word) makes the rule miss; the question then falls to defaults or AI.

## Evidence
Hand-written recipes use short keyword regexes; generated ones don't.

## Proposed fix
Keep the exact match, and add a fuzzy fallback in the runner: when no rule matches, use the rule whose question is very similar (token overlap ≥ 0.9 and the same kind) and log it as `fuzzy`.

## Done when
Changing a question's punctuation in a test page still answers it via its rule.

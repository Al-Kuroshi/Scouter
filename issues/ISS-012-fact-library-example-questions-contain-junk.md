# ISS-012: Fact library example_questions contain junk

- **Status:** open
- **Priority:** P3
- **Area:** apps/insurance/fact_library/schema.json, question_set.py
- **Found:** 2026-09-30

## Problem
business_category lists "None of the above" as an example question; generic phrases like that mislead matching. The writer now ignores generic phrases, but the data is still wrong.

## Evidence
schema.json business_category.example_questions.

## Proposed fix
Clean the schema and make question_set.py skip generic phrases when collecting examples.

## Done when
No example_question in schema.json matches the writer's GENERIC pattern.

# ISS-017: Repo housekeeping: git, venv, install

- **Status:** open
- **Priority:** P2
- **Area:** repo root
- **Found:** 2026-09-29

## Problem
No git repo yet; no venv in the repo (commands use /home/daslaptop/OCR/.venv); `pip install -e .` untested. The OpenRouter key in .env expires 2026-10-06.

## Evidence
CLAUDE.md, MEMORY.md.

## Proposed fix
git init (the user pushes), create .venv from requirements.txt, test pip install -e ., replace the key before it expires.

## Done when
Fresh clone → venv → `python -m tests.test_visual_fixtures` passes.

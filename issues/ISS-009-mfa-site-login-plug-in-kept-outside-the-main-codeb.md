# ISS-009: MFA site: login plug-in kept outside the main codebase

- **Status:** open
- **Priority:** P0
- **Area:** new: sites/<site>/ (git-ignored if sensitive)
- **Found:** 2026-09-30, user plan

## Problem
The user will share an MFA script for another site. It must stay separate from scout/ and apps/, be used only for login, and the run must be recorded (video + captions) and done once (ISS-008).

## Evidence
User messages 2026-09-30.

## Proposed fix
Add a small login-hook interface: `--login-hook sites/<site>/login.py` exposing `async def login(page, creds)`. The agent and runner call it instead of their own login steps. Record with `--video/--narrator` and copy to the Windows Videos/Scout showcase folder.

## Done when
One recorded single-attempt run on the MFA site with the hook; no hook code under scout/ or apps/.

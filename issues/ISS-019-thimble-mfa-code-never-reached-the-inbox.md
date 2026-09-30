# ISS-019: Thimble MFA: the fresh code never reached the inbox (the stale code was rejected)

- **Status:** done (2026-09-30)
- **Priority:** P0
- **Area:** sites/thimble (MFA helper + Aiden backend mfa_inbox), not the framework
- **Found:** 2026-09-30, the single recorded Thimble run (session 20260930-015155_blank)

## Problem
Login reached Auth0's code screen. The helper switched the SMS challenge to email and got **1** code from the inbox (carrierId `thimble`), filled it and pressed Continue. Thimble answered **"The code you entered is invalid"**. The code emailed for this login never arrived in the inbox: 124 fetches over 5 minutes returned nothing new. So the one code was most likely an old one left in the queue.

## Evidence
- output/sessions/20260930-015155_blank/mfa_bridge.log: `codesReceived=1 fillAttempts=1/3 steeredToEmail=true dispatch=code-screen stalesDrained=0`
- interactions/step011_observe.png: "The code you entered is invalid"
- Recording: Videos/Scout showcase/Run 6 - Thimble broker portal, MFA login.

## Proposed fix (to check with whoever runs the backend)
- Confirm that email codes for iffiw@aidenrisk.com are forwarded into mfa_inbox under carrierId `thimble` (or find the right id).
- Drain the queue **before** asking Thimble for a code, so a leftover code can't be used. Or ignore codes received before the login started (needs a timestamp from the backend).
- Only then run again (single attempt, recorded).

## Done when
A Thimble login clears MFA with a code emailed for that login.

## Resolution
The next login (session 20260930-020105_blank) cleared MFA on its first code. The first failure was an old code left in the queue, and Thimble's limit is about 10 codes a day (roadrunner docs/engineering/APPETITE_OVERLAPS.md). The bridge now presses Resend between rounds, and run_thimble.sh retries the login from scratch (login may be retried; the form run is one attempt). Thimble notes from roadrunner's manifest: headed browser required, a saved profile plus "Remember this device", timezone America/Los_Angeles, a 1500x950 window, and the quote wizard is an iframe (brokerapp.thimble.com/step-*).

# ISS-020: The never-press guard blocks "Quote or Bind" (the entry to a new quote)

- **Status:** open
- **Priority:** P0
- **Area:** scout/llm/agent.py (FINAL_SUBMIT)
- **Found:** 2026-09-30, Thimble run 20260930-020105_blank

## Problem
The guard refuses any click whose label contains submit/bind/purchase/buy/pay/checkout. Thimble's way into a new quote is **"Quote or Bind →"**, so the agent couldn't start. It then spent 24 turns guessing URLs and opening existing quotes until the operator stopped it.

## Evidence
llm_agent.jsonl turns 21–44; recording: Videos/Scout showcase/Run 7.

## Proposed fix
Treat a label as final only when a purchase verb *leads* it (optionally after complete/confirm/place): `^(complete |confirm |place )?(submit|bind|purchase|buy|pay|checkout|check out)\b`, or when the label is just that verb plus a noun ("Bind policy", "Pay now"). Also return a clearer message: say it's a guard, and that the operator can allow it.

## Done when
"Quote or Bind" is clickable, and "Bind policy", "Purchase", "Pay now", "Checkout" and "Complete purchase" are still refused (unit test).

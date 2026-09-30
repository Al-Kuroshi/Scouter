# ISS-016: Visual detection: remaining misses

- **Status:** open
- **Priority:** P3
- **Area:** scout/vision/visual_detect.py
- **Found:** 2026-09-29

## Problem
Icon-only buttons without text, tabs clipped at the screen edge, icons inside illustrations. Scroll-panel pages get no visual pass (stitched images don't map to clicks). The benchmark doesn't pass <img> boxes for screens captured before 2026-09-29.

## Evidence
`python -m scout bench score --details` (web set: 95.3 / 92.1 / 95.0 / 87.5).

## Proposed fix
Icon buttons via icon-shape heuristics plus OCR-empty clickable areas; viewport-based detection for scroll panels; recapture the benchmark with images.

## Done when
Web recall ≥ 97% with precision ≥ 92%.

# Scout: interaction crawler POC

Opens one web page, finds every interactable element on it using generic browser signals (no site-specific rules), then interacts with each element one at a time. Each interaction gets a before screenshot, an after screenshot and a classified record in `page.json`. The design is in `../INTERACTION_CRAWLER_DESIGN.md`.

## Setup (once)

```bash
cd ~/OCR
source .venv/bin/activate
pip install -r scout/requirements.txt
playwright install chromium
sudo .venv/bin/playwright install-deps chromium   # system libraries (libnss3 etc.), needs your password
```

## Run it

```bash
python scout/scout.py https://books.toscrape.com                  # full run: discover + interact
python scout/scout.py https://en.wikipedia.org/wiki/Web_crawler --scout-only   # discover only, nothing clicked
python scout/scout.py scout/fixtures/test_page.html               # local test page with every hard case
python scout/scout.py example.com --max-elements 20 --headed      # watch it work, first 20 elements
```

Each run writes `scout/runs/<timestamp>_<host>/`. Open `report.html` in a browser to see every element, its action, its outcome and the before/after images.

```text
runs/20260923-010213_books.toscrape.com/
  page.json                 # everything below, as data
  report.html               # visual browser of the run
  full_page.png             # baseline full-page screenshot
  full_page_annotated.png   # same, with a numbered box on every element found
  interactions/
    e014_crop.png                       # the element itself
    e014_i1_click_before.png            # viewport before
    e014_i1_click_before_marked.png     # viewport before, element outlined
    e014_i1_click_after.png             # viewport after
    e014_i1_click_destination.png       # full page it navigated to (navigation only)
```

## Useful options

| Option | Default | What it does |
| --- | --- | --- |
| `--scout-only` | off | Discover and classify only. Fast and changes nothing on the site |
| `--max-elements N` | 150 | Interact with the first N elements in page order; the rest are still recorded |
| `--max-minutes M` | 20 | Time budget for the whole run |
| `--headed` | off | Show the browser window (needs WSLg under WSL) |
| `--select-options N` | 3 | Options tried per `<select>` |
| `--allow-submit` | off | Also press submit buttons of POST forms |
| `--allow-destructive` | off | Also click delete / buy / logout-style controls |
| `--settle-ms`, `--delay-ms` | 1500, 300 | Wait after each action, pause between actions |

`python scout/scout.py --help` lists the rest.

## How it finds interactables

`js/discover.js` walks the whole DOM, including open shadow roots and same-origin iframes, and keeps any visible element that shows one of these signals. Every element's `detected_by` field lists the signals it matched.

| Signal | Example `detected_by` |
| --- | --- |
| Native control (`a[href]`, `button`, `input`, `select`, `textarea`, `summary`) | `native` |
| ARIA role | `aria:tab` |
| JS event listener, recorded by `js/listeners.js` before page scripts run | `listener:click` |
| React / Vue handler props | `react:onClick`, `vue:onClick` |
| Own `cursor: pointer`, not inherited | `cursor` |
| `tabindex >= 0`, `contenteditable` | `tabindex`, `contenteditable` |
| Label for a visually hidden control (custom checkboxes) | `label-for-hidden-control` |

**Scroll panels.** Many web apps keep the window fixed and scroll an inner panel instead, for example `<main id="main-scroll-container">`. When the window can't scroll, `js/scroller.js` finds the largest scrollable panel. The scout then does three things:

- scrolls the panel to load lazy content
- discovers elements one screen at a time down the panel and merges the results
- stitches `full_page.png` from the scrolled panel

Element `bbox` values are in this "unrolled" full-page space, and `in_scroll_panel` marks elements that move with the panel. `page.json` records the panel under `scroll_panel`.

Several filters remove nested duplicates: a pointer `<span>` inside a button, a wrapper `<div>` around a link, and delegation containers that hold many controls.

## Outcomes

`navigation`, `new_tab`, `download`, `dialog`, `modal_open`, `expand_collapse`, `in_page_anchor`, `selection_change`, `value_change`, `dom_change`, `visual_change`, `no_change`, `error`, `stale`.

After each interaction the page is reset to its baseline. The scout tries go back, Escape or a blur first, then checks the DOM fingerprint and reloads if the page still differs. `reset_method` records which one worked. Elements that only appear after an interaction, such as menu items, modal contents or a hidden tab's panel, are recorded with `revealed_by` set to the element that revealed them. They are not interacted with in the POC.

## Differences from the design doc

- **Signals.** Any signal keeps an element; the two-weak-signals rule was dropped. The hover-style signal is not implemented.
- **Extra types and outcomes.** Added `clickable` (a generic listener or pointer element), `focusable`, `option`, `color_input`, plus the `selection_change`, `in_page_anchor` and `stale` outcomes.
- **Text inputs.** These get one `type` action; there are no separate focus or clear steps.
- **Crops.** Element crops are cut from the baseline full-page screenshot, not taken per element.

## Known limits

- One page, one action deep, no recursion. `destination_url` is recorded so recursion can be added later.
- Pages that change on their own (carousels, ads, timers) are detected (`page_dynamic`), but they make `dom_change` and `visual_change` less reliable.
- Closed shadow roots and cross-origin iframes are not scanned. They are listed under `frames`.
- A style-only change, such as a button changing colour, is detected as `visual_change` but isn't reset.
- Only run it against sites you're allowed to automate.

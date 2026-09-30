# Interaction Crawler — POC Design

Sep 23, 2026

## Goal and scope

The POC is a **general-purpose scout**: give it any URL and it finds every interactable element on that page, with no site-specific code or config. It captures the whole page, then works through each element one at a time, taking a screenshot before and after each interaction and recording what the element is and what the interaction did. Everything is saved to a single `page.json` plus images. There is no recursion: when an interaction leads to another page, the scout records where it went, captures what it landed on, and comes back.

The output is a replayable, classified map of one page's interactions. Each record ties an element (type, label, selector, bounding box) to an interaction (click, type, select, and so on), its outcome (DOM change, new page, modal, nothing), and the before and after images.

**In scope for the POC**

- A single URL, passed on the command line.
- Native HTML controls and ARIA widgets: links, buttons, text inputs, textareas, selects, checkboxes, radios, toggles, tabs, accordions, menus and file inputs. File inputs are recorded but not used.
- A full-page screenshot, before and after viewport screenshots per interaction, and a cropped image of each element.
- Rule-based classification from the DOM and ARIA.

**Out of scope for the POC**

- **Recursion.** The POC does not crawl sub-pages. Navigation outcomes record the destination URL and a screenshot, and nothing more.
- The visual and OCR fallback (`box_detector`, `ocr_processor`). That comes after the POC.
- Logging in, CAPTCHAs, payments, and form submissions with real-world side effects. These are recorded and skipped.
- Multi-step flows: each interaction is one action from a reset state.
- Cross-origin iframes.

## What we reuse from the OCR directory

Little of the existing code is needed for the POC: the browser setup and scroll logic carry over, and the OpenCV and OCR modules wait until later. The table maps each current piece to its role in the crawler.

| Current piece | Reuse in the POC | Change needed |
| --- | --- | --- |
| `screenshotter.scroll_page` | Trigger lazy loading before discovery | Use `documentElement.scrollHeight`; accept an existing `page` |
| `screenshotter.take_overlapping_screenshots` | Full-page baseline capture | Replace with `page.screenshot(full_page=True)`; keep slices as a fallback |
| `run_screenshotter` browser setup | Browser and context setup | Make it headless and configurable |
| `ContentRectangleDetector` | Not in the POC; a later visual fallback | Fix the confidence normalisation when it's brought in |
| `ocr_processor` | Not in the POC; later, for image-only labels | Load the model once; swap the Donut CORD-v2 model |
| `pipeline.append_to_csv` | Not reused | JSON writer replaces it |
| `pipeline.main` | Pattern only | New `crawler.py` entry point: `python crawler.py --url <url> --out <dir>` |

In practice the POC reuses only the Playwright setup and scroll logic. The new code is element discovery, the interaction loop, state reset, change detection and the JSON writer.

## Architecture

One script drives one Playwright page through a fixed sequence: load → baseline → discover → classify, then a loop of interact → record → reset for each element.

```mermaid
flowchart LR
    L[Page loader<br/>load + settle + scroll] --> B[Baseline capture<br/>full-page PNG + DOM hash]
    B --> D[Element discovery<br/>DOM + ARIA + listeners]
    D --> C[Classifier<br/>object + interaction type]
    C --> I[Interaction runner<br/>before / act / after]
    I --> W[(page.json<br/>+ images)]
    I --> R[State reset<br/>go back / reload]
    R -->|next element| I
```

The runner resets the page between interactions, so each one starts from the same baseline. If an interaction navigates away, the POC captures the destination (URL, title, full-page screenshot) and then goes back. It never crawls the destination.

| Module | Responsibility |
| --- | --- |
| `crawler.py` | CLI entry point and orchestration |
| `page_loader.py` | `goto`, network-idle wait, scroll to trigger lazy loading, dismiss cookie banners |
| `discovery.py` | Enumerate candidate elements; compute stable selectors and bounding boxes |
| `classifier.py` | Map an element to an object type and allowed interactions |
| `interactor.py` | Perform an action; capture before and after; detect the outcome |
| `state.py` | Reset to baseline; fingerprint DOM and URL state |
| `recorder.py` | Write `page.json` and image files |

For a POC these could live in one file, `crawler.py`, and be split later.

## Page mapping algorithm

The POC maps one page. It goes through the elements sequentially, top to bottom and left to right, and returns to the same baseline after every interaction.

```python
def map_page(url, out_dir):
    load_and_settle(url)
    baseline = capture_baseline()            # full-page PNG, DOM hash, URL
    elements = classify(discover())          # ordered top-to-bottom, left-to-right
    for el in elements:
        if not allowed(el): record_skipped(el); continue
        for action in el.interactions:
            before = capture(el)
            result = perform(el, action)
            after  = capture(el, result)     # + destination full-page if navigated
            record(el, action, before, after, result)
            reset_to(baseline)               # go back or reload; verify DOM hash
    write_page_json(out_dir)
```

### Mapping one page, step by step

1. **Load and settle.** `goto(url, wait_until="networkidle")`, scroll to the bottom and back (reusing `scroll_page`), then dismiss any known cookie or consent overlay.
2. **Baseline.** Take a full-page screenshot, record the URL, save a normalised DOM hash (text plus the tag structure of visible nodes), and save the viewport size.
3. **Discover.** Collect candidate elements and freeze the list. Each gets an `element_id` (`e{nnn}`), a stable selector and a bounding box. See Element discovery.
4. **Interact.** For each element and each allowed action: scroll it into view, capture the before image, act, wait for the page to settle, capture the after image, and classify the outcome.
5. **Reset.** Return to the baseline before the next interaction (see below).
6. **Record.** Write `page.json`. A navigation outcome stores the destination URL, its title and a full-page screenshot of it in the record. The destination is not explored further.

### Resetting state between interactions

Each interaction must start from the same page state, or the before and after pairs become meaningless. The reset is chosen by what the interaction did:

| Outcome | Reset |
| --- | --- |
| Navigated to a new URL | `page.go_back()`; if the DOM hash doesn't match, `goto(baseline_url)` |
| Opened a modal, menu or popover | Press `Escape`, then check the DOM hash; reload if it still differs |
| Changed an input's value | Restore the original value, or reload |
| Opened a new tab or popup | Screenshot it, record its URL, then close it |
| No visible change | Nothing |

After every reset, re-locate the next element by its selector. If it can't be found, or its box moved by more than a threshold, mark it `stale` and continue. Reloading every time is the safe default when speed isn't the priority.

## Element discovery and classification

The POC discovers elements from the DOM and the accessibility tree, deduplicated by bounding-box IoU above 0.8. Those two sources find almost everything. A third, visual source (step 3) catches controls drawn on canvas or baked into images, and is left for after the POC.

1. **DOM query.** Collect `a[href], button, input, select, textarea, summary, label[for]`, elements with a `[role]`, `[contenteditable]`, `[tabindex]:not([tabindex="-1"])` or `[onclick]`, and elements whose computed `cursor: pointer` doesn't come from an ancestor.
2. **Accessibility tree.** `page.accessibility.snapshot()` gives the role and accessible name for each node, which is the most reliable source of the label.
3. **Visual fallback (after the POC).** Run `ContentRectangleDetector` on the baseline screenshot. A box that doesn't overlap any DOM candidate is sent to OCR and tested with `elementFromPoint` at its centre. It is kept only if that element is clickable.

Each candidate is kept only if it is visible (non-zero box, not `visibility:hidden`, opacity above 0), inside the page, and not disabled. Disabled elements are recorded but not used.

### Taxonomy

| Object type | Detected by | Interactions tried | Test value |
| --- | --- | --- | --- |
| `link` | `a[href]`, `role=link` | click | — |
| `button` | `button`, `input[type=button/submit/reset]`, `role=button` | click | — |
| `text_input` | `input` of type text, email, search, tel, url, number, password | focus, type, clear | by type, e.g. `test@example.com`, `12345` |
| `textarea` | `textarea`, `[contenteditable]` | focus, type | `Lorem ipsum test` |
| `select` | `select` | select each option (up to 10) | option values |
| `combobox` | `role=combobox/listbox` | open, pick the first option | — |
| `checkbox` | `input[type=checkbox]`, `role=checkbox/switch` | toggle | — |
| `radio` | `input[type=radio]`, `role=radio` | select | — |
| `date_input` | `input` of type date or datetime-local | fill | today's date |
| `range` | `input[type=range]`, `role=slider` | set min, mid, max | — |
| `file_input` | `input[type=file]` | record only | — |
| `tab` | `role=tab` | click | — |
| `disclosure` | `summary`, `[aria-expanded]` | click to expand | — |
| `menu_item` | `role=menuitem` | hover, click | — |
| `hover_target` | has a `:hover` style or tooltip, `[title]` | hover | — |
| `visual_only` | Visual fallback only (after the POC) | click at the box centre | — |

Each element also gets its **label** (accessible name, else visible text, else placeholder; OCR of the crop is added after the POC) and a **context**: the nearest landmark (`nav`, `header`, `main`, `form`, `footer`) and form id.

### Stable selectors

Selectors are tried in this order:

1. `data-testid` or `id`
2. Playwright's `get_by_role(role, name=label)`
3. A CSS path with `:nth-of-type`

All three are stored, so a later replay can fall back if one breaks.

### Generalising across sites

The scout never looks for a specific site's classes or IDs. It decides what is interactable from signals every browser exposes, and each element records which signals caught it, so misses and false positives can be traced.

**Signals, strongest first:**

| Signal | How it's read | Catches |
| --- | --- | --- |
| Native semantics | Tag and `type` (`a[href]`, `button`, `input`, `select`, `textarea`, `summary`) | Standard controls |
| ARIA role | `role` attribute plus the accessibility tree | Custom widgets built accessibly |
| JS event listeners | CDP `DOMDebugger.getEventListeners` on each node for `click`, `mousedown`, `pointerdown`, `keydown`, `change`, `input` | `<div onClick>` in React, Vue or Angular, which has no semantic markup |
| Pointer cursor | Computed `cursor: pointer` that is not inherited from an ancestor | Styled clickable divs and cards |
| Focusability | `tabindex >= 0`, `contenteditable` | Keyboard-reachable custom controls |
| Hover response | Hover the element and diff its computed style (colour, background, underline, shadow) | Cards and menu triggers with no other signal |

An element is kept when any strong signal fires (the first three), or when at least two weak signals fire (the last three). `detected_by` stores the list, for example `["listener:click", "cursor"]`.

**Reaching all of the page:**

- **Shadow DOM.** Walk open shadow roots recursively. Playwright's CSS engine pierces them, but the discovery script has to descend into them explicitly.
- **Same-origin iframes.** Run discovery in every frame from `page.frames`, and record `frame_url` on each element. Cross-origin iframes are listed but not entered.
- **Hidden-until-revealed controls.** After the first pass, open each `expand_collapse`, `menu` and `tab` outcome, re-run discovery in the revealed region, and add new elements marked `revealed_by: <element_id>`. This goes one level deep in the POC.
- **Lazy and infinite content.** Scroll until the height stops growing, with a cap of 10 scrolls, before discovery starts.
- **Overlays.** Before the baseline, close cookie and consent banners using generic text matches (`accept`, `agree`, `got it`, `close`, `×`) inside fixed-position elements. Record what was dismissed.

**Deduplicating nested hits.** A clickable card often contains a link, an image and a heading that all respond. Keep the innermost element that has a strong signal, and drop ancestors whose box contains it with more than 90% overlap, unless the ancestor has its own distinct listener.

**Measuring generality.** Run the scout on a fixed benchmark of about 10 diverse public pages: a news site, a docs site, a SPA dashboard demo, an e-commerce listing, a form-heavy page, a page using web components, and so on. Hand-label the interactables on each page and track recall and precision per signal. The benchmark, not any single site, decides when the scout is "general enough".

## Interaction execution and before/after capture

Every interaction produces three images and an outcome label. The images are the viewport before, the viewport after, and a crop of the element itself. The outcome label comes from comparing URL, DOM and pixels before and after.

### Capture per interaction

1. `el.scroll_into_view_if_needed()`, then wait 150 ms.
2. **Before:** a viewport screenshot and an element crop via `locator.screenshot()`. Also snapshot the URL, the DOM hash, the element's value or checked state, and the open pages in the context.
3. **Act:** run the Playwright call for the action (below). Also listen for `page`, `popup`, `dialog`, `download` and `framenavigated` events.
4. **Settle:** wait for `networkidle`, with a 5 s timeout, then wait 300 ms for animations.
5. **After:** a viewport screenshot. If the URL changed, also take a full-page screenshot of the new page. If a modal appeared, also take a crop of the modal.

| Action | Playwright call |
| --- | --- |
| click | `locator.click(timeout=5000)` |
| hover | `locator.hover()` |
| type | `locator.fill(value)` |
| clear | `locator.fill("")` |
| select | `locator.select_option(value)` |
| toggle / check | `locator.check()` or `locator.uncheck()` |
| set range | `locator.fill(str(v))`, or keyboard arrows |
| focus | `locator.focus()` |

### Outcome classification

Outcomes are checked in order, and the first match wins.

| Outcome | Rule |
| --- | --- |
| `navigation` | URL path or query changed, or `framenavigated` fired on the main frame |
| `new_tab` | A new page appeared in the context |
| `download` | A `download` event fired |
| `dialog` | A native `alert`, `confirm` or `prompt` fired. It is auto-dismissed and the message recorded |
| `modal_open` | A new visible node with `role=dialog`, `aria-modal` or a fixed overlay covering more than 30% of the viewport |
| `expand_collapse` | The element's `aria-expanded` flipped, or a descendant region's visibility changed |
| `value_change` | The element's value or checked state changed and nothing else did |
| `dom_change` | DOM hash changed, for example new content or validation messages |
| `visual_change` | DOM unchanged but the pixel diff is above 0.5% of the viewport (hover effects, CSS state) |
| `no_change` | None of the above |
| `error` | Timeout, detached element or exception; the message is recorded |

The pixel diff comes from OpenCV `absdiff` on the before and after viewport images, thresholded and then area-counted. The bounding box of the changed region is stored too, which shows where on screen the effect happened.

## Output layout and JSON schema

Each run writes one folder containing `page.json`, the full-page screenshot, and an `interactions/` folder of images. Nothing nests: navigation destinations are saved as images next to the interaction that reached them.

```text
runs/
  2026-09-23T14-05-00_example.com/
    page.json
    full_page.png
    interactions/
      e001_crop.png
      e001_i1_click_before.png
      e001_i1_click_after.png
      e001_i1_click_destination.png   # only when the click navigated
      e002_crop.png
      e002_i1_type_before.png
      ...
```

### page.json

```json
{
  "url": "https://example.com/",
  "final_url": "https://example.com/",
  "title": "Example Home",
  "captured_at": "2026-09-23T14:05:12Z",
  "viewport": {"width": 1280, "height": 800},
  "full_page_screenshot": "full_page.png",
  "dom_hash": "sha1:9f2c...",
  "summary": {"elements": 42, "interactions": 57, "skipped": 3, "errors": 1},
  "elements": [
    {
      "element_id": "e001",
      "object_type": "button",
      "label": "Search",
      "label_source": "aria",
      "detected_by": ["native", "aria", "listener:click"],
      "frame_url": null,
      "revealed_by": null,
      "role": "button",
      "tag": "button",
      "context": {"landmark": "header", "form_id": "search-form"},
      "selectors": {
        "test_id": null,
        "role": "role=button[name=\"Search\"]",
        "css": "header > form > button:nth-of-type(1)"
      },
      "bbox": {"x": 1040, "y": 22, "width": 96, "height": 36},
      "state": {"visible": true, "enabled": true},
      "crop": "interactions/e001_crop.png",
      "interactions": [
        {
          "interaction_id": "e001_i1",
          "action": "click",
          "input_value": null,
          "before": "interactions/e001_i1_click_before.png",
          "after": "interactions/e001_i1_click_after.png",
          "outcome": "navigation",
          "outcome_detail": {
            "destination_url": "https://example.com/search?q=",
            "destination_title": "Search results",
            "destination_screenshot": "interactions/e001_i1_click_destination.png",
            "changed_region": {"x": 0, "y": 0, "width": 1280, "height": 800},
            "pixel_diff_ratio": 0.84
          },
          "reset_method": "go_back",
          "duration_ms": 1830,
          "error": null
        }
      ]
    }
  ],
  "skipped": [
    {"element_id": "e014", "object_type": "button", "label": "Delete account", "reason": "destructive_keyword"}
  ]
}
```

`destination_url` is kept so that recursion can be added later: a future crawler would read these URLs as its queue.

## Guardrails

Clicking everything on a live site can buy things, send messages or delete data. The crawler therefore defaults to recording risky elements without using them, and it has hard caps on size and time.

| Risk | Default behaviour | Config |
| --- | --- | --- |
| Destructive or transactional buttons | Skip if the label or nearby text matches delete, remove, pay, buy, checkout, purchase, subscribe, unsubscribe, send, submit order, log out, cancel account | `deny_keywords`, `allow_keywords` |
| Form submission | Fill fields, but don't press submit buttons of forms with `method=post`; record them as `skipped: form_submit` | `allow_submit: false` |
| Links off the page | Click and screenshot the destination, then go back. Never interact with the destination | — |
| `mailto:`, `tel:`, `javascript:void` links | Record only | — |
| Downloads | Cancel the download; record the filename and MIME type | `save_downloads: false` |
| Large pages | Caps of 200 elements per page and 10 options per select | `max_elements`, `max_select_options` |
| Load on the target | 500 ms minimum between actions | `delay_ms` |
| Hangs | 5 s action timeout, 20 s page load timeout, 15 min per run | `timeouts` |

The crawler should run only against sites you own or have permission to test. Many sites prohibit automated interaction in their terms.

## Build plan

The POC takes four milestones. Each one ends with something runnable against a local test page before it's pointed at a real site.

| # | Milestone | Done when |
| --- | --- | --- |
| 0 | **Environment, fixture and benchmark.** Fix `requirements.txt` (UTF-8, drop `torch-vision`), install Playwright into `.venv`, `playwright install chromium`. Add `fixtures/test_page.html` with every taxonomy type, a modal, a tab set, an accordion, a listener-only `<div>`, a shadow-DOM button, a same-origin iframe and one outbound link. Pick and hand-label about 10 benchmark pages | The fixture opens headless; the benchmark labels exist |
| 1 | **Discover and classify.** All signals, shadow DOM, frames, nested dedup. Write `page.json` with elements only | Every fixture element is found with the right `object_type`; recall of at least 90% on the benchmark |
| 2 | **Interact and capture.** Before, after and crop images; outcome classification; one-level reveal pass | Every fixture element has the correct outcome |
| 3 | **State reset and guardrails.** Go back or reload with DOM-hash verification; skip lists; caps | 100% of interactions start from the baseline hash; the full scout completes on every benchmark page |

For the POC, OCR, the visual fallback and recursion all come after milestone 3.

## Open questions

- [ ] **Which pages form the benchmark?** The scout is general, so it needs about 10 diverse public pages we're allowed to automate, plus the local fixture.
- [ ] **What is the output for?** Training data for a UI agent, QA coverage, or a site map? This decides how exhaustive we make the option coverage.
- [ ] **One interaction deep, or chains?** The POC resets after every interaction. Should typing into a field and then clicking submit be captured as a two-step sequence?
- [ ] **Scout only, or scout and interact?** A discover-only mode (milestone 1 output) is fast and harmless on any site. Should it be the default, with interaction behind a flag?
- [ ] **Viewport.** Desktop 1280×800 only for the POC?

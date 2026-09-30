# Scout: Web Page Understanding Framework

*Documentation · 28 September 2026 · code in `/home/daslaptop/OCR/scout/`*

Scout is a framework that turns **any web page into structured information that software or an AI agent can act on**: what questions the page asks, what kind of answer each needs, what every button does. It also provides tools to **operate the page like a person** and check the result. OCR on screenshots is the fallback when the page itself doesn't say what something is.

It knows nothing about any particular site or industry. Insurance quoting (Pathpoint, Pie) is its first application. That application is documented separately (`FACT_LIBRARY_AND_QUESTION_SET.md`, `PROJECT_DOCUMENTATION.md`) and is **out of scope here**.

---

## Contents

1. [What it gives a consumer](#1-what-it-gives-a-consumer)
2. [Two ways to use it](#2-two-ways-to-use-it)
3. [Architecture](#3-architecture)
4. [Technology](#4-technology)
5. [How page understanding works](#5-how-page-understanding-works)
6. [How interaction works](#6-how-interaction-works)
7. [The visual fallback: OCR and OpenCV shapes](#7-the-visual-fallback-ocr-and-opencv-shapes)
8. [Output formats](#8-output-formats)
9. [Live tool API reference](#9-live-tool-api-reference)
10. [Page Scout reference (stand-alone)](#10-page-scout-reference-stand-alone)
11. [Safety and guardrails](#11-safety-and-guardrails)
12. [Performance](#12-performance)
13. [Where it has been used](#13-where-it-has-been-used)
14. [Limitations and probable solutions](#14-limitations-and-probable-solutions)
15. [Roadmap](#15-roadmap)
16. [Module index](#16-module-index)

---

## 1. What it gives a consumer

For any page, Scout answers the questions a program or AI agent needs answered before it can act:

| Question the consumer has | What Scout returns |
|---|---|
| What is on this page that I can interact with? | Every interactive element, including ones only detectable by their event listeners, inside shadow DOM, same-origin frames, scrolling panels, or revealed by hovering |
| What is each field *asking*? | The question text, found from labels, the text around the field, table column headers, or OCR |
| What kind of answer does it need? | Text, long text, date (with its format), Yes/No or multiple choice, dropdown, **search-as-you-type dropdown**, checkbox, slider, file upload, table cell |
| What are the options, and what is the current value? | Options list, current value, required flag, help text, error message |
| What does this button or link do? | Its label, and in probe mode its **observed behaviour**: navigates, opens a menu of N items, reveals fields, toggles, opens a new tab, downloads… |
| How do I refer to it reliably? | Stable ids (`q:legal-entity-type`, `a:next`), plus selectors (role, test id, CSS) |
| Did my action work? | Values read back after every answer, validation messages, what changed on the page |
| What does it look like? | A full-page screenshot with every element outlined and labelled by its id |

---

## 2. Two ways to use it

| | **Live Browser Tools** | **Page Scout** (stand-alone) |
|---|---|---|
| What it is | A browser session that stays open and is driven one call at a time | A command that maps one page completely and writes a report |
| Who uses it | AI agents, scripts, other software that need to **complete** a page | People or agents that need to **understand** a page before acting (or an audit of what a page does) |
| Interface | Python class (`BrowserSession`), or a local server + command-line client (`session_server.py`, `agent_cli.py`) | Command line (`scout.py <url>`) |
| Output | JSON returned per call (questions, actions, results) + a per-step log and screenshots | `page.json` (full data), `page.md` (text view for AI), annotated screenshot, HTML report, per-element images |
| Interacts with the page | Only when told to (`fill`, `click`) | Optionally tries every element (probe mode), then undoes what it changed |
| OCR fallback | Visual pass on request: `observe(visual=True)` (§7.2) | **On by default** |

### 2.1 Built-in LLM driver (OpenRouter)

Any agent can drive the Live Browser Tools. `llm_agent.py` is a ready-made one: a model from **OpenRouter** (free models work) reads each page through Scout and acts with Scout's tools.

```bash
export OPENROUTER_API_KEY=sk-or-...                    # https://openrouter.ai/keys
python scout/openrouter.py models                      # free models that support tool calling, today
python scout/openrouter.py ping                        # check the key and the model
python scout/llm_agent.py <url> --task "Fill in the form and stop before submitting" [--business morning_fork] [--headed] [--visual]
```

| Part | What it does |
|---|---|
| `openrouter.py` | Chat-completions client. Model fallbacks via `SCOUT_LLM_MODEL="a,b,c"` (default: `qwen/qwen3.8-27b:free`, then `nvidia/nemotron-3-super-120b-a12b:free`, then `google/gemma-4-31b-it:free`). Requests are spaced ≥ 3.2 s apart, and 429 / 5xx replies are retried with backoff. Only providers that support tools are used (`require_parameters`). |
| `llm_agent.py` | The agent loop. Tools: `observe`, `fill_many` (a whole page in one call), `fill_secret` (credential key only, so the model never sees passwords), `click`, `goto`, `errors`, `finish`. Every action returns the updated page view. Older page views are trimmed so small-context models cope. |
| Guardrails | A click on a final Submit / Bind / Purchase / Pay button is refused unless `--allow-submit` is given; the model is told to finish with `ready_to_submit` instead. Unknown yes/no questions are answered "No". `--max-turns` (default 25) caps the calls. |
| Log | `sessions/<run>/llm_agent.jsonl`: each turn's model, tool calls, results and token usage, plus the end status. |
| AI answerer | The recipe runner's fallback can use OpenRouter too: `recipe_runner.py … --ai-fallback openrouter`. It is also picked automatically when only `OPENROUTER_API_KEY` is set. Its rules are checked by the same validator as Claude's, so a weaker model's mistakes are rejected, not used. |

**Free-tier limits** (OpenRouter): 20 requests a minute; **50 requests a day** without credits, or 1,000 a day once the account has bought $10 of credits. The agent uses one request per turn: a short form takes about 3–6, and a full multi-page quote takes about 30–60. So a complete quote run on the free tier usually needs the $10 credit level, while the answerer fallback (a few calls per run) fits easily.

---

## 3. Architecture

```
                      CONSUMER  (AI agent · script · other software · a person)
                          │  JSON calls                     ▲  JSON results
                          ▼                                 │
        ┌──────────────────────────────────────────────────────────────────┐
        │  ACCESS LAYER                                                    │
        │  agent_cli.py (command line)  ⇄  session_server.py (local server) │
        │  or import BrowserSession directly in Python                     │
        └───────────────────────────────┬──────────────────────────────────┘
                                        ▼
        ┌──────────────────────────────────────────────────────────────────┐
        │  LIVE TOOLS  browser_tools.py  (BrowserSession)                  │
        │  goto · observe · fill · fill_secret · click · errors · text ·   │
        │  screenshot · set_timezone · is_selected · click_field           │
        │  groups elements into QUESTIONS and ACTIONS; fills like a person │
        └───────────────┬──────────────────────────────────┬───────────────┘
                        ▼                                  ▼
        ┌──────────────────────────────┐   ┌──────────────────────────────┐
        │  UNDERSTANDING               │   │  INTERACTION                 │
        │  scout.py   load · settle ·  │   │  probe.py   hover · click ·  │
        │    scroll · discover · stitch│   │    type · choose · undo ·    │
        │  js/discover.js  elements,   │   │    what appeared/changed     │
        │    labels, questions, grids  │   │  classify.py  element types, │
        │  js/listeners.js scroller.js │   │    skip rules (guardrails)   │
        │    state.js dismiss.js       │   │                              │
        └───────────────┬──────────────┘   └───────────────┬──────────────┘
                        ▼                                  ▼
        ┌──────────────────────────────────────────────────────────────────┐
        │  VISUAL LAYER                                                    │
        │  imaging.py  screenshots · crops · pixel diffs · annotated images│
        │  ocr.py      RapidOCR PP-OCRv5 (fallback labels and questions)   │
        │  llm_view.py page.md, a compact text view for AI                 │
        └───────────────────────────────┬──────────────────────────────────┘
                                        ▼
                     Chromium (Playwright) ⇄ any website
```

---

## 4. Technology

| Component | Technology | Version | Role |
|---|---|---|---|
| Browser control | Playwright for Python | 1.63.0 | Opens pages, runs scripts inside them, mouse and keyboard, screenshots, network events, video |
| Browser | Chromium | build 1243 | Headless shell for normal runs; full Chromium (WSLg) for visible or recorded runs |
| In-page analysis | JavaScript run inside the page | n/a | Element discovery, labels, questions, grids, fingerprints (`js/*.js`) |
| OCR | RapidOCR on ONNX Runtime | 3.9.2 / 1.30.0 | **PP-OCRv5 English, mobile models**, CPU only |
| Images | Pillow, NumPy | 12.3 / 2.5 | Crops, pixel diffs, stitching, annotation |
| Shape detection | OpenCV (`opencv-python`) | 5.0 | Rectangles and circles for the visual fallback (`visual_detect.py`) |
| Video | ffmpeg (Playwright build) | n/a | Recording conversion (optional) |
| Language | Python | 3.12 | Everything else |
| AI | **None inside the framework** | n/a | The framework is model-agnostic. It was driven by Claude in testing, but any agent or script can call it. |

Runs on WSL2 Linux; no admin rights needed. The two Chromium system libraries are loaded from `~/.cache/scout-libs`, and `scout.py` sets the library path itself.

---

## 5. How page understanding works

### 5.1 Loading and settling (`scout.py`)
1. **Before any page script runs**, install `js/listeners.js`. It records every element that gets click, mouse, key or pointer listeners through `addEventListener`.
2. **Open the page**, then wait for the network to go idle and the page fingerprint (`js/state.js`) to stop changing.
3. **Close cookie and consent overlays** (`js/dismiss.js`) and record what was closed.
4. **Scroll through the page** to trigger lazy loading.
5. **Detect scroll panels** (`js/scroller.js`). Some apps scroll an inner `<main>` rather than the window. In that case Scout scrolls the panel step by step, discovers each part, and stitches one tall screenshot, with coordinates adjusted to match.

### 5.2 Finding interactive elements (`js/discover.js`)
An element counts as interactive if any of these signals is present:

| Signal | Example |
|---|---|
| Native control | `<a href>`, `<button>`, `<input>`, `<select>`, `<textarea>`, `<details>` |
| ARIA role | `role=button / combobox / checkbox / radio / switch / tab / menuitem / option …` |
| Listener | click / mouse / pointer / key listeners from `listeners.js` |
| Framework handler | React (`__reactProps$…onClick`), Vue (`_vei`) |
| Behaviour hints | `cursor: pointer`, `tabindex`, `contenteditable` |
| Hidden control | A visible `<label>` for a hidden checkbox or radio (custom-styled controls) |

It searches the whole page, including **shadow DOM** and **same-origin frames**. Elements marked `data-scout-ignore` are skipped.

**Merging nested matches.** A clickable wrapper around a single text field becomes that field. A button drawn *inside* a text field (the clear "×", the password eye) is flagged `inside_field`. A container that merely holds many controls isn't an element itself.

### 5.3 Naming each element (labels)
The first match wins:
1. `aria-label`
2. `aria-labelledby`
3. `<label>`
4. the value on buttons
5. alt text
6. visible text
7. image alt
8. SVG `<title>`
9. icon name (from `data-testid`, class names or icon fonts)
10. placeholder
11. title
12. name
13. id

Each label records its **source**, so weak labels (id, name, none) are known. Weak labels get **OCR** in the Page Scout (§7).

### 5.4 Working out what each field is asking (`fieldContext`)
For form controls, Scout finds the **question** as well as the label:
- **Walking up:** from the control, walk up the page structure. At each level, look at the text-only siblings just before it. The first level with text gives the question, plus help text (extra lines) and messages (text just after, such as errors).
- **Own label:** the field's own `<label>` is also recorded, even when the element found is its wrapper. It takes priority when the field isn't part of a group, so a stray page header is never used as the question.
- **Groups:** several fields under one question (street / city / ZIP) become "Question — City".
- **Tables:** a field directly under a header that sits in a row of headers becomes "Payroll (row 1)", "Class Code (row 2)".
- **Required:** a trailing `*`, `required`, or `aria-required`.
- **Invalid:** `aria-invalid`, plus the message text.

### 5.5 Classifying (`classify.py`)
- **Type** from tag, input type, role and behaviour: `link`, `button`, `text_input`, `textarea`, `select`, `combobox`, `checkbox`, `radio`, `toggle_button`, `date_input`, `range`, `file_input`, `tab`, `menu_item`, `option`, `disclosure`, `clickable`, `focusable`.
- **Skip reason** for interactions (guardrails): disabled, file input, non-web link (mailto/tel/sms/data/blob/ftp), download link, destructive word (delete, remove, pay, buy, logout, …), user-denied word, clears a field, part of another field, form submit.

### 5.6 From elements to questions and actions (`browser_tools.observe`)
Elements are grouped into what a consumer thinks in:
- **Questions:** one per field. Radio or toggle-button groups become one `choice` question with options.
- **Kinds:** `text`, `long text`, `date (MM/DD/YYYY)`, `choice`, `dropdown`, `dropdown (type to search, then pick)`, `checkbox`, `slider`, `file_input`.
- **Actions:** buttons, links, clickable cards, tabs, menu items. Each has a label, a disabled flag and an href.
- **Ids** are stable slugs of the question or label (`q:business-zip-code`, `a:next`, with `-2` for duplicates), so a consumer can refer to them across calls.
- **Other outputs:** page headings, page-level messages, and an annotated full-page screenshot.
- **Redirects:** if the page navigates while being read, `observe` reads the new page instead.

---

## 6. How interaction works

### 6.1 Filling a field like a person (`fill`)

| Kind | What Scout does |
|---|---|
| Choice (radio / toggle buttons) | Clicks the option; `true`/`false` maps to Yes/No |
| Select | Picks the best-matching option |
| Checkbox | Ticks or unticks to the wanted state |
| Date | Types digits in the field's own format (from its placeholder), or fills native date inputs |
| Text | Clicks, selects all, types with a small delay per key, then Tab |
| **Search-as-you-type dropdown** | See the steps below |

How a search-as-you-type dropdown is filled:
1. Type the value, or a shorter `search` term.
2. Wait for suggestions. It looks again up to 3 times, because server lists can be slow. If a multi-word value shows nothing, it retries with the first word.
3. Rank the suggestions against the wanted value and nearby **context**. For example, city, state and ZIP rank address suggestions so the right city wins.
4. A number can match a range option: 70 matches "51–75%", and 7 matches "6 years or more".
5. Click the best suggestion. If the click doesn't register, choose it with the keyboard (↓ × n, Enter).
6. If typing shows nothing or "No options", clear the field, open the list with a plain click, and pick from the full list.

After every fill, Scout waits for the page to settle and observes again. It returns the value actually shown (`now`), whether it matches (`ok`), the suggestions seen, any message, and **questions that appeared** as a result.

### 6.2 Clicking (`click`)
- Finds the target by id or label, scrolls to it, and hit-tests the point.
- If something invisible covers it, or an ancestor is `aria-disabled` while the element itself is enabled, it **force-clicks** after checking.
- Reports whether the page navigated, new tabs, downloads, dialogs (auto-dismissed) and new messages.

### 6.3 Learning what elements do (probe mode, `probe.py`)
For each element it doesn't skip, the Page Scout tries a human sequence:
1. **Hover:** capture what appears. Menus, including items revealed from clipped areas, become "hover items" (`e001_h01…`).
2. **Click, type or choose**, depending on the type.
3. **Escape and move away.**

What's recorded:
- **Changes:** what appeared (new elements, with reachability marks: hover-only or click-only), what changed (page fingerprint, pixel difference inside and around the element), network requests, navigation, new tabs, downloads.
- **Behaviour** in words: `navigates`, `opens_list`, `opens_panel`, `toggles_state`, `hover_reveals`, `opens_new_tab`, `changes_content`, `clickable_no_visible_effect`, …
- **Undo:** puts back what it changed (values, toggles), then checks, including **server-side** values detected through the site's own requests (e.g. GraphQL mutations). Anything it can't undo is refused unless `--allow-unrestorable`.

---

## 7. The visual fallback: OCR and OpenCV shapes

The visual fallback has two parts: **OCR** (§7.1) reads text the page doesn't expose, and **visual control detection** (§7.2) finds form controls the page's code doesn't reveal, from their shapes in the screenshot.

### 7.1 OCR

**Model:** RapidOCR with **PP-OCRv5 English "mobile"** detection and recognition models, on ONNX Runtime, CPU. It loads lazily (~4 s on first use); a small crop reads in well under a second. Lines under 0.6 confidence are dropped.

**What it does** (`ocr.py`):
- `read_text(crop)`: text inside an element's box, used as its **label** when the page's own label is missing or weak (id, name, none, icon names, framework class names).
- `question_above(image, box)`: the text line just above a field, used as its **question** when the page structure gives none.
- Hover menus with image-only items get their names by OCR during probing.

**Where it runs today:**

| Path | OCR? |
|---|---|
| Page Scout (`scout.py`, scout-only and probe) | ✅ On by default (`--no-ocr` to turn off) |
| Probe hover menus (`probe.py`) | ✅ For items with no text |
| Live tools (`observe`), weak labels of elements the code found | ❌ Not wired in yet (see §14 #1) |
| Live tools (`observe(visual=True)`) | ✅ For controls found only in the screenshot (§7.2) |

**How much it was needed** in saved Page Scout runs: about 18 labels and 2 questions out of roughly 1,200 elements, on icon buttons, image links and unlabelled fields. Most sites expose good text; OCR earns its place on the rest.

**What OCR can't do:** tell what an element *does*. That comes from classification (§5.5) and, when unclear, probing (§6.3).

### 7.2 Visual control detection (`visual_detect.py`)

For pages where the controls exist only as pixels (forms drawn on a `<canvas>`), or as plain `<div>`s with no roles, labels or listeners of their own, Scout can find them in the screenshot. It's **off by default** and switched on per call or per run.

**How it works:**
1. **One OCR pass** over the full-page screenshot gives every line of text, its position and a confidence score.
2. **OpenCV finds shapes**, in three ways:
   - Edge detection and contours (Canny, `findContours`, `approxPolyDP`), plus a line-morphology pass (horizontal and vertical line kernels), give rectangles and small round or square shapes.
   - A Hough-circle pass catches circles the contours missed.
   - A **text-seeded fill walk** finds borderless buttons and tabs. It starts at each short text line and walks outward through the text's background colour. If that colour stops at straight edges with padding all round, the text is on a pale pill or inside a faint 1-px outline that edge detection can't see.
3. **Each shape is classified** by its size, fill, roundness and the text in and around it:

| Shape and clues | Control |
|---|---|
| Wide rectangle, light inside, empty or with grey placeholder text | text field |
| … with a small chevron at its right edge, or "Select…" / "Choose…" inside | dropdown |
| … with "MM/DD" inside | date field |
| … with "Choose File" / "Browse" inside | file-upload button (`file_input: true`); the "No file chosen" half is skipped |
| … filled flat grey, grey text | same kind, with `disabled: true` |
| Rectangle filled with colour, with text inside | button |
| Outlined rectangle with short centred text (dark or coloured) | button |
| Short text on a flat patch of colour, or in a faint outline (fill walk) | button (tab, pill); grey text → `disabled: true` |
| Small grey-faced box with 1–3 characters in it ("?", "+") | button |
| Small icon, then short coloured (link-blue) text | icon button, covering both ("💬 Share Feedback") |
| Small shape whose outline curves away at the corners, with text beside it | radio (a ring, empty or with a separate dot; a solid dot means selected) |
| Small square shape with text beside it | checkbox (a tick or a solid fill means ticked; other marks inside mean an icon) |
| Empty box with no question, in a row beside other fields | text field with no label |

4. **Labels:**
   - A field's question is the confident text just above it, or just to its left.
   - A radio's or checkbox's label is the text beside it. When OCR merges "○ Yes ○ No" into one line, the words are split between the shapes.
   - Radios in one row or column form one **choice** question, labelled by the text above the group.
5. **Filters against false alarms:**
   - **Letters:** a shape inside an OCR text line is a letter ("o", "e", the hole in a "D") if other ink sits within a letter-gap of it. That gap scales with the text size. The page background for this test comes from the whole text line, not from the patch around the letter.
   - **A line of text running through and past a box** means the box is made of letters, not a control.
   - **Faint outlines** (#dee2e6 on white) are judged with a threshold relative to the shape's own contrast, so a light-grey checkbox isn't mistaken for a circle. A radio must have a visible ring: a circle in a picture with the same brightness as its background is dropped.
   - **Placeholder vs. value text:** placeholder grey stays light even at its darkest pixels (3rd percentile > 100). Small dark text is antialiased but has a few dark pixels, and coloured (blue) text is never a placeholder.
   - **Text colour** is measured on the letters' cores only, since subpixel antialiasing puts colour fringes on black text.
   - Small shapes on a dark bar (menu icons) are not options. An icon placed directly before its own text is not a checkbox or a "?" button.
   - Only text read with ≥ 0.85 confidence becomes a label; icons and illustrations read as garble.
   - Shapes on `<img>`, `<svg>` or `<video>` are dropped (logos and illustrations). `<canvas>` is allowed.
   - Empty boxes with no question and no placeholder are dropped.
   - Radio and checkbox labels must contain letters (a phone number beside an icon isn't an option).
   - Anything the page's code already found is dropped. A much bigger element that merely *contains* the shape, such as a whole canvas, doesn't count as having found it.

**Using it:**

| Where | How | What you get |
|---|---|---|
| Live tools | `observe(visual=True)` (stays on for later calls until `visual=False`), or `BrowserSession(visual=True)` | Extra questions and actions with ids `q:v-…` / `a:v-…`, marked `found_visually`, with `confidence`, `cues` and `bbox`. `fill` and `click` work on them by clicking the shape's position. Text is typed with Select-All only when a real input is under the point. Values are read back from the next screenshot: typed text by OCR, radio and checkbox state from the pixels. |
| Page Scout | `scout.py <url> --scout-only --visual` | `visual_candidates` in `page.json`, drawn in amber on `full_page_annotated.png` |

**Tested:**

| Page | Page's code found | Visual pass found |
|---|---|---|
| `fixtures/visual_canvas.html`: a form drawn on a canvas | 0 controls | **10 of 10**: 2 text fields, dropdown, date field, 2 radios (selected state right), 2 checkboxes (ticked state right), 2 buttons |
| `fixtures/visual_divs.html`: plain `<div>`s, one handler on the document | 0 controls | **5 of 5**: text field, dropdown, 2 radios, button |
| `fixtures/visual_canvas_app.html`: an *interactive* canvas form | 1 (the canvas) | **6 of 6**, and filling name and email, choosing "No", ticking the checkbox and clicking "Get a quote" all changed the page's own state correctly |
| Normal pages (4 fixtures, State Life, SmartChoice) | everything | **0 false alarms** after the filters (SmartChoice had 21 before them) |

**Benchmark (`visual_bench.py`):** each screen's own DOM is the answer key (controls, their kinds and labels), and the detector runs with DOM discovery switched off. That measures how much of a page the visual pass alone can recover. There are 60 screens: 17 from 10 public sites (test forms, demoqa, Bootstrap, State Life, SmartChoice) and 43 from two full Pathpoint runs. `python scout/visual_bench.py score` rescores them all in about 16 s (OCR is cached per screen).

| Set | Recall | Precision | Kind right | Label right |
|---|---|---|---|---|
| Web, first version | 68.7% | 79.1% | 83.9% | 74.2% |
| Web, now | **95.3%** | **92.1%** | **95.0%** | **87.5%** |
| Pathpoint, now | **97.3%** | **99.0%** | **97.5%** | **97.3%** |

Some of the web "false alarms" are real controls the DOM answer key can't see: a div with only a listener, a button inside Shadow DOM, a button inside an iframe, and a disabled custom dropdown. Those are the cases the visual pass is for. What is still missed: icon-only buttons with no text, tabs cut off at the top of the screen, and the odd icon inside an illustration (in live use the page's `<img>`/`<svg>` boxes are passed in and filter most of those out).

**Speed:** the shapes take 0.03–0.4 s. The OCR pass takes ~0.8 s for a normal page and ~5 s for a very long one (1280×7000 px), after the model has loaded once.

---

## 8. Output formats

### 8.1 `observe()` result (live tools)

```json
{
  "ok": true,
  "url": "https://partner.pieinsurance.com/work-comp/workforce-details",
  "title": "Pie Insurance - Quote",
  "headings": [],
  "messages": [],
  "screenshot": "sessions/<run>/interactions/step045_observe.png",
  "questions": [
    {"id": "q:will-owners-or-officers-be-included-in-the-", "question": "Will owners or officers be included in the policy?",
     "kind": "choice", "required": false, "value": "No", "options": ["Yes", "No"], "help": "To review state-specific…", "message": null},
    {"id": "q:class-code-row-1", "question": "Class Code (row 1)", "kind": "dropdown (type to search, then pick)",
     "required": false, "value": null, "options": null, "help": null, "message": null},
    {"id": "q:payroll-row-1", "question": "Payroll (row 1)", "kind": "text", "required": false, "value": null,
     "options": null, "help": null, "message": null}
  ],
  "actions": [
    {"id": "a:next", "label": "Next", "kind": "button", "disabled": false, "href": null}
  ]
}
```

### 8.2 `fill()` result

```json
{"ok": true, "qid": "q:class-code-row-1", "wanted": "9080", "typed": "Restaurant",
 "chose": "Restaurants - full service 9080", "chose_by": "click",
 "suggestions": ["Caterers - not restaurants 9082", "Restaurants - fast food or casual 9083", "Restaurants - full service 9080", "…"],
 "now": "9080", "message": null, "new_questions": []}
```

### 8.3 `click()` result

```json
{"ok": true, "clicked": "Get a Quote", "url_before": ".../search", "url": ".../work-comp/business-info",
 "navigated": true, "dialogs": [], "new_tabs": [], "downloads": [], "messages": []}
```

### 8.4 Page Scout files (`runs/<time>_<site>/`)

| File | Contents |
|---|---|
| `page.json` | Everything: page metadata (URL, title, viewport, dismissed overlays, scroll panel, frames), a summary (counts by type and behaviour), and **every element** with its id, type, label and source, detection signals, frame or shadow flags, context (landmark, form), field (question/help/required/message/column header/own label), bbox, state, options, selectors (role, test id, id, CSS), crop image, skip reason, interactions and behaviour |
| `page.md` | A **compact text view for an AI agent**: one block per control with "looks like / behaves as / how to use / notes" and links to its screenshots |
| `full_page.png`, `full_page_annotated.png` | The stitched page; the same with every element boxed and labelled with its id |
| `interactions/` | Per-element crops and before/hover/click frames |
| `report.html` | A human-readable report of all of the above |

Excerpt of `page.md` (SmartChoice):

```
e001  "Car"
  looks like: link · behaves as: link-like: clicking goes to another page
  how: click it
  note: hover opens a menu of 10 items: Comprehensive Insurance, Third Party Car Insurance, …
  note: its menu items are recorded as e001_h01…e001_h10
  frames: interactions/e001_probe_1_hover.png · interactions/e001_probe_2_click.png
```

### 8.5 Live session log (`sessions/<run>/`)
- `actions.jsonl`: one line per tool call, with step number, time, tool, arguments and result. Secrets are never included; `fill_secret` logs only which key was used.
- `interactions/`: an annotated screenshot for every `observe`, plus named screenshots.
- Video, when recording is on.

---

## 9. Live tool API reference

`BrowserSession(out_dir=None, headed=False, video_dir=None, narrator=None, visual=False)`, from `browser_tools.py`.

| Call | Arguments | Returns / does |
|---|---|---|
| `start(playwright)` | Playwright instance | Opens Chromium (listeners installed before any page script) |
| `goto(url)` | URL | `{ok, url, title}` |
| `observe(visual=None)` | optional `visual=True/False` | Questions + actions + headings + messages + screenshot (§8.1). With `visual=True`, also controls found only in the screenshot (§7.2) |
| `fill(qid, value, context=(), search=None)` | Question id; value (text, number, bool, ISO date); optional context words for ranking suggestions; optional search term | §8.2 |
| `fill_secret(qid, creds_file, key_path, typed=False)` | Question id; JSON file; dotted key such as `site.password` | Types a secret without it appearing in logs or results |
| `click(target)` | Action id, question id, or label text | §8.3 |
| `errors()` | none | `{page_messages, question_messages, text}`: validation messages on the page and under questions |
| `text()` | none | The page's visible text |
| `is_selected(target)` | Action or question id | Whether a card or option is chosen (checks the element, or a single checkbox/radio/aria-checked control inside it) |
| `click_field(qid)` | Question id | Opens a field (e.g. a dropdown) and returns what appeared |
| `set_timezone(tz)` | IANA zone, e.g. `America/Los_Angeles` | Browser clock (date validation can depend on it) |
| `screenshot(name)` | name | Saves a screenshot, returns its path |
| `narrate(text)` | text | Caption on screen (for recordings with a narrator) |
| `close()` | none | Closes the browser; returns the video path if recording |

**Over the local server:**

```bash
python scout/session_server.py --port 8765 [--headed] [--video DIR] [--narrator NAME]
python scout/agent_cli.py goto https://example.com
python scout/agent_cli.py observe                         # questions + actions, printed
python scout/agent_cli.py fill q:business-zip-code 95811
python scout/agent_cli.py fill q:class-code-row-1 9080 --search Restaurant
python scout/agent_cli.py click a:next
python scout/agent_cli.py errors | text | screenshot NAME | shutdown
# add --json for the raw result
```

The protocol is one JSON line per request (`{"cmd": "...", "args": {...}}`) and one per response, on `127.0.0.1:8765`. Any language can speak it. `agent_cli.call(cmd, args)` is the Python client.

---

## 10. Page Scout reference (stand-alone)

```bash
python scout/scout.py <url | local.html> [options]
```

| Option | Default | Meaning |
|---|---|---|
| `--scout-only` | off | Discover, classify, label (with OCR) and screenshot; don't interact |
| `--probe` | off | Human-style probing of each element (hover, click, type, choose), then undo |
| `--probe-only` | off | Like `--probe`, but only form fields |
| `--max-elements` | 150 | Interact with at most this many elements |
| `--max-minutes` | 20 | Time budget for the whole run |
| `--select-options` | 3 | Options to try per `<select>` |
| `--max-revealed` | 30 | Revealed elements recorded per interaction |
| `--no-ocr` | OCR on | Don't use OCR for missing labels |
| `--visual` | off | Also find controls in the screenshot with OpenCV shapes + OCR (§7.2) |
| `--deny WORDS` | none | Extra comma-separated words to never click |
| `--allow-submit` | off | Also press submit buttons of POST forms |
| `--allow-destructive` | off | Also click delete / buy / logout-style controls |
| `--allow-unrestorable` | off | Allow changes the probe can't undo |
| `--headed`, `--width`, `--height` | headless, 1280×800 | Browser window |
| `--delay-ms`, `--settle-ms`, `--load-settle-ms`, `--load-timeout`, `--action-timeout-ms`, `--max-scrolls` | 300, 1500, 5000, 30, 5000, 15 | Timing controls |
| `--out` | `scout/runs` | Output folder |

---

## 11. Safety and guardrails

- **Nothing destructive by default:** skips delete, remove, cancel-account, pay, buy, checkout, logout, clear-field buttons, file uploads, downloads and non-web links. Submit buttons of POST forms are skipped unless `--allow-submit`.
- **Undo after probing,** checked against the page and, where detectable, against the server. Changes it can't undo are refused.
- **Secrets:** `fill_secret` types from a local file. Nothing secret reaches logs, results, screenshots of the typed value, or captions.
- **User deny list:** `--deny` words are matched against label, id and href.
- **Overlays and dialogs:** consent banners are closed and recorded; JavaScript dialogs are auto-dismissed and reported.
- **Guidance for live systems:** on production sites, drive only the calls you need. Probe mode interacts with everything, so use it on test or demo environments.

---

## 12. Performance

Measured on this machine (WSL2, 16 threads, ~7 GB RAM).

| Operation | Typical time |
|---|---|
| Page Scout, scout-only | **0.2–0.4 min** per page (14–24 elements, Pathpoint) |
| Page Scout, with probing | **1–9 min** per page: 1.5–1.7 min for ~13 interactions, 3.9–8.7 min for 21–55 interactions (State Life, SmartChoice: 93–146 elements) |
| `observe()` | A few seconds on a normal page; up to ~20 s on a long scrolling-panel page |
| `fill()` | ~3–20 s (answer, wait, read back, re-observe) |
| OCR | ~4 s model load, once; under 1 s per crop |
| Visual pass (§7.2) | ~1 s for a normal page, ~5 s for a very long one (almost all of it OCR) |
| A full multi-page form driven through the tools | ~3–7 min (Pie six pages ~3.4 min; Pathpoint ~6.5 min), mostly spent in `observe` |

---

## 13. Where it has been used

| Site | Kind | Used for | Result |
|---|---|---|---|
| State Life (statelife.com.pk) | Public site, forms page | Page Scout, scout-only and probe | Hover menus found and named (fix for `javascript:` links); 93–113 elements mapped |
| SmartChoice (smartchoice.pk) | Insurance marketplace | Page Scout with probe | 99 controls, 47 revealed only by interaction; behaviours classified (navigates 7, opens list 3, toggles 3, new tab 3, …) |
| Pathpoint (demo.pathpoint.dev) | Insurance app with scrolling panels, custom React controls, cards | Page Scout + live tools, driven by an AI agent and by scripts | Full multi-page application completed to a real quote, by an AI agent using only these tools and by a script |
| Pie Insurance (partner.pieinsurance.com) | Live insurance portal with grids, pick-only dropdowns, pop-ups | Live tools, agent and scripts | Six-page application completed to the final review page (not submitted, deliberately) |
| Local test pages (`scout/fixtures/`) | Generic controls, a table grid, labels, canvas and div forms | Regression checks | Must keep passing after each change |

---

## 14. Limitations and probable solutions

| # | Limitation | Probable solution |
|---|---|---|
| 1 | **OCR fallback not wired into the live tools**: an AI agent using `observe` gets whatever the page gives, including junk labels | In `observe`, run `ocr.read_text` for weak labels and `ocr.question_above` for fields with no question on the screenshot it already takes; tag `label_source: ocr` |
| 2 | **Unclear element types aren't probed in live mode**: they're listed as `clickable` | An optional `inspect(target)` tool that hovers and safely clicks one element and returns its behaviour, reusing `probe.py` |
| 3 | **Local-only interface** (socket + CLI, one session at a time) | HTTP and/or MCP server with a documented JSON schema; several sessions; auth for remote use |
| 4 | **No vision input for agents**: screenshots are saved but not returned inline | Return the annotated screenshot (or a crop) with `observe` for vision-capable models |
| 5 | **Read-back gaps**: some dropdowns (address, state, multi-select chips) report `ok: false` although the site accepted the value | Read the chosen value from the chip or hidden input; or confirm it visually with OCR (links to #1) |
| 6 | **Junk labels** from icon libraries ("Mui Svg font Size Medium") | Treat framework class names as weak labels → OCR or nearby text |
| 7 | **Slow `observe` on long pages** (~20 s) | Re-read only the part of the page that changed after an action; cache unchanged elements |
| 8 | **Stitched screenshots repeat sticky headers** | Hide fixed and sticky elements after the first slice |
| 9 | **Table labels after a pick**: an empty extra row can get a poor label | Re-find the column header when the nearest text above a field changes |
| 10 | **Cross-origin frames aren't read** (same-origin only) | Attach to the frame's own context through Playwright |
| 11 | **Not seen yet:** required file uploads, CAPTCHAs, two-factor login, calendar pickers, non-English pages. (Canvas and div-only forms: now covered by the visual pass, §7.2.) | CAPTCHA/2FA → a "hand to a human" call; calendars → a date-picker strategy; languages → other PP-OCR language models |
| 14 | **Visual pass: clicks by position**, so it's more fragile if the layout moves between looking and clicking | Re-observe just before acting (already done after every fill); resolve to a DOM element with `elementFromPoint` where one exists |
| 15 | **Visual pass: not on scroll-panel pages yet** (stitched-image coordinates don't map to clicks) | Map stitched coordinates back to panel scroll positions, as discovery already does |
| 16 | **Visual pass: borderless or underline-only fields,** and dropdowns on a canvas (typed + Enter only) | Add underline and focus-ring detection; after opening a visual dropdown, OCR the list that appears and click the matching item |
| 17 | **Visual pass: icon-font glyphs** can look like controls | The filters already catch the cases seen (labels must be words); add a check for text in icon fonts |
| 12 | **Probe mode is slow and invasive** (1–9 min per page; it clicks everything) | Probe only what the consumer asks about (#2); keep full probing for demo/test sites |
| 13 | **No automated test suite** beyond a few local pages | One fixture page per supported pattern, run after each change; a small benchmark of different site types |

---

## 15. Roadmap

0. **Done:** visual control detection (OpenCV shapes + OCR) in `observe(visual=True)` and the Page Scout (§7.2).
1. **OCR fallback in `observe`** (#1). This makes the live tools match the framework's design: page text first, OCR when the page doesn't say.
2. **`inspect` tool** (#2), for "what does this do?" on demand.
3. **Standard interface**: HTTP/MCP server, documented schema, multi-session (#3), inline screenshots for vision models (#4).
4. **Read-back and label fixes** (#5, #6, #9).
5. **Speed** (#7) and **coverage** (#10, #11), with a fixture suite and a benchmark (#13).

---

## 16. Module index

| File | Lines | Layer | Purpose |
|---|---|---|---|
| `scout/browser_tools.py` | 660 | Live tools | `BrowserSession`: observe / fill / click / errors / …; question and action model |
| `scout/session_server.py` | 69 | Access | Local server keeping one session alive |
| `scout/agent_cli.py` | 75 | Access | Command-line client; `call(cmd, args)` for Python |
| `scout/scout.py` | 1,145 | Understanding | Load, settle, scroll, scroll panels, discovery, stitching, Page Scout modes, reports |
| `scout/js/discover.js` | 484 | Understanding | In-page discovery: signals, labels, questions, own labels, grid headers |
| `scout/js/listeners.js` | 23 | Understanding | Records event listeners before page scripts run |
| `scout/js/scroller.js` | 28 | Understanding | Finds the element that scrolls |
| `scout/js/state.js` | 47 | Understanding | Page fingerprint (structure, text, values, dialogs) |
| `scout/js/dismiss.js` | 33 | Understanding | Closes consent and cookie overlays |
| `scout/js/showcase.js` | 42 | Recording | Visible cursor and captions for videos |
| `scout/classify.py` | 237 | Understanding | Element types and skip reasons (guardrails) |
| `scout/probe.py` | 796 | Interaction | Human-style probing, behaviour summaries, undo and server checks |
| `scout/imaging.py` | 168 | Visual | Screenshots, crops, pixel diffs, annotation, HTML report |
| `scout/ocr.py` | 78 | Visual | RapidOCR PP-OCRv5 wrapper: labels and questions |
| `scout/visual_detect.py` | 364 | Visual | OpenCV shapes + OCR: finds text fields, dropdowns, date fields, buttons, radios and checkboxes the page's code doesn't reveal |
| `scout/llm_view.py` | 139 | Visual | `page.md` text view for AI |
| `scout/fixtures/*.html` | n/a | Tests | Local regression pages |

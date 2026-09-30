# Narrating the Scout Architecture Diagram

*28 September 2026 · for `presentation/scout_architecture.png` and slide 3 of `presentation/Scout_Framework.pptx`*

Part 1 is a walkthrough of the diagram to read out loud, one step at a time. Part 2 explains how Scout labels and classifies what's on a page, at three depths, so you can pick the level that fits your listener.

---

## Part 1: Step-by-step narration of the diagram

**How to use it:** each step says **where to point**, **what to say** (the script), and optional **extra detail** for a technical audience. The full walk takes about **2–3 minutes**. Go **top to bottom**, the same way a request travels.

### Step 0: The one-sentence frame (point at the title and subtitle)

> "This is Scout. The whole idea fits on the line under the title: *any consumer talks to one interface; Scout understands the page, using the page's own text first and OCR as a fallback; it operates the page like a person; and it hands back verified results.* Let me walk you down the layers."

### Step 1: Consumers (the top row)

**Point at:** AI agent · Script / automation · Other software · Person.

> "At the top are the *consumers*: whoever wants something done on a web page. That can be an AI agent, any model, a plain script, another piece of software, or a person who just wants a report of what a page does. Scout doesn't care which. It gives all of them the same thing."

*Extra detail:* "In testing, the AI agent was Claude, and the script was a form-filling recipe. Both used exactly the same tools."

### Step 2: Interface (second row)

**Point at:** Python API · Local server + CLI · Page Scout. Then the red badge "secrets never logged".

> "Consumers come in through one of three doors. Software written in Python can use the **Python API** directly. Anything else, in any language, can talk to a small **local server**: you send one line of JSON, you get one line of JSON back. And the **Page Scout** is a single command that maps a whole page and writes a report."

> "The red badge is our first guardrail. Passwords are typed from a local file and **never appear** in logs, results or videos."

*Extra detail:* "The server keeps one browser session open between calls, so an agent can work step by step: look, answer, look again."

### Step 3: Live tools (third row)

**Point at:** observe · fill · click · errors · text · more tools. Then the badge "submit only if allowed".

> "These are the tools a consumer actually calls. They're deliberately few.
> **observe** reads the page and returns a list of *questions* and *actions*, each with a stable id.
> **fill** answers one question the way a person would, then checks it took.
> **click** presses a button safely and reports what changed.
> **errors** and **text** tell you what the page is saying: validation messages, for example.
> The rest cover passwords and checking whether an option is already chosen."

> "Badge two: anything final, like a submit button, only runs if the consumer explicitly allows it."

*Extra detail:* "Ids look like `q:legal-entity-type` or `a:next`. They stay the same from one call to the next, so an agent can refer to them reliably."

### Step 4: Engine, the Understand half (left panel)

**Point at:** the UNDERSTAND panel, then Discover → Label & question → Classify, left to right.

> "Under the tools is the engine, in two halves. The left half, **Understand**, is how Scout reads a page.
> First it **discovers** everything you can interact with: normal controls, but also things only code knows are clickable, things inside web components and frames, and things that only appear when you hover.
> Then it works out a **label** for each one and, for form fields, the **question** it's asking, using the label, the text around it, or the column header in a table.
> Finally it **classifies** each element: is it a link, a button, a dropdown, a checkbox… and is it safe to touch?"

*Extra detail:* "There are 18 element types. The guardrail rules are applied here too, so a 'Delete' button is marked 'skip' before anything could click it." (Part 2 explains labelling and classifying in depth.)

### Step 5: Engine, the Interact half (right panel)

**Point at:** the INTERACT panel, then Fill → Verify → Probe. Then the badge "no delete · pay · logout".

> "The right half, **Interact**, is how Scout acts.
> **Fill** handles the awkward controls people take for granted: type-to-search dropdowns, address suggestions, picking '51–75%' when you have the number 70, using the keyboard if a click doesn't register.
> **Verify** reads every value back, and reports error messages and any new questions that appeared.
> **Probe** is for learning: it hovers and clicks each element to see what it does, then undoes the change."

> "Badge three: Scout never clicks delete, pay, buy or logout."

*Extra detail:* "Probing checks it has put things back, including values saved on the server when it can see the site's own requests."

### Step 6: The arrows from Engine to Visual layer

**Point at:** the solid arrow from Understand down to Screenshots, the solid arrow from Interact down to Pixel diffs, then the **dashed amber arrow** from OCR up to Understand.

> "The engine also uses what the page *looks* like. Understanding produces a **screenshot** of the page, with every element outlined and labelled with its id. Interacting compares screenshots before and after, the **pixel diffs**, to tell whether anything actually changed."

> "This dashed amber arrow is the important one: **OCR is the fallback.** When the page's own code gives no usable text for a button or a field, an icon-only button for example, Scout reads the text off the screenshot and feeds it back into Understand."

### Step 7: The Visual layer (fifth row)

**Point at:** Screenshots · OCR fallback (dashed box) · Pixel diffs · page.md.

> "So the visual layer has four parts: screenshots, the OCR fallback, pixel diffs, and **page.md**, a compact text description of the page written for an AI to read."

> "The OCR box is dashed on purpose. OCR is running in the Page Scout today. Wiring it into the live tools is the next item on our roadmap."

*Extra detail:* "The OCR model is RapidOCR with PP-OCRv5 English models, on the CPU. About 4 seconds to load once, under a second per piece of text. In practice it's needed only for a small number of elements, because most pages expose good text."

### Step 8: Browser & web (bottom row)

**Point at:** Headless or visible · Chromium via Playwright ↔ Any website.

> "At the bottom is a real browser, Chromium, driven through Playwright. Scout runs small scripts inside the page, moves a real mouse and keyboard, and watches network activity. It can run invisibly for speed, or visibly and recorded for demos. And on the right: any website. Public sites, web apps, portals."

### Step 9: Close (point at the legend, then back up to the top)

> "Solid lines are the main path, the dashed amber line is the fallback, red badges are guardrails. In one sentence: **any consumer asks, Scout understands the page, acts on it like a careful person, and gives back something structured and verified.**"

### Likely questions during the diagram

| Question | Short answer |
|---|---|
| "Why not just use screenshots and a vision model?" | Screenshots lose structure: which box is a dropdown, what its options are, what's disabled. The page's own code gives that exactly, so Scout uses it first and pixels as the fallback. Returning screenshots to vision models is on the roadmap too. |
| "Why not just use the HTML?" | Raw HTML is noisy and misleading. Many "buttons" are plain boxes with code attached, labels are often missing or far from the field, and hover menus don't exist until you hover. Discovery, labelling and classifying turn it into something usable. |
| "Is there AI inside Scout?" | No. It's model-agnostic. An AI agent can *use* it, but Scout itself is deterministic code. |
| "What happens when a site changes?" | Nothing is hard-coded per site. Scout reads each page fresh on every `observe`. |
| "How fast?" | A page is read in seconds. Mapping a page takes 0.2–0.4 minutes. A multi-page application takes about 3–7 minutes end to end. |

---

## Part 2: How Scout labels and classifies

### 2.1 The 30-second version (for anyone)

> "Scout looks at a page the way a careful person would, but using the page's code instead of eyes. For every element it asks three questions. **Can you interact with it?** It checks for signs like 'this is a button', or 'code is listening for clicks here'. **What is it called, and what is it asking?** It uses the element's own label; if there isn't one, the text right before it; in a table, the column header; and as a last resort, it reads the screenshot with OCR. **What kind of thing is it?** Link, button, dropdown, checkbox, date, and whether it's safe to press. The answers become a tidy list of questions and buttons that any software can use."

### 2.2 The 2-minute version (for a technical listener)

Scout runs a script **inside the page**, in the browser, that walks every element, including inside web components (shadow DOM) and same-origin frames. For each element it does three things.

**1. Is it interactive?** It collects *signals*:

| Signal | Example |
|---|---|
| Native control | `<a href>`, `<button>`, `<input>`, `<select>`, `<textarea>` |
| ARIA role | `role="combobox"`, `role="checkbox"`, `role="tab"` |
| Event listeners | Before the page's own scripts load, Scout installs a hook that records every element code attaches a click or key listener to. It also reads React and Vue's internal handler properties. |
| Hints | `cursor: pointer`, `tabindex`, `contenteditable` |
| Hidden control | A visible `<label>` pointing at a hidden checkbox (custom-styled controls) |

If there's at least one signal, it's a candidate. Nested candidates are then merged. A clickable wrapper around a single text box *is* that text box, and a tiny "×" inside a text field is marked as part of the field.

**2. What's it called (label), and what is it asking (question)?**
- **Label:** the first usable source in a fixed order: `aria-label`, `aria-labelledby`, `<label>`, button value, alt text, visible text, image alt, SVG title, icon name, placeholder, title, name, id. It remembers *which* source won. So if the only thing it found is an id like `mui-7142`, it knows that label is weak, and the Page Scout then tries OCR.
- **Question** (for form fields): Scout walks *up* the page structure from the field. At each level it looks at the text just before it, and the first level that has text gives the question. Text after the field becomes help or error messages. Three refinements:
  - **The field's own `<label>` wins** when the field isn't part of a group. That stops a page header from being mistaken for the question.
  - **Groups:** several fields under one question (street, city, ZIP) become "Question — City".
  - **Tables:** if the text directly above a field sits in a row with other headers, it's a column header. The field becomes "Payroll (row 1)".
- **Required** comes from a trailing `*`, the `required` attribute or `aria-required`. **Error** comes from `aria-invalid` plus the nearby message.

**3. What type is it, and is it safe?** Classification is a short decision list over tag, input type, role and attributes. The first match wins:

| If… | Type |
|---|---|
| It's a visible label for a hidden checkbox or radio | `checkbox` / `radio` |
| It has `aria-pressed` | `toggle_button` |
| It has a known ARIA role | that role's type (`combobox`, `tab`, `menu_item`, `range`, …); a button with `aria-expanded` → `disclosure` |
| `<select>` / `<textarea>` / contenteditable | `select` / `textarea` |
| `<input type=…>` | by type: `checkbox`, `radio`, `date_input`, `file_input`, `range`, `button`, …; otherwise `text_input` |
| `<a>` | `link` |
| `<button>` (with `aria-expanded` → `disclosure`) | `button` |
| `aria-haspopup` / `aria-expanded` | `disclosure` |
| Only listener or cursor signals | `clickable` |
| Anything else focusable | `focusable` |

Then **skip rules** decide whether it may ever be touched: disabled, file upload, non-web link (mailto, tel, …), download, destructive word (delete, pay, logout, …), user deny list, clear-field button, part of another field, or form submit.

**Finally, grouping for the consumer** (in `observe`): elements become **questions** and **actions**.
- Radio or toggle-button groups become one *choice* question with options.
- A combobox, or an input with `aria-autocomplete`, becomes a "dropdown (type to search, then pick)".
- An input whose placeholder has MM and DD becomes a "date (MM/DD/YYYY)".
- Buttons, links, cards and tabs become actions.
- Each gets a stable id from its text, e.g. `q:payroll-row-1` or `a:next`.

### 2.3 A worked example (a real page)

Pie's *Workforce Details* page. This is what a person sees:

```
Will owners or officers be included in the policy?     [ Yes ]  [ No ✓ ]

Class Codes, Payroll, and Employee Count
Class Code          Full-time Employees   Part-time Employees   Payroll
[e.g. Plumbing…]    [          ]          [          ]          [$ ]
[e.g. Plumbing…]    [          ]          [          ]          [$ ]
                                                                         [ Next ]
```

What Scout does with each part:

| Element | Interactive? (signal) | Label / question | Type → what the consumer sees |
|---|---|---|---|
| "Yes" / "No" buttons | native `<button>` with `aria-pressed` | own text "Yes"/"No"; question = the text before the group: "Will owners or officers be included in the policy?" | `toggle_button` ×2 → **one** choice question, options Yes/No, value "No" |
| First box under "Class Code" | `<input>` with `role=combobox` | no usable label (placeholder is only an example). The text above sits in a row with other headers → column header "Class Code"; first of several in that column → "(row 1)" | `combobox` → "Class Code (row 1)", *dropdown (type to search, then pick)* |
| Box under "Payroll" | `<input>` | column header "Payroll", row 1 | `text_input` → "Payroll (row 1)", text |
| "$" inside the payroll box | `<button>` | "button" (weak label) | listed as an action (`a:button`), but flagged *part of a field*, so it's skipped and never clicked |
| "Next" | native `<button>` | visible text "Next" | `button` → action `a:next` |

The consumer gets, for example:

```json
{"id": "q:class-code-row-1", "question": "Class Code (row 1)", "kind": "dropdown (type to search, then pick)", "value": null}
{"id": "a:next", "label": "Next", "kind": "button", "disabled": false}
```

### 2.4 Where OCR fits in labelling

| Situation | What happens |
|---|---|
| Element has good text (aria-label, label, visible text) | Used directly. No OCR. |
| Label is weak: only an id or name, empty, or a framework name like `mui-…` or `radio-input-5523` | **Page Scout:** OCR reads the text inside the element's box on the screenshot and uses that, marked `label_source: ocr`. **Live tools:** not yet (roadmap). |
| Field has no question at all | **Page Scout:** OCR reads the line of text just above the field. **Live tools:** not yet. |
| Unclear what an element *does* | Not an OCR job: probing hovers and clicks it to find out |

In the saved Page Scout runs, OCR was needed for about 18 labels and 2 questions out of roughly 1,200 elements. Most pages expose good text; OCR covers the rest.

### 2.5 Questions a technical person may ask

| Question | Answer |
|---|---|
| "How do you catch clickable `<div>`s?" | A script installed *before* the page's code runs records every element that gets a click, mouse or key listener. React and Vue handlers are read from their internal properties. |
| "Why walk *up* the page structure for the question?" | Forms rarely link a question to its field in code. The question is usually the nearest text before the field's container, so walking up finds it without site-specific rules. |
| "How do you know it's a table column header and not just a heading?" | The text must sit directly above the field, overlap it horizontally, and share its line with other short texts (a header row). A lone heading above a form doesn't qualify. |
| "What if two fields have the same question?" | They're treated as a group: "Question — City", or in a table "Column (row n)". Ids get a `-2` suffix when needed. |
| "Is the classification learned or rule-based?" | Rule-based and deterministic: the same page gives the same result every time. No model is involved. |
| "What does it get wrong?" | Icon buttons whose only name is a library class (e.g. "Mui Svg font Size Medium"), and, rarely, labels on the empty rows of a table after a value is picked. Both are on the fix list; OCR in the live tools covers the first. |
| "How are ids kept stable?" | They're built from the question or label text, not from page positions or generated ids. The same field gets the same id on the next `observe`. |

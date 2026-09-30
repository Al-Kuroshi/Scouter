# Blueprint: Scout Framework Presentation and Architecture Diagram

*28 September 2026 · focus: the Scout framework (page understanding + browser tools + OCR fallback) · source: `SCOUT_FRAMEWORK_DOCUMENTATION.md`*

**Scope.** The deck is about the **framework**: how it lets any software or AI agent understand and operate a web page. The insurance quoting (fact library, recipes, form maps, AI answerer) appears **only as a case study** proving the framework works, not as part of the architecture.

Supersedes `PRESENTATION_BLUEPRINT.md` for this purpose (that one covers the whole system).

---

## Part A: Architecture diagram

### A.1 Message the diagram must carry

> **Any consumer → one simple interface → Scout understands the page (DOM first, OCR as fallback) → acts like a person → returns structured, verified results.**

It must read **top to bottom**: consumer at the top, website at the bottom, the framework's layers in between.

### A.2 Visual style

| Element | Spec |
|---|---|
| Canvas | 16:9, 1920×1080 |
| Font | One sans-serif (Inter / Segoe UI / Helvetica). Layer titles 20 pt bold, box titles 15 pt, captions 11–12 pt |
| Boxes | Rounded rectangles (8 px radius), 1.5 px border, pale fill |
| Layers | Full-width horizontal bands, each with its name on the left edge |
| Arrows | 2 px; solid = main path; **dashed = fallback path (OCR)**; two-way arrows for request/response |
| Icons | Line icons only: people/robot (consumers), plug (interface), magnifier (understanding), hand/cursor (interaction), eye (visual/OCR), globe (website) |

Palette (colour-blind safe):

| Layer | Stroke | Fill |
|---|---|---|
| Consumers | `#334155` slate | `#F1F5F9` |
| Access / interface | `#4F46E5` indigo | `#E0E7FF` |
| Live tools | `#0F766E` teal | `#CCFBF1` |
| Understanding + interaction | `#2563EB` blue | `#DBEAFE` |
| Visual layer (screenshots, OCR) | `#B45309` amber | `#FEF3C7` |
| Browser + website | `#64748B` grey | `#F8FAFC` |
| Guardrails (badges only) | `#DC2626` red outline | none |

### A.3 Layout: six bands

```
┌───────────────────────────────────────────────────────────────────────────────────────┐
│ CONSUMERS        [ AI agent ]   [ Script / automation ]   [ Other software ]  [ Person ]│
├───────────────────────────────────────────────────────────────────────────────────────┤
│ INTERFACE        [ Python API: BrowserSession ]   [ Local server + CLI (JSON lines) ]   │
│                  [ Page Scout command: scout.py <url> ]                                 │
├───────────────────────────────────────────────────────────────────────────────────────┤
│ LIVE TOOLS       observe · fill · click · errors · text · fill_secret · is_selected ·   │
│                  screenshot            → returns QUESTIONS + ACTIONS + RESULTS           │
├───────────────────────────────────────────────────────────────────────────────────────┤
│ ENGINE   ┌─ UNDERSTAND ───────────────────┐   ┌─ INTERACT ──────────────────────────┐   │
│          │ load & settle · scroll panels  │   │ fill like a person · pick suggestion │   │
│          │ discover elements (DOM, shadow,│   │ read back & verify · click safely    │   │
│          │ frames, listeners) · labels ·  │   │ probe: hover/click/undo → behaviour  │   │
│          │ questions · tables · classify  │   │                                      │   │
│          └────────────────────────────────┘   └──────────────────────────────────────┘   │
├───────────────────────────────────────────────────────────────────────────────────────┤
│ VISUAL LAYER     [ Screenshots & annotated page ]  [ Pixel diffs ]  [ OCR fallback:     │
│                                                                      RapidOCR PP-OCRv5 ] │
├───────────────────────────────────────────────────────────────────────────────────────┤
│ BROWSER / WEB    [ Chromium via Playwright ]  ⇄  [ any website ]                         │
└───────────────────────────────────────────────────────────────────────────────────────┘
```

### A.4 Boxes: exact text

| Band | Box title | Caption |
|---|---|---|
| Consumers | AI agent | any model: Claude, others |
| Consumers | Script / automation | e.g. a form-filling recipe |
| Consumers | Other software | via JSON calls |
| Consumers | Person | reads the page report |
| Interface | Python API | `BrowserSession` |
| Interface | Local server + CLI | one JSON line per call |
| Interface | Page Scout | `scout.py <url>` → full page map |
| Live tools | observe | questions · actions · screenshot |
| Live tools | fill | answer like a person, verify |
| Live tools | click | safe click, report what changed |
| Live tools | errors · text · is_selected | check state |
| Engine / Understand | Discover | DOM, shadow DOM, frames, event listeners |
| Engine / Understand | Label & question | labels, surrounding text, table headers |
| Engine / Understand | Classify | 18 element types · guardrail skip rules |
| Engine / Interact | Fill | typing, dropdown search, ranges, keyboard fallback |
| Engine / Interact | Verify | read back value, messages, new questions |
| Engine / Interact | Probe | hover · click · undo → "opens a menu of 10 items" |
| Visual | Screenshots | full page, stitched, annotated with ids |
| Visual | Pixel diffs | did anything change? |
| Visual | **OCR fallback** | RapidOCR PP-OCRv5 · when the page gives no text |
| Browser | Chromium | Playwright 1.63 |
| Browser | Any website | public sites, web apps, portals |

### A.5 Arrows

| From → To | Label | Style |
|---|---|---|
| Consumers ⇄ Interface | JSON request / result | solid, two-way |
| Interface ⇄ Live tools | call / result | solid, two-way |
| Live tools → Understand | observe | solid |
| Live tools → Interact | fill / click | solid |
| Understand → Visual (Screenshots) | page image | solid |
| Visual (OCR) → Understand | missing labels & questions | **dashed** ("fallback") |
| Interact → Visual (Pixel diffs) | before / after | solid |
| Understand, Interact ⇄ Chromium | scripts in page · mouse · keyboard | solid, thick |
| Chromium ⇄ Any website | HTTP | solid |

**Badges** (red outline, shield icon):
- on Interact: "never clicks delete / pay / logout";
- on Live tools: "submit only when allowed";
- on Interface: "secrets never logged".

**Status marker:** a small amber tag on the OCR box, "live-tools wiring: roadmap". It's honest, and it shows what's next.

**Legend:** solid = main path · dashed = fallback · colours = layers.

### A.6 Supporting diagram 1: from page to structured data

A three-panel strip, left to right:
1. **A real form screenshot** (Pie Workforce Details, cropped).
2. **The same page annotated** (boxes and ids: `q:class-code-row-1`, `q:payroll-row-1`, `a:next`).
3. **The JSON** for two questions and one action (from the documentation, §8.1).

Caption: *"What the page shows → what Scout sees → what your software gets."*

### A.7 Supporting diagram 2: filling one tricky field

A flow for a search-as-you-type dropdown:

`type "Restaurant"` → `wait for suggestions (look again if slow)` → `rank against wanted value + context` → `click best` → *(didn't take?)* `keyboard ↓ Enter` → *(nothing appeared?)* `clear · open list · pick` → `read back → ok / now / suggestions`

Caption: *"The human tricks, built in."*

### A.8 Supporting diagram 3: the fallback ladder

A vertical ladder, top rung first:

1. **Accessible name** (aria-label, `<label>`)
2. **Visible text / alt / title**
3. **Surrounding text** (the question before the field, table column header)
4. **Icon name / placeholder / name / id** (weak)
5. **OCR on the screenshot** (RapidOCR PP-OCRv5)
6. **Probe** (hover / click, to learn what it does)

Caption: *"Scout always tries the page's own text first; it only looks at pixels when the page doesn't say."*

### A.9 Mermaid source (for a quick draft)

```mermaid
flowchart TB
  subgraph C[Consumers]
    A1[AI agent]:::c
    A2[Script / automation]:::c
    A3[Other software]:::c
    A4[Person]:::c
  end
  subgraph I[Interface]
    P[Python API<br/>BrowserSession]:::i
    S[Local server + CLI<br/>JSON lines]:::i
    PS[Page Scout<br/>scout.py url]:::i
  end
  subgraph T[Live tools]
    O[observe]:::t
    F[fill]:::t
    K[click]:::t
    E[errors · text · is_selected]:::t
  end
  subgraph EN[Engine]
    U[Understand<br/>discover · label · question · classify]:::e
    X[Interact<br/>fill · verify · probe]:::e
  end
  subgraph V[Visual layer]
    SC[Screenshots · annotated]:::v
    PD[Pixel diffs]:::v
    OC[OCR fallback<br/>RapidOCR PP-OCRv5]:::v
  end
  subgraph B[Browser & web]
    CH[Chromium / Playwright]:::b
    W[Any website]:::b
  end
  C <--> I
  P <--> T
  S <--> T
  PS --> U
  PS --> X
  O --> U
  F --> X
  K --> X
  U --> SC
  OC -. fallback .-> U
  X --> PD
  U <--> CH
  X <--> CH
  CH <--> W
  classDef c fill:#F1F5F9,stroke:#334155
  classDef i fill:#E0E7FF,stroke:#4F46E5
  classDef t fill:#CCFBF1,stroke:#0F766E
  classDef e fill:#DBEAFE,stroke:#2563EB
  classDef v fill:#FEF3C7,stroke:#B45309
  classDef b fill:#F8FAFC,stroke:#64748B
```

---

## Part B: Presentation deck

### B.1 Basics

| Item | Spec |
|---|---|
| Length | **12 main slides** + 3 appendix; ~15–18 minutes + Q&A |
| Audience | Management and technical reviewers together; deeper detail in the appendix |
| Titles | **Action titles**: each states the slide's conclusion |
| Density | One idea per slide; one visual + up to 3 callouts; key numbers set large |
| Style | Same palette and font as the diagram |
| Honesty rule | Mark planned items as "roadmap"; mark estimates as "estimate" |

### B.2 Slides

---

**1: Title**
- **Title:** Scout: Teaching Software to Read and Complete Any Web Page
- **Subtitle:** A framework that turns web pages into structured questions and actions for AI agents and software
- **Visual:** the annotated screenshot (boxes + ids) as a full-bleed background, darkened.

---

**2: The problem**
- **Title:** Software and AI agents can't reliably use web forms built for people
- **Points:**
  - Pages are built for eyes and hands, not programs: custom dropdowns, hidden menus, fields without labels, tables of inputs.
  - Screen-scraping breaks; raw HTML is noisy; screenshots alone lose structure.
  - Every site is different, so one-off scripts don't scale.
- **Visual:** one messy real form (Pie Workforce grid or the Pathpoint class list) with a few "?" callouts: "what is this field?", "is this a dropdown?", "what does this button do?".

---

**3: The idea**
- **Title:** Scout sits between any consumer and any web page
- **Visual:** the **main architecture diagram** (Part A), simplified to three bands: consumers · Scout · website.
- **Callouts:**
  1. It understands the page.
  2. It acts like a person.
  3. It verifies every step.

---

**4: What a consumer gets**
- **Title:** Every page becomes a list of questions and actions, with ids
- **Visual:** supporting diagram **A.6** (page → annotated → JSON).
- **Callouts:** "question text · kind · options · current value · required · errors"; "stable ids across calls".

---

**5: How Scout understands a page**
- **Title:** It finds what a person would see, including what's hidden in the code
- **Visual:** a 2×3 icon grid:
  - Native controls & ARIA
  - Event listeners (React / Vue)
  - Shadow DOM & frames
  - Scrolling panels (stitched)
  - Hover-only menus
  - Table grids ("Payroll (row 1)")
- **Callout:** "18 element types · guardrail rules on every element."

---

**6: The fallback ladder**
- **Title:** Page text first, OCR when the page doesn't say
- **Visual:** supporting diagram **A.8** (the ladder).
- **Callout:** RapidOCR, PP-OCRv5 English, runs on CPU; ~4 s to load, under 1 s per crop.
- **Honest note (small):** "In live tools, OCR wiring is on the roadmap; active today in the Page Scout."

---

**7: Acting like a person**
- **Title:** It fills fields the way a careful person does, then checks
- **Visual:** supporting diagram **A.7** (the tricky-dropdown flow).
- **Callouts:** "types, picks suggestions, matches ranges (70 → '51–75%')"; "reads every value back"; "reports new questions that appear".

---

**8: Learning what things do**
- **Title:** Probe mode learns each element's behaviour by trying it and undoing it
- **Visual:** SmartChoice `page.md` excerpt: "e001 Car · hover opens a menu of 10 items · goes to /insurance/car", next to the hover screenshot.
- **Numbers:** SmartChoice: 99 controls, **47 only visible after interacting**, behaviours classified: navigates 7, opens list 3, toggles 3, new tab 3, …

---

**9: Built to be safe**
- **Title:** Safe by default on real websites
- **Points:**
  - Never clicks delete, pay, buy or logout.
  - Submits only when explicitly allowed.
  - Undoes what it probes, and checks the server kept the original.
  - Secrets typed from a local file, never logged.
- **Visual:** shield icon + a small table of skip reasons.

---

**10: Proof: a real, multi-page application completed by an AI agent**
- **Title:** An AI agent used only Scout's tools to reach a real quote
- **Visual:** a still from the showcase video (agent run on Pathpoint), plus the final quote card.
- **Numbers:** Pathpoint: **multi-page application completed to a real quote ($11,333.26)**. The same result came from a plain script using the same tools. Pie: six-page live portal completed to final review. **4 websites** used so far.
- **Notes:** the quoting logic (which answer to give) came from the agent or a script. Scout supplied the understanding and the hands. This is the case study, not the product.

---

**11: Speed**
- **Title:** Fast enough for real work
- **Visual:** four big numbers:
  - **0.2–0.4 min**: map a page (scout-only);
  - **seconds**: `observe` a page;
  - **~3–7 min**: complete a multi-page application;
  - **1–9 min**: full behaviour probe of a page.
- **Small text:** measured on a laptop (WSL2, 16 threads).

---

**12: Roadmap**
- **Title:** Next: OCR in live tools, an open interface, and broader coverage
- **Visual:** a three-step horizontal roadmap:
  1. **Now → next:**
     - OCR fallback in `observe`;
     - `inspect` tool ("what does this do?");
     - read-back fixes.
  2. **Then:**
     - HTTP / MCP interface, several sessions at once;
     - screenshots returned to vision-capable AI models.
  3. **Later:**
     - canvas and PDF forms (OCR-first);
     - CAPTCHA and two-factor handed to a human;
     - other languages;
     - a benchmark across site types.
- **Closing line:** "Any agent, any page: understood, operated, verified."

---

### B.3 Appendix

**A1: Technology**
- Python 3.12 · Playwright 1.63 · Chromium 1243 · RapidOCR 3.9.2 (PP-OCRv5 English mobile, ONNX Runtime 1.30, CPU) · Pillow · NumPy · OpenCV · ffmpeg.
- No AI inside the framework: it's model-agnostic.

**A2: Tool API at a glance**: the table from documentation §9 (call, arguments, returns).

**A3: Limitations and planned fixes**: the top 6 from documentation §14:
1. OCR in live tools;
2. probing in live mode;
3. local-only interface;
4. no vision input;
5. read-back gaps;
6. slow `observe` on long pages.

### B.4 Assets to prepare

| Asset | Where |
|---|---|
| Annotated page screenshot (slides 1, 4) | Any Pie or Pathpoint session: `scout/sessions/<run>/interactions/step0xx_observe.png` (e.g. Pie `workforce-details`) |
| Messy form (slide 2) | Same Pie Workforce page, un-annotated; or the Pathpoint class list |
| JSON excerpt (slide 4) | `SCOUT_FRAMEWORK_DOCUMENTATION.md` §8.1 |
| SmartChoice probe excerpt + hover image (slide 8) | `scout/runs/20260924-164934_smartchoice.pk/page.md` and `interactions/e001_probe_1_hover.png` |
| Agent showcase still / clip (slide 10) | `scout/showcase/run1_agent_4x.mp4` (or the side-by-side video) |
| Quote card (slide 10) | Last frame of the showcase video, or a Pathpoint results screenshot |

### B.5 Build checklist

- [ ] Main diagram per A.3–A.5; supporting diagrams A.6–A.8.
- [ ] Insurance appears only on slide 10 (case study) and in image assets.
- [ ] Planned items marked "roadmap"; OCR status stated honestly (Page Scout: on; live tools: next).
- [ ] Every number from the documentation (§12, §13) or run logs.
- [ ] No credentials or personal data visible in screenshots (crop login screens; check emails in headers).
- [ ] Speaker notes on slides 3, 6, 10.
- [ ] Appendix A1–A3.

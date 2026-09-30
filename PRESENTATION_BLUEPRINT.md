# Blueprint: Architecture Diagram and Presentation Deck

*28 September 2026 · source material: `PROJECT_DOCUMENTATION.md`, `STATUS_REPORT.md`, `FACT_LIBRARY_AND_QUESTION_SET.md`*

This file specifies **what to draw and what to put on each slide**: content, layout, visuals, numbers and speaker notes. It's the input for whoever builds the diagram (Figma / draw.io / Lucidchart / PowerPoint) and the deck (PowerPoint / Google Slides / Keynote). All figures are from the project's run logs as of 27–28 Sep 2026.

---

## Part A: Architecture diagram

### A.1 Purpose and audience

- **One main diagram** ("System architecture") for slides and docs, readable by management and engineers alike.
- **Two supporting diagrams:**
  - A.6: the run flow (sequence of one recipe run);
  - A.7: the learning loop (how the system improves).
- Must read at a glance, **left to right: facts in → carrier site → quote out**, with AI shown as an *optional* side path, not the main road.

### A.2 Visual style

| Element | Spec |
|---|---|
| Canvas | 16:9, 1920×1080 (fits a slide unchanged) |
| Font | One sans-serif family (e.g. Inter, Segoe UI or Helvetica). Titles 20–24 pt, box labels 14–16 pt, small captions 11–12 pt |
| Boxes | Rounded rectangles, 8 px corner radius, 1.5 px border, soft fill |
| Arrows | 2 px, solid = data or control flow in every run; **dashed = optional or occasional** (AI fallback, exploration); arrowheads at the target |
| Grouping | Lightly tinted background panels with a label in the top-left corner |
| Icons | Simple line icons only (database, browser, document, robot/spark for AI, shield for guardrails). One icon per box at most |
| Colour | Max 5 colours plus greys (palette below). Colour encodes **layer**, never decoration |

Palette (colour-blind safe; swap for brand colours if you have them):

| Role | Colour | Hex |
|---|---|---|
| Data (facts, recipes, maps) | Blue | `#2563EB` fill `#DBEAFE` |
| Engine (runner, Scout) | Teal | `#0F766E` fill `#CCFBF1` |
| AI (answerer, agent) | Purple | `#7C3AED` fill `#EDE9FE` |
| External (carrier sites) | Amber | `#B45309` fill `#FEF3C7` |
| Outputs / monitoring | Slate | `#334155` fill `#F1F5F9` |
| Guardrail markers | Red outline only | `#DC2626` |

### A.3 Layout: five columns

```
┌──────────────┬──────────────────┬──────────────────────┬──────────────────┬──────────────────┐
│ 1  KNOWLEDGE │ 2  DECISION      │ 3  BROWSER ENGINE    │ 4  CARRIER SITES │ 5  OUTPUTS       │
│   (blue)     │   (teal)         │   (teal)             │   (amber)        │   (slate)        │
│              │                  │                      │                  │                  │
│ Fact Library │  Recipe Runner   │   The Scout          │  Pathpoint (GL)  │  Quote           │
│  110 facts   │  steps + rules   │   observe · fill ·   │  demo site       │  Run result      │
│  5 businesses│                  │   click · check      │                  │  Session log     │
│              │  Form Check      │                      │  Pie (WC)        │  Screenshots /   │
│ Recipes (2)  │  failure types   │   Chromium           │  live portal     │  video           │
│              │                  │   (Playwright)       │                  │                  │
│ Form Maps    │  Draft State     │   OCR (RapidOCR)     │                  │  Question Set    │
│              │  reopen drafts   │                      │                  │  (report)        │
├──────────────┴──────────────────┴──────────────────────┴──────────────────┴──────────────────┤
│  AI LAYER (purple, dashed lines, below the main row)                                          │
│   AI Answerer (Claude API / queue) ─── writes ──► Learned Rules ──► back into Recipes          │
│   AI Agent (Claude, interactive) ─── scouts new carriers ──► first recipe                      │
│   Branch Explorer ─── builds ──► Form Maps                                                     │
└───────────────────────────────────────────────────────────────────────────────────────────────┘
```

### A.4 Boxes: exact labels and sublabels

| # | Box title | Sublabel (small text) | Column / group | Colour |
|---|---|---|---|---|
| 1 | **Fact Library** | 110 neutral facts · 5 businesses · every value sourced | Knowledge | Blue |
| 2 | **Carrier Recipes** | Pathpoint GL · Pie WC · flow + rules | Knowledge | Blue |
| 3 | **Form Maps** | where forms branch | Knowledge | Blue |
| 4 | **Recipe Runner** | follows the recipe · no AI · stops before submit | Decision | Teal |
| 5 | **Form Check** | compares each page with the map · names failures | Decision | Teal |
| 6 | **Draft State** | retries reopen the same draft | Decision | Teal |
| 7 | **The Scout** | reads & operates any web page · checks every answer | Browser engine | Teal |
| 8 | **Chromium** | Playwright 1.63 | Browser engine (inside/under 7) | Teal, smaller |
| 9 | **OCR fallback** | RapidOCR PP-OCRv5 | Browser engine (small, attached to 7) | Teal, smaller |
| 10 | **Pathpoint** | General Liability · demo | Carrier sites | Amber |
| 11 | **Pie Insurance** | Workers' Comp · live | Carrier sites | Amber |
| 12 | **Quote** | carrier · limits · premium | Outputs | Slate |
| 13 | **Run Result & Logs** | every answer + its source · screenshots · video | Outputs | Slate |
| 14 | **Question Set** | what carriers ask · gaps | Outputs | Slate |
| 15 | **AI Answerer** | Claude · writes rules, not answers · validated by code | AI layer | Purple |
| 16 | **Learned Rules** | reviewed, then merged into recipes | AI layer | Purple |
| 17 | **AI Agent** | scouts new carriers | AI layer | Purple |
| 18 | **Branch Explorer** | tries answers, maps branches | AI layer (automation; purple outline, grey fill) | Purple outline |

### A.5 Arrows

| From → To | Label | Style |
|---|---|---|
| Fact Library → Recipe Runner | facts | solid |
| Carrier Recipes → Recipe Runner | steps + rules | solid |
| Recipe Runner → The Scout | observe / fill / click | solid, thick |
| The Scout ↔ Pathpoint, Pie | browser | solid, thick, two-way |
| The Scout → Form Check | page seen | solid |
| Form Maps → Form Check | expected page | solid |
| Form Check → Recipe Runner | OK / failure type | solid |
| Draft State ↔ Recipe Runner | reopen draft | solid, thin |
| Recipe Runner → Quote | quote | solid |
| Recipe Runner → Run Result & Logs | log | solid |
| Run Result & Logs → Question Set | gaps | solid, thin |
| Recipe Runner → AI Answerer | unknown question | **dashed** |
| AI Answerer → Learned Rules | rule | **dashed** |
| Learned Rules → Carrier Recipes | after review | **dashed** |
| AI Agent → Carrier Recipes | first recipe for a new carrier | **dashed** |
| Branch Explorer → Form Maps | branches | **dashed** |
| Question Set → Fact Library | new facts needed | **dashed** |

**Guardrail markers** (red outline badge, shield icon):
- on the Pathpoint and Pie boxes: "never submits unless allowed";
- on the Pie box: "live: no test submissions";
- on the AI Answerer: "rules checked before use".

**Legend** (bottom-right): solid = every run · dashed = only when needed · colour key for the five layers.

### A.6 Supporting diagram 1: one recipe run (sequence)

Swimlanes left to right: **Recipe Runner · Scout · Carrier site · Form Check · AI Answerer (optional)**.

1. Runner loads the recipe, the facts and the draft state.
2. Scout logs in, then starts or reopens the draft.
3. Loop per page:
   1. Scout `observe`: questions and buttons.
   2. Runner matches each question to a rule and evaluates it over the facts.
   3. Scout `fill`s and reads the value back.
   4. If new questions appear, go back to step 1.
   5. Form Check compares the page with the map.
   6. Scout presses Next.
4. *Alternative box:* no rule → AI Answerer → validated rule → saved → answer used.
5. Final step: stop (default), or submit → wait → read quote.
6. Runner writes the result, logs and draft state.

### A.7 Supporting diagram 2: the learning loop (circle of 5 arrows)

`Explore branches → Find gaps (question set) → Add facts + rules (or AI proposes) → Run all businesses → Detect failures → back to Explore`

Centre label: **"Each question needs AI at most once."**

### A.8 Mermaid source (for a quick draft or docs)

```mermaid
flowchart LR
  subgraph K[Knowledge]
    F[Fact Library<br/>110 facts · 5 businesses]
    R[Carrier Recipes<br/>Pathpoint GL · Pie WC]
    M[Form Maps]
  end
  subgraph D[Decision]
    RR[Recipe Runner<br/>no AI · stops before submit]
    FC[Form Check<br/>failure types]
    DS[Draft State]
  end
  subgraph E[Browser engine]
    S[The Scout<br/>observe · fill · click · check]
    C[Chromium / Playwright]
    O[OCR fallback<br/>RapidOCR PP-OCRv5]
  end
  subgraph X[Carrier sites]
    P[Pathpoint · GL · demo]
    PI[Pie · WC · live]
  end
  subgraph OUT[Outputs]
    Q[Quote]
    L[Run result & logs]
    QS[Question Set]
  end
  subgraph AI[AI layer · optional]
    AA[AI Answerer<br/>Claude · writes rules]
    LR[Learned Rules]
    AG[AI Agent<br/>scouts new carriers]
    BE[Branch Explorer]
  end
  F --> RR
  R --> RR
  RR --> S
  S --- C
  S --- O
  S <--> P
  S <--> PI
  S --> FC
  M --> FC
  FC --> RR
  DS <--> RR
  RR --> Q
  RR --> L
  L --> QS
  RR -.unknown question.-> AA
  AA -.rule.-> LR
  LR -.after review.-> R
  AG -.first recipe.-> R
  BE -.branches.-> M
  QS -.new facts.-> F
```

---

## Part B: Presentation deck

### B.1 Deck basics

| Item | Spec |
|---|---|
| Length | **14 main slides** + 3 appendix slides; ~20 minutes + Q&A |
| Audience | Management first, with enough technical depth for an engineering reviewer (details in the appendix) |
| Format | 16:9. The same palette and font as the diagram (Part A.2) |
| Title style | **Action titles**: each title states the slide's conclusion ("All five businesses quoted on Pathpoint"), not a topic ("Results") |
| Density | At most ~6 lines or 1 visual + 3 callouts per slide; numbers in a larger size than body text |
| Footer | Project name · date · slide number |
| Sources | Numbers from run logs (`sessions/*/result.json`); mark estimates as "estimate" on the slide |

### B.2 Slide-by-slide

---

**Slide 1: Title**
- **Title:** Automated Insurance Quoting
- **Subtitle:** From business facts to carrier quotes, without re-typing
- **Visual:** a simplified strip of the architecture (facts → browser → quote), or a screenshot of a Pathpoint quote card.
- **Footer:** date, presenter.

---

**Slide 2: The problem**
- **Title:** Every quote means re-typing the same facts into a different form
- **Content:**
  - Each carrier has its own portal, its own questions and its own wording.
  - 40+ questions per application, across 6–8 screens.
  - Slow, repetitive, easy to get wrong, and it doesn't scale to many carriers.
- **Visual:** two carrier forms side by side (Pathpoint and Pie screenshots), same fact highlighted in both ("Legal entity type" vs "Insured Entity Type").
- **Notes:** set up the "one fact, many wordings" idea that the fact library solves later.

---

**Slide 3: What we built, in one picture**
- **Title:** One set of facts, filled into any carrier's form automatically
- **Visual:** the **main architecture diagram** (Part A), simplified to the five columns. The AI layer is visible but greyed as "optional".
- **Callouts (3):**
  1. Facts are stored once.
  2. A recipe per carrier turns facts into that carrier's answers.
  3. The Scout operates the website like a person and checks every answer.

---

**Slide 4: Results**
- **Title:** All five test businesses quoted on Pathpoint
- **Visual:** bar chart or table of premiums, all Navigators, A+, $1M/$2M:

| Business | Type | Premium |
|---|---|---|
| The Morning Fork | Restaurant | $11,333.26 |
| Lantern Street Noodle House | Restaurant | $14,868.55 |
| Riverbend Coffee Roasters | Coffee shop | $10,308.59 |
| Harborline Electric | Electrical contractor | $14,456.52 |
| Blue Heron Bakery | Bakery-café | $4,370.03 |

- **Callout:** "Same quote ($11,333.26) whether filled by the AI agent or the no-AI recipe."
- **Second callout:** "Pie Workers' Comp: all five reach the final review page."
- **Notes:** the Morning Fork is real (from `truth.json`); the other four are fictional test businesses.

---

**Slide 5: Speed and cost**
- **Title:** About 7 minutes per quote, at no AI cost once a carrier is set up
- **Visual:** three big numbers:
  - **6.9 min**: Pathpoint, start to quote (median; 6.5–9.6);
  - **3.4 min**: Pie, all six pages;
  - **$0**: AI cost per recipe run.
- **Small text:** agent (AI) run 8–9 min. AI cost per new question: cents (estimate, not yet measured).
- **Notes:** the recipe runs without AI; AI is only used to learn new questions.

---

**Slide 6: How it works (the three layers)**
- **Title:** Three layers: the Scout operates, recipes decide, facts inform
- **Visual:** three stacked horizontal bands:
  - **Facts:** "llc", 9080, 1,000,000.
  - **Recipe:** "Insured Entity Type → Limited Liability Company".
  - **Scout:** types, picks, clicks, reads back.
- **Callout:** "The Scout knows nothing about insurance, so it works on any website."

---

**Slide 7: The Scout**
- **Title:** The Scout reads and operates a web page the way a person does
- **Content (icons + one line each):**
  - Finds every question and button, including custom dropdowns, tables and scrolling panels.
  - Answers like a person: types, picks suggestions, ticks boxes, matches ranges ("70 → 51–75%").
  - Checks its own work: reads every value back, catches error messages.
  - Uses OCR when a page gives no label.
- **Visual:** an annotated screenshot from a session (the boxed, id-labelled `observe` image of Pie's Workforce page).

---

**Slide 8: The fact library**
- **Title:** One neutral fact library feeds every carrier
- **Visual:** left, a snippet of a fact definition (`alcohol_sale_pct`: description, unit, example questions). Right, the same fact feeding two carrier questions with different wording.
- **Numbers:** 110 facts defined · 102 used · 9 asked by both carriers · every value tagged with its source.
- **Notes:** facts carry no carrier wording ("llc", not "Limited Liability Company"). Recipes translate.

---

**Slide 9: Two ways to run**
- **Title:** Recipes for speed, AI for the unknown
- **Visual:** two-column comparison:

| | Recipe | AI agent |
|---|---|---|
| Needs setup | Yes, once per carrier | No |
| Cost per run | $0 | AI time |
| Repeatable | Same answers every time | Can vary |
| New questions | Stops, or asks AI once | Handles them |

- **Callout:** "Combined: the AI writes the rule once; the recipe reuses it forever."

---

**Slide 10: Forms change with the answers**
- **Title:** We map where forms branch, so no path is a surprise
- **Visual:** a small tree from Pathpoint Eligibility, e.g. "Live Entertainment ✓" → 3 follow-up questions; "Valet Parking ✓" → 1; "Liquor policy = Yes" → 2.
- **Numbers:** 43 questions on the page · 7 branch points · 11 follow-up questions, all now covered by facts and rules.
- **Notes:** the branch explorer tries every answer and undoes it; ~65 min per page today.

---

**Slide 11: Detecting and handling failures**
- **Title:** Every stop is named, with the next step
- **Visual:** a table with icons:

| Failure | What happens |
|---|---|
| New question | AI writes a rule (checked by code), saved for reuse |
| Page didn't advance | Re-answer the page, then AI |
| Site slow or redirected | Retry |
| Form changed | Flagged against the form map |
| Retry needed | Reopens the same draft; a new draft only after 2 failures |

---

**Slide 12: Safety and guardrails**
- **Title:** Built to be safe on real carrier systems
- **Content:**
  - Never submits unless explicitly allowed.
  - Never clicks delete, pay, logout or bind.
  - Credentials never shown or logged.
  - Unknown Yes/No questions are answered "No", and every default is listed.
  - Pie (live): stops before "Submit to Pie", because that button certifies the data is true.
- **Visual:** shield icon, plus a screenshot of Pie's certification text.

---

**Slide 13: Limits and what's next**
- **Title:** What's still open, and how we'd close it
- **Visual:** two columns, "Open" → "Planned fix", 5–6 rows:

| Open | Planned fix |
|---|---|
| AI not yet connected; costs are estimates | Connect the API; measure cost per question |
| Pie quotes need true data or a sandbox | Real businesses, a Pie sandbox, or Pie's OK |
| Form maps cover one page | Explore the remaining Pathpoint pages (demo, safe) |
| Test data is invented | Connect a real data source (question set lists the fields) |
| Two carriers only | Add a third, older-style portal to prove it's generic |
| No automated test suite | Test pages for each fixed pattern + weekly canary runs |

---

**Slide 14: Ask / decision**
- **Title:** Decisions needed to move forward
- **Content:**
  1. Approve connecting the AI API (and a monthly budget).
  2. Decide the Pie path: sandbox, real data, or written permission. Plus clean-up of test drafts via Pie support.
  3. Choose the third carrier.
  4. Provide a real data source for applicant facts.
- **Closing line:** "Once a carrier is set up, each quote takes about 7 minutes and costs nothing in AI."

---

### B.3 Appendix slides

**A1: Technology stack**: table from `PROJECT_DOCUMENTATION.md` §3:
- Python 3.12, Playwright 1.63, Chromium 1243;
- RapidOCR 3.9.2 (PP-OCRv5, ONNX Runtime), OpenCV, Pillow;
- Anthropic SDK 1.8.0;
- AI: Claude Opus 5 at low effort by default, Haiku 4.5 or Sonnet 5 optional. The original OCR pipeline uses Donut.

**A2: Module map**: the list of modules with one line each (§5 of the documentation), grouped by layer and coloured with the diagram palette.

**A3: Timings in detail**: the full timing table (§9 of the documentation), including the explorer (~65 min per page, ~1 min per trial) and page-read times.

### B.4 Assets to prepare

| Asset | Where to get it |
|---|---|
| Pathpoint quote screenshot | Latest quoted session: `scout/sessions/<run>/interactions/` (the last observe image after "quoted"), or re-take from the demo site |
| Pie Workforce annotated screenshot | A Pie session's `interactions/step0xx_observe.png` on `workforce-details` |
| Pie certification text | Review Submission screenshot (`…review_submission.png`) |
| Form-map tree data | `scout/form_maps/pathpoint_gl.json` → `pages.eligibility.branches` |
| Premiums table | `scout/sessions/*/result.json` → `quote.premium_total` for the 27 Sep runs |
| Showcase video (optional embed on slide 5 or 9) | `scout/showcase/side_by_side_4x.mp4` (agent vs recipe, 4× speed) |

### B.5 Build checklist

- [ ] Main diagram built to Part A (five columns, AI layer dashed, legend, guardrail badges).
- [ ] Supporting diagrams A.6 and A.7.
- [ ] Every slide title is a full-sentence conclusion.
- [ ] Every number traceable to a run log; estimates labelled "estimate".
- [ ] Same palette and font in diagram and deck.
- [ ] Screenshots cropped, business data readable, no credentials visible (check the login screens).
- [ ] Speaker notes filled in from the "Notes" lines above.
- [ ] Appendix slides A1–A3.

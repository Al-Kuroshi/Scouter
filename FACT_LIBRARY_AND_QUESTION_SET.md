# Fact Library, Question Set, Form Maps and AI Fallback

*27 September 2026 · replaces `CARRIER_INFO_AND_QUESTION_SET.md` (`carrier_info.json` has been retired into the fact library)*

## In one paragraph

Every answer a carrier form needs comes from one place: the **fact library** (`scout/facts/`). It holds neutral, well-described facts about each test business (`corporation_type = "llc"`, `gl_class_code = "16910"`, `el_limits.each_accident = 1000000`) with a note of where each value came from. **Recipes** turn those facts into each carrier's wording ("Limited Liability Company", Pathpoint's class card, Pie's "$1m / $1m / $1m"). The **question set** reports which facts the carriers ask for and which questions nothing answers yet. The **form maps** record where a carrier's form branches (which answers reveal which follow-up questions), so recipes can be prepared for paths no test business has taken. When a run meets a question with no rule, the **AI answerer** writes a rule over the facts, code checks it, and it is saved so the next run doesn't need the AI.

```
                    facts/schema.json  (what each fact means)
                    facts/businesses/*.json  (values + sources)
                               │
                               ▼
  carrier site  ◄──  recipe runner  ◄──  recipes/<carrier>.json  (+ .learned.json from the AI)
      │                    │   ▲
      │                    │   └── AI answerer (only for questions no rule covers)
      │                    ▼
      │              form_maps/<carrier>.json  (branch map: checks each page, names failures)
      │
      └──► branch_explorer.py  ──►  form_maps/<carrier>.json
                               └──►  question_set.py  ──►  question_set.json + example_questions in the schema
```

---

## 1. The fact library (`scout/facts/`)

### `facts/schema.json`: what each fact means

One entry per fact (110 today):

```json
"alcohol_sale_pct": {
  "category": "financials",
  "type": "number", "unit": "percent", "range": [0, 100],
  "description": "Share of gross revenue from alcohol sales.",
  "example_questions": ["Is more than 50% of the establishment's receipts from liquor?"]
}
```

| Field | Meaning |
|---|---|
| `category` | Grouping: identity, location, financials, people, workers_comp, history, policy, operations, premises, contractor, classification |
| `type` | string, number, integer, boolean, date, enum, list, object |
| `description` | One sentence the AI answerer reads to decide whether this fact answers a question |
| `unit`, `range`, `values`, `items` | Units, numeric limits, allowed enum values, allowed list items |
| `nullable` | The value may be `null` when the fact doesn't apply (e.g. liquor-policy details for a business with no liquor policy) |
| `derived` | An expression over other facts; computed on load, never stored (e.g. `food_sales`, `total_payroll`, `business_start_year`) |
| `example_questions` | The carrier wordings this fact has answered, written in by `question_set.py`. This is what the AI learns the mapping from. |

### `facts/businesses/<id>.json`: the values

```json
{ "business": "morning_fork",
  "note": "From truth.json (real restaurant...). Workers' comp details are invented.",
  "facts": {
    "alcohol_sale_pct": { "value": 10, "source": "truth.json" },
    "fein":             { "value": "843916275", "source": "made_up" },
    "gl_class_code":    { "value": "16910", "source": "truth.json", "note": "ISO CGL class code, chosen from Pathpoint's class list" },
    "premises_activities": { "value": [], "source": "truth.json", "note": "truth.json description: no delivery drivers, no live entertainment" }
  } }
```

Every value has a `source`: `truth.json` (from the real record), `made_up` (invented for testing) or `research`. Nothing without a source passes the check.

### Neutral facts, not carrier wording

| Before (in `carrier_info.json`) | Now (fact) | Who turns it into carrier wording |
|---|---|---|
| `carrier_class_label: "Restaurant - With Sale of … Table Service"` | `gl_class_code: "16910"` (ISO GL code) | Pathpoint recipe: `GL_CLASS_LABELS` (165 codes → card labels) |
| `pathpoint_vertical: "Restaurants"` | `business_category: "restaurant"` | Pathpoint recipe: `GL_VERTICALS` |
| `wc_classes[].label: "Restaurants - full service 9080"` | `wc_classes[].code: "9080"` | Pie recipe: searches `WC_CLASS_SEARCH[code]`, picks the option containing the code |
| `employers_liability_limits: "$1m / $1m / $1m"` | `el_limits: {each_accident: 1000000, …}` | Pie recipe: `short_money()` |
| 20 separate checkbox answers | `premises_activities: ["live_entertainment", …]` (one list, allowed values in the schema) | Pathpoint recipe: `ACTIVITY_CHECKBOXES` (label → activity) |
| `prior_claims_5yr_count`, `prior_wc_claims_4yr` | `gl_claims: []`, `wc_claims: []` (lists of claims) | Derived counts `gl_claims_5yr_count`, `wc_claims_count` |

### Commands

```bash
python scout/facts.py check               # every business against the schema: types, enums, ranges, missing facts, sources
python scout/facts.py show morning_fork   # all facts for one business, derived ones included, with sources
```

---

## 2. Recipes read facts

```bash
python scout/recipe_runner.py recipes/pathpoint_gl.json facts --business harborline_electric
python scout/recipe_runner.py recipes/pie_wc.json       facts --business harborline_electric
```

Passing the `facts` folder (instead of a JSON file) makes the runner load the fact library, derived facts included. Rules are expressions over fact names. Two additions help keep carrier wording in the recipe:

- `question`: rules can read the question's own text, so one rule can cover a family of questions (`ACTIVITY_CHECKBOXES.get(question.strip()) in premises_activities` answers all 21 Pathpoint activity checkboxes).
- `short_money(1000000)` gives `"$1m"`, alongside the existing `yesno`, `mdy`, `nth`, `sum`, `len`, …

Recipes also load `recipes/<carrier>.learned.json` (rules written by the AI, see §5) after their own rules.

---

## 3. The question set (`scout/question_set.py` → `question_set.json`)

Rebuilt from the recipes, the recipe runs' logs, and the form maps:

- **`keys`**: every fact a recipe reads, with each carrier's exact wording, whether it was required, whether it came from `truth.json`, and for which businesses it is made up.
- **`unmapped`**: questions a carrier showed, or a form map lists, that no rule covers. Required ones are the to-do list.
- **`facts_not_used_by_any_recipe`**: facts no carrier has asked for yet (today: email, phone, NAICS code, owner name, serves-alcohol).
- It also writes each fact's carrier wordings into `facts/schema.json` as `example_questions`.

Today: 102 facts used across the two carriers, 9 asked by both, and **no required question without a rule**. That includes the 11 follow-up questions found only on explored branches.

---

## 4. Form maps and failure detection

### Exploring branches (`scout/branch_explorer.py` → `form_maps/<carrier>.json`)

The explorer reaches a page with a working business's answers, then tries every other answer to every choice and checkbox one at a time. It records what appears, disappears or changes, then puts the page back. Questions revealed by an answer are explored too, while that answer is held.

```bash
python scout/branch_explorer.py recipes/pathpoint_gl.json facts --business morning_fork --pages eligibility
python scout/branch_explorer.py … --only "live entertainment|valet"      # redo some questions only
```

It saves after every question and stops cleanly at its time limit. It never presses Next on the page it's exploring, and never runs a recipe step marked final.

**Pathpoint Eligibility (restaurant), explored 27 Sep:** 43 questions, 7 branch points, 11 follow-up questions, none of which branch further.

| Answer | Reveals |
|---|---|
| Separate liquor liability policy = Yes | limits ≥ GL limits? · excludes/sub-limits assault & battery? |
| BBQ pits or smokers | more than 100 ft from premises? · left unattended/other hazards? |
| Hookah or shisha | more than 25% of receipts? |
| Tableside cooking | self-cooking available to patrons? |
| Live entertainment | rap/punk/Latin/underground/EDM? · DJs/bands more than 3 days a week? · nationally known acts? |
| Valet parking | done by own employees? |
| Clientele under 25 = Yes | 25% or more college students? |

All 11 now have facts and rules, so a business that takes those paths gets real answers, not defaults.

### Checking each page during a run (`scout/form_check.py`)

After answering each page, the runner compares it with the form map:

| Result | Meaning |
|---|---|
| `mapped`, no findings | The page looks as expected |
| `unexpected_question` (warning) | A question the map has never seen: the form changed, or an unexplored branch |
| `options_changed` (warning) | A choice's options differ from the map |
| `missing_question` (info) | A baseline question is absent. Usually an earlier answer removed it (no alcohol → no liquor questions), so this is not treated as a change |
| `unmapped_variant` | The URL is mapped but this business type's version of the page hasn't been explored (e.g. the contractor Eligibility page) |
| `unmapped_page` | The map doesn't cover this page yet |

Every stop is named, with what to do next and a diagnosis. These go into `result.json` under `failure`:

| Failure type | Next step |
|---|---|
| `no_rule` | AI fallback; diagnosis says whether the question is a known branch (recipe gap) or not in the map at all (form changed / unexplored) |
| `not_advancing` | Page answered again automatically (twice), then AI fallback |
| `option_missing` | AI fallback / check the fact |
| `action_missing` | Retry, then AI fallback |
| `timeout`, `time_budget`, `browser_error` | Retry |
| `review_warnings` | AI fallback |
| `rule_error` | Fix the recipe (a bug, not the site) |

---

## 5. The AI answerer (`scout/answerer.py`)

Used when a required question has no rule and the run is started with `--ai-fallback api` or `--ai-fallback queue`. (Yes/No questions without a fact still get the house-rule "No", logged.)

The AI isn't asked for the answer. It's asked for a **rule**: an expression over facts, e.g. `yesno('live_entertainment' in premises_activities)`. Code then checks it:

- only known facts and helpers are used, and the model listed every fact it used;
- it evaluates for this business;
- the result is one of the options offered, or fits a range option.

A rule that passes is saved to `recipes/<carrier>.learned.json` as **unreviewed**, with the model's reasoning and confidence. From then on it works for every business with no AI call. If no fact covers the question, the AI replies `missing_fact` with a proposed definition instead of guessing, and the run stops there. Inventing a test value is then a separate, deliberate step.

| Backend | How it works |
|---|---|
| `api` | Calls Claude through the Anthropic SDK (`anthropic` 1.8.0). Default model `claude-opus-5` at low effort, JSON-schema structured output, the instructions and fact definitions sent as a cached prefix, server-side refusal fallback enabled. Override with `SCOUT_ANSWER_MODEL` / `SCOUT_ANSWER_EFFORT` (e.g. `claude-haiku-4-5`). Needs credentials (`ANTHROPIC_API_KEY` or `ant auth login`). None are set up yet. |
| `queue` | Writes the question to `answers/pending.json` and stops. An agent (or a person) writes the reply into `answers/replies.json` in the same JSON shape; the next run validates and saves it. `python scout/answerer.py pending` lists what's waiting; `python scout/answerer.py prompt <key>` prints exactly what the model would be sent. |

Tested offline: a good reply becomes a learned rule that the next lookup finds; a reply using a fact that doesn't exist is rejected; a `missing_fact` reply stops the run with the proposed fact.

---

## 6. The loop, updated

1. **Explore** a carrier's pages → form map (branch points and follow-up questions).
2. **Question set** → which questions have no rule (including ones only seen on branches).
3. For each gap: add or reuse a **fact** (schema + every business, with a source), then a **rule**. Or let the **AI answerer** propose the rule, and review it.
4. **Run** every business on every carrier; stop before submit or get-quote.
5. On a stop, the **failure type** says whether to retry, fall back to the AI, or fix the recipe.

## Status (27 Sep 2026)

- **All 5 businesses × both carriers reach the stopping point on the fact library** (Pathpoint review page with Submit held back; Pie Eligibility with the quote-generating Next held back). Getting there took four generic fixes: dropdowns wait longer for slow suggestion lists and retry once (Pie's first class search after the page loads comes back empty), a page is answered again when Next silently doesn't advance, reading a page survives a redirect, and parallel runs no longer clash over session folders.
- **Form map:** Pathpoint Eligibility, restaurant version only. Not explored yet: the contractor Eligibility page, General Information, Exposures, Coverage Details, the start flow (where business type changes whole pages), and all of Pie.
- **AI answerer:** built and tested offline; the API backend is waiting for credentials.

## Known limits

- A form map is explored with one business's answers. Pages that change with the business type need one exploration per type (the page check reports these as `unmapped_variant`).
- `missing_question` findings are informational, because answers on earlier pages can remove questions. So a question genuinely deleted by the carrier would show up only as information.
- Learned rules are unreviewed until a person moves them into the recipe.
- Pie drafts: every Pie run leaves a draft on the agency dashboard.

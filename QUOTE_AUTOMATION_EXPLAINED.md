# Automated Insurance Quoting: How It Works (Plain-English Guide)

*Prepared 24 September 2026 · Proof of concept on the Pathpoint demo site*

## The one-paragraph summary

We built software that fills out an insurance carrier's online application by itself and brings back a real quote. We gave it one applicant's details (a Sacramento restaurant called *The Morning Fork*). It logged in to Pathpoint, answered 40+ questions across eight screens, submitted, and returned a **General Liability quote from Navigators for $11,333.26**. That is the same price a person gets filling the form by hand. It works in two ways: a **"recipe" method** that follows fixed instructions and costs nothing to run, and an **"agent" method** where an AI reads each page and decides what to do. Used together, they give us speed and low cost on sites we know, and flexibility on sites we don't.

---

## What problem this solves

Getting a quote today means someone logs in to each carrier's website and types the same applicant information into a long form, screen after screen. Every carrier's form is different: different questions, different wording, different buttons. It is slow, repetitive, and easy to get wrong.

We already have the applicant's information in one place: a single data file we call the **truth file** (`truth.json`). It holds the business name, address, revenue, years in business, whether they serve alcohol, and so on. The goal is to let software carry that information into any carrier's form.

## The building block: the "Scout"

Both methods rely on a component we call the **Scout**. Think of it as the software's eyes and hands:

- **Eyes:** it looks at a web page the way a person does and works out what is on it: "there's a question *'Insured Entity Type'*, it's a dropdown, it's required, it's currently empty; there's a *Next* button at the bottom."
- **Hands:** it operates the page like a person: moves the mouse, clicks, types, picks from dropdowns, ticks boxes. It also knows the awkward cases, for example an address box that shows suggestions as you type and needs one of them picked.
- **Checking its work:** after every answer it reads the field back to confirm the page accepted it, and it spots error messages such as *"Required"*.

The Scout knows nothing about insurance or about this applicant. It only knows how to read and operate web pages, so it works on any website.

---

## Method 1: The Recipe (no AI)

### The analogy

A recipe is like a **checklist handed to a temp worker** for a specific carrier's website: *"Log in. Click Start submission. When you see 'Named Insured', type the business name. When you see 'Does the applicant serve alcohol?', answer from the file. Click Next. Repeat until Submit."*

### How it works

- For each carrier we write one recipe file once. Ours for Pathpoint has about 50 rules.
- Each rule links **a question on the website** to **a piece of the truth file**, for example:
  - "Year business founded" → the year part of `business_start_date` → **2019**
  - "Alcohol sales ($)" → revenue × alcohol percentage → 850,000 × 10% = **85,000**
  - "Has the applicant declared bankruptcy?" → `declared_bankruptcy_5yr` → **No**
- The recipe runner (`recipe_runner.py`) goes screen by screen. It uses the Scout to see the questions, answers each one using the rules, clicks Next, and finally reads the quote off the results page.
- **House rule:** if the site asks a Yes/No question our data doesn't cover, the answer is **No**. Every such answer is recorded so it can be reviewed.

### Strengths

- **Free to run.** No AI is involved, so there is no per-quote AI cost.
- **Fast.** The full Pathpoint application took about **7 minutes**, start to finish.
- **Predictable and auditable.** The same input always gives the same answers, and every answer is logged with the rule that produced it.
- **Easy to review.** A recipe is readable: anyone can see exactly which data point feeds which question.

### Limitations

- **Someone has to write a recipe for each carrier.** On a site we've never seen, it doesn't know what to do.
- **It's rigid.** If the carrier adds or rewords a required question, the recipe stops and reports exactly what it didn't recognise. It doesn't guess. That's deliberate, but someone then has to update the recipe.

---

## Method 2: The AI Agent

### The analogy

The agent is like an **experienced broker's assistant** sitting at the computer. Nobody gives them a checklist. They read each screen, understand the question, look up the answer in the applicant's file, and fill it in. When something odd happens, like an error message or an unexpected pop-up, they work out what to do.

### How it works

- The AI model reads the Scout's description of the current page ("these questions, these buttons") plus the truth file.
- It decides the answer to each question in context, for example:
  - "Insured Entity Type" + our data says `llc` → choose **"Limited Liability Company"** from the list
  - "Is more than 50% of receipts from liquor?" + our data says 10% → **No**
  - "How many years of experience do the owners have?" + our data says 7 → pick **"6 years or more"**
- It then tells the Scout to fill each answer in, checks the result, and moves on.

### What the agent handled that a checklist couldn't, from our real run

- It noticed an address suggestion had picked **the wrong city** (Lewiston, Idaho instead of Sacramento) and corrected it.
- It worked out that a confusing error, *"Policy period must be at least 12 months"* for a period that *was* exactly 12 months, came from a **time-zone mismatch**. Setting the browser to California time fixed it.
- It saw that **Next wasn't working** because one required question was unanswered, and found it.

### Strengths

- **Works on sites it has never seen.** No recipe needs to be written first.
- **Adapts** to reworded questions, new screens and unexpected pop-ups.
- **Explains itself.** In the demo video, every decision is captioned, e.g. *"truth.json says corporation_type = llc → Limited Liability Company"*.

### Limitations

- **Costs money per run.** Each quote uses AI processing. The estimate is somewhere between **$0.15 and $2.50 per quote**, depending on which AI model is used. That's a rough estimate we would measure properly before relying on it.
- **Slower and less predictable** than a recipe: it thinks at every step, and two runs may take slightly different paths.
- **Needs guardrails** for anything irreversible. We built these in: it won't click "Delete" or "Pay", won't answer a question it can't undo while exploring, and the final Submit is controlled by a setting.

> **Note on the demo:** in the "AI agent" showcase run, the AI was Claude working interactively through our tools. The next step is to run the same thing fully automatically through Anthropic's API, which needs an API key. The tools and the decisions are identical either way.

---

## Using the two methods

### Separately

| Situation | Use | Why |
| --- | --- | --- |
| A carrier we quote often and already have a recipe for | **Recipe** | Free, fast, identical every time |
| A carrier we've never automated | **Agent** | No setup needed; it reads the site as it goes |
| A one-off or rarely used carrier | **Agent** | Not worth writing a recipe |
| Anything that must be exactly repeatable for compliance | **Recipe** | Every answer traces back to a written rule |

### Together (the recommended setup)

Think of the recipe as the **fast lane** and the agent as the **expert on call**:

1. **Every quote starts with the recipe.** Most of the time it goes straight through: free and in minutes.
2. **If the recipe hits something it doesn't recognise,** such as a new question or a changed screen, it **hands over to the agent** instead of stopping.
3. **The agent handles the new situation,** and what it learns ("this new question maps to that data field") is **written back into the recipe as a new rule**.
4. **Next time, the recipe knows it too.** The system gets cheaper and more reliable the more it's used.

For a **brand-new carrier**, the agent does the first run, and that run is turned into the carrier's first recipe. From then on the carrier is served by the free, fast recipe.

```
            ┌───────────────┐   recognised    ┌──────────────┐
  quote ──► │ RECIPE (free) │ ──────────────► │  QUOTE ✓     │
  request   └───────┬───────┘                 └──────────────┘
                    │ something new
                    ▼
            ┌───────────────┐   solved        ┌──────────────┐
            │  AI AGENT     │ ──────────────► │  QUOTE ✓     │
            └───────┬───────┘                 └──────────────┘
                    │ what it learned
                    ▼
            new rule added to the recipe  →  next time it's free
```

---

## What we've proven so far

- **Carrier:** Pathpoint (demo environment), General Liability, restaurant in California
- **Result:** both methods returned the **same real quote**: Navigators, AM Best A+, $1M/$2M limits, **$11,333.26**
- **Speed:** recipe about **7 minutes**; agent about **8–9 minutes**
- **Accuracy:** 41 answers per run, each read back and confirmed. One answer defaulted to "No" by our house rule (a separate liquor-liability policy, not in our data). Nothing was guessed.
- **Evidence:** screen recordings of both runs, plus a side-by-side video, in `scout/showcase/` (copies in `C:\Users\DASLAPTOP\Videos\Scout showcase\`). Every run also leaves a full log of each answer and where it came from.

## Current limits and risks (honest list)

- **Tested on one carrier so far.** Other carriers will expose new situations. That's normal, and exactly what the agent + recipe loop is designed to absorb.
- **Carrier websites change.** The recipe stops safely when a site changes, and the agent is the planned fallback.
- **Data gaps.** If our truth file lacks an answer, the house rule is "No". That's safe for most eligibility questions but should be reviewed per carrier.
- **Submitting is a real action.** On live (non-demo) carrier sites, the final Submit should stay behind a setting, or a human approval, until we're confident.
- **Sign-in details** are kept in a local file that is never shown in logs or screens. For production they should move to a proper secrets store.

## Suggested next steps

1. **Automate the agent** through Anthropic's API (needs an API key), and measure the real cost per quote across the cheaper and more capable AI models.
2. **Build the hand-over:** recipe first, agent on anything unrecognised, and automatic updates to the recipe.
3. **Add a second carrier** to prove the approach generalises.
4. **Add a test set** of several applicants and carriers, so every improvement is checked against all of them.

---

## Glossary

| Term | Meaning |
| --- | --- |
| **Truth file** (`truth.json`) | The applicant's information in one structured file: the single source of answers |
| **Scout** | The component that reads a web page and operates it like a person (see, click, type, check) |
| **Recipe** | A written set of rules for one carrier: which question gets which answer. Run without AI |
| **Agent** | An AI that reads each page and decides the answers itself, using the Scout |
| **House rule ("default No")** | If a Yes/No question isn't covered by our data, answer No, and log that we did |
| **Guardrails** | Safety rules: never click Delete/Pay/Logout, never make a change that can't be undone while exploring, Submit only when allowed |

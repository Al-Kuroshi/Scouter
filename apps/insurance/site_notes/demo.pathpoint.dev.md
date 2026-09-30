# Pathpoint (demo.pathpoint.dev): notes for the LLM agent

Hints learned from the Pathpoint recipe and earlier runs. Pass them with
`python -m scout agent ... --notes apps/insurance/site_notes/demo.pathpoint.dev.md`.

## Flow
1. Login page: fill `q:email` with `pathpoint.username` and `q:password` with `pathpoint.password` (fill_secret), then click Sign in.
2. Dashboard: a "Got it" tip may cover the page. Click it first, then "Start submission".
3. "Let's start with the basics" (step 1 of 3):
   - Fill the business name.
   - Fill the address search box (street only, for example "1111 21st Street"). Picking the suggestion fills street, city, ZIP and state by itself. The fill result then lists them under `replaced_by`. Do not fill city, state or ZIP again.
   - Click "No thanks" if an AI-upload prompt appears.
   - Leave "Give us information about your client" empty.
   - Click "Enter".
4. Coverage (step 2 of 3): choose "GENERAL LIABILITY", then Next.
5. Business type (step 3 of 3): choose the vertical card (restaurant → "Restaurants", contractor → "Contractors", retail/services → "Retail & Services"), then "Start submission".
6. "Analyzing" / "Hold tight" / "Processing" screens: wait by calling observe. Don't click anything.
7. Class of business: pick the class whose label matches the business (a restaurant selling alcohol under 30% of receipts with table service → "Restaurant - With Sale of Alcoholic Beverages <30% of Annual Receipts - Table Service"). Then Next.
8. Application pages, in order: generalInformation, exposures, coverageDetails, eligibility. Answer everything on each page with one fill_many, then Next. The review page comes last.
9. Review page: check that there are no warnings (errors tool). Do **not** press Submit; call finish with status ready_to_submit.

## Answers
- Insured entity type options: Limited Liability Company, Corporation, Partnership, Individual, Other. "LLC" is matched automatically.
- Yes/No toggles: answer from the facts. Anything the facts don't cover is "No".
- Revenue, payroll and employee counts are plain numbers, without "$" or commas.
- "Requested policy period" and the requested limits are pre-filled: leave them.
- Tick "I don't have a target premium in mind" when it's asked.
- Activity checkbox lists (BBQ pits, hookah, live entertainment, ...): tick only what the facts list in `premises_activities`, otherwise "None of the above".
- Dates are MM/DD/YYYY; the fill tool converts ISO dates.

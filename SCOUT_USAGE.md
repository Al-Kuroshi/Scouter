# Running the Scout

The scout opens one web page, finds every interactable element on it (links, buttons, inputs, dropdowns, tabs, custom clickable divs and so on), and can interact with each one, recording before and after screenshots. This guide covers how to run it and what its two main options change.

## One-time setup

```bash
cd ~/OCR
source .venv/bin/activate
pip install -r scout/requirements.txt
playwright install chromium
sudo .venv/bin/playwright install-deps chromium   # system libraries, asks for your password
```

## Running it

Activate the venv, then pass a URL:

```bash
cd ~/OCR
source .venv/bin/activate
python scout/scout.py https://books.toscrape.com
```

The URL can be:

- a full URL: `https://example.com/page`
- a bare domain, which gets `https://` added: `example.com`
- a local HTML file: `scout/fixtures/test_page.html`

Results go to `scout/runs/<timestamp>_<host>/`. The script prints the path when it finishes.

## Modes at a glance

| Mode | Command | Finds elements | Clicks or types | Typical time |
| --- | --- | --- | --- | --- |
| Full (default) | `python scout/scout.py <url>` | All | Up to the first 150 | Minutes (about 1–4 s per interaction) |
| Scout only | `python scout/scout.py <url> --scout-only` | All | None | Seconds |
| Limited full run | `python scout/scout.py <url> --max-elements 20` | All | First 20 | About 1–2 min |

## Full mode (default)

The scout runs two phases:

1. **Discover.** It loads the page, closes cookie banners, scrolls to load lazy content, and takes a full-page screenshot. It then finds and classifies every interactable element.
2. **Interact.** It goes through the elements top to bottom and does the natural action for each one:
    - clicks links and buttons
    - types test text into inputs
    - picks options in dropdowns
    - toggles checkboxes
    - moves sliders

After each action it records what happened (navigation, modal opened, value changed, and so on), then resets the page before moving to the next element.

Full mode also records **revealed elements**: things that only appear after an interaction, like menu items or a modal's buttons. These are marked `revealed_by` and are not interacted with.

Guardrails apply in this mode. Delete/buy/logout-style buttons, POST form submits, `mailto:` links, disabled controls and file inputs are recorded but not used. Each one's reason is in `skip_reason`.

## `--scout-only`

```bash
python scout/scout.py https://en.wikipedia.org/wiki/Web_crawler --scout-only
```

This runs the **discover** phase only. The scout finds and classifies every element and saves its screenshots, but it never clicks, types or selects anything.

Use it when:

- you want a fast inventory of what's interactable on a page
- you're testing on a site where clicking things could have side effects
- you want to check detection quality before a long full run

What you get:

- `page.json` with every element: type, label, selectors, position, and `detected_by`, which lists the signals that found it
- `full_page.png` and `full_page_annotated.png`, the second with a numbered box on every element
- a crop of each element in `interactions/eNNN_crop.png`
- `report.html` listing every element

What you don't get:

- before and after screenshots
- outcomes
- revealed elements

## `--max-elements N`

```bash
python scout/scout.py https://books.toscrape.com --max-elements 20
```

This limits **how many elements are interacted with**, not how many are found. Discovery still records every element on the page. Only the first N, in page order from top to bottom, get interacted with.

- The default is 150.
- Elements past the limit stay in `page.json` with `"skip_reason": "max_elements"`.
- Guardrail-skipped elements (delete buttons, disabled controls and so on) still count toward N. So with `--max-elements 20`, slightly fewer than 20 may actually be interacted with.
- Elements with several actions produce several interactions. For example, a dropdown gets up to 3 options by default (`--select-options`).

Use it to:

- do a quick test run on a new site
- keep runs short on big pages; Wikipedia articles have 500+ links
- check the output format before committing to a long run

With `--scout-only` it has no practical effect, since nothing is interacted with. The flag only sets `skip_reason` on the elements past N.

## Combining options

```bash
# Quick look: first 10 elements, watch the browser do it
python scout/scout.py example.com --max-elements 10 --headed

# Inventory only, nothing clicked
python scout/scout.py example.com --scout-only

# Full run with a hard 5-minute cap
python scout/scout.py example.com --max-minutes 5

# Allow risky actions (only on a site you own)
python scout/scout.py localhost:3000 --allow-submit --allow-destructive
```

## Other options

| Option | Default | What it does |
| --- | --- | --- |
| `--max-minutes M` | 20 | Stops interacting when the whole run hits M minutes; unfinished elements get `skip_reason: time_budget` |
| `--headed` | off | Shows the browser window (needs WSLg under WSL) |
| `--select-options N` | 3 | How many options to try per dropdown |
| `--allow-submit` | off | Also presses submit buttons of POST forms |
| `--allow-destructive` | off | Also clicks delete / buy / logout-style controls |
| `--out DIR` | `scout/runs` | Where run folders are written |
| `--width`, `--height` | 1280, 800 | Browser viewport size |
| `--delay-ms` | 300 | Pause between interactions |
| `--settle-ms` | 1500 | How long to wait for the page to settle after each action |
| `--no-mark` | off | Skips saving the outlined copy of each before-screenshot |

Run `python scout/scout.py --help` for the full list.

## Reading the output

Open `report.html` from the run folder in a browser. For a quick look at the data:

```bash
python -c "import json; p = json.load(open('scout/runs/<run>/page.json')); print(p['summary'])"
```

The `summary` block gives counts of elements, interactions, skipped elements, errors and revealed elements, broken down by element type and by outcome.

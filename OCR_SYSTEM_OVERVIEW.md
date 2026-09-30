# OCR System — How It Works

Sep 23, 2026

## Overview

The project turns one web page into rows of text in a CSV. It opens a URL in Playwright, screenshots the whole page in viewport-sized slices, finds rectangular content blocks in each screenshot with OpenCV, runs a Donut vision model over each block, and appends one row per block to `output.csv`.

It is a single-URL, single-run script (about 650 lines of Python across 4 files). The target URL is hardcoded in `pipeline.py`. There is no crawling, link following, deduplication or run isolation yet.

The last run on the hardcoded spellrock.com article produced 3 screenshots, 8 cropped blocks and 8 CSV rows. Six rows are article headings such as "Used Vehicle Auctions Near Me" and two are empty.

## Architecture

`pipeline.py` is the orchestrator. It calls three stage modules in sequence, and the stages pass data to each other only through folders on disk.

```mermaid
flowchart LR
    U[TARGET_URL<br/>hardcoded] --> S[screenshotter.py<br/>Playwright]
    S -->|screenshot_N.png| F1[(screenshots/)]
    F1 --> B[box_detector.py<br/>OpenCV]
    B -->|crop PNGs| F2[(processed_screenshots/)]
    F2 --> O[ocr_processor.py<br/>Donut model]
    O -->|list of strings| P[pipeline.py<br/>append_to_csv]
    P --> C[(output.csv)]
```

Each stage reads a whole folder and writes a whole folder. Nothing on disk records which crop came from which screenshot, or where on the page it was, except the crop's filename.

| File | Role | Key entry point | Lines |
| --- | --- | --- | --- |
| `pipeline.py` | Orchestrates the 4 steps, writes the CSV | `main()`, `append_to_csv()` | 63 |
| `screenshotter.py` | Loads the page, scrolls, takes overlapping screenshots | `run_screenshotter(url, folder)` | 60 |
| `box_detector.py` | Finds content rectangles and saves them as crops | `run_box_detector(in, out)`, `ContentRectangleDetector` | 449 |
| `ocr_processor.py` | Loads Donut and extracts text from each crop | `run_ocr_on_folder(folder)` | 82 |

Each module also has an `if __name__ == "__main__"` block, so you can run a stage on its own for testing.

## Pipeline walkthrough

A run takes one URL through four steps, and the steps run strictly one after another.

1. **Screenshot** (`run_screenshotter`)
    - Launches Chromium with `headless=False` and a 1280×800 viewport.
    - Calls `goto(url, wait_until="domcontentloaded")`, then waits 1 s.
    - `scroll_page` scrolls down one viewport at a time with a 300 ms pause. It stops when `document.body.scrollHeight` stops growing, which triggers lazy-loaded content.
    - `take_overlapping_screenshots` steps down the page in increments of 700 px (800 viewport − 100 overlap). It takes `ceil(scrollHeight / 700)` viewport screenshots, `screenshot_1.png` … `screenshot_N.png`, with a 200 ms render wait before each. If the page fits in one viewport it takes a single full-page shot.
2. **Detect boxes** (`run_box_detector`)
    - Takes every image in `screenshots/` and runs `ContentRectangleDetector.detect_content_rectangles` on it (see Key components).
    - Crops each detected box with 3 px of padding and saves it as `<screenshot>_content<NN>_c<confidence>.png` in `processed_screenshots/`.
3. **OCR** (`run_ocr_on_folder`)
    - Loads `naver-clova-ix/donut-base-finetuned-cord-v2` from Hugging Face, on CUDA if available, otherwise CPU.
    - Globs `*.png` and `*.jpg`, runs greedy generation (`num_beams=1`) with task prompt `<s_cord-v2>`, strips EOS and pad tokens, and returns the non-empty strings.
4. **Save** (`append_to_csv`)
    - Writes one row per string as `url, extracted_text` and appends to `output.csv`. The header is written only when the file is new.

## Key components

### ContentRectangleDetector (box_detector.py)

The detector is purely visual: it looks for rectangular blocks in the pixels, not in the DOM. It converts the screenshot to grayscale and collects candidate rectangles from four methods.

| Method | Technique | Variants |
| --- | --- | --- |
| `_detect_by_edges` | Canny, 3×3 morphological close, external contours; keeps a contour if it fills >50% of its bounding box | Canny thresholds 30/90, 50/150, 80/200 |
| `_detect_by_contours` | Binary threshold, then external contours | Otsu, adaptive Gaussian (11, 2), adaptive mean (15, 3) |
| `_detect_by_patterns` | Morphological open with 40×1 and 1×40 kernels to find horizontal and vertical lines, combine, dilate 5×5 twice | one pass |
| `_detect_by_regions` | Gaussian blur, then connected components | fixed thresholds 50, 80, 110, 140, 170, plus inverted Otsu |

Every candidate must pass `_is_valid_size`:

- width ≥ 80 px and height ≥ 30 px
- area between 1,500 and 800,000 px²
- aspect ratio between 0.1 and 25

`_merge_and_filter` then shrinks the list:

1. Drops near-duplicates with IoU > 0.8.
2. Sorts top-to-bottom, left-to-right. It then drops any box whose overlap with an already-kept box covers more than 70% of either box, which removes nested boxes.
3. Drops any box within 10 px of the image edge. This removes browser chrome and blocks cut off by the viewport.

`_calculate_content_confidence` scores each remaining box. It must score at least 0.2 to be kept.

```latex
\text{conf} = 0.3\,\text{border} + 0.2\,\frac{\operatorname{var}(\text{roi})}{255} + 0.2\,\min\!\left(1, \frac{\text{area}}{10000}\right) + 0.15\,\text{aspect} + 0.15\,\text{structure}
```

The variance term is not normalised. Pixel variance can reach about 16,000, so divided by 255 it is usually far above 1. The final score is then clamped to 1.0. As a result almost every box scores 1.00, as every filename in `processed_screenshots/` shows, and the 0.2 threshold filters nothing in practice.

### Screenshotter (screenshotter.py)

| Setting | Value | Where |
| --- | --- | --- |
| Browser | Chromium, headed (`headless=False`) | `run_screenshotter` |
| Viewport | 1280×800 | `new_context` |
| Overlap between slices | 100 px (`OVERLAP_PX`) | module constant |
| Scroll pause / render pause | 300 ms / 200 ms | `scroll_page`, `take_overlapping_screenshots` |
| Load wait | `domcontentloaded` + 1 s, + 1 s after scrolling | `run_screenshotter` |

The overlap was added for later stitching, but nothing stitches the slices yet. A block that sits in the 100 px overlap can be cropped from two screenshots and OCR'd twice.

### OCR processor (ocr_processor.py)

The processor uses Donut (an OCR-free document transformer) fine-tuned on **CORD-v2, a receipt-parsing dataset**. It emits receipt field tags instead of plain text, so every CSV row looks like `<s_menu><s_nm> Used Car Auctions</s_total_price></s_total>`. Those tags are not stripped.

The model is reloaded on every call to `run_ocr_on_folder`, which is a multi-second cost per run. On CPU each crop takes several seconds to process.

## Setup and running

The project won't run on this machine as it is. The `.venv` holds only pip 24.0, and no Playwright browsers or Hugging Face models are cached. The existing screenshots and CSV were produced somewhere else.

`requirements.txt` has two problems:

- It is saved as **UTF-16 LE with CRLF** line endings, which looks like a Windows `pip freeze > requirements.txt`. `pip install -r` on Linux may fail to parse it, so convert it to UTF-8 first.
- It pins `torch-vision==0.1.6.dev0`, an unrelated legacy package. The real package is `torchvision`, and nothing in the code imports it, so drop it.

The packages the code actually imports:

| Package | Pinned version | Used by |
| --- | --- | --- |
| playwright | 1.54.0 | screenshotter |
| opencv-python | 4.12.0.88 | box_detector |
| numpy | 2.2.6 | box_detector |
| torch | 2.8.0 | ocr_processor |
| transformers | 4.55.2 | ocr_processor |
| sentencepiece | 0.2.1 | Donut tokenizer |
| pillow | 11.0.0 | ocr_processor |
| pandas | 2.3.1 | pipeline |

To set it up and run it:

```bash
source .venv/bin/activate
iconv -f UTF-16LE -t UTF-8 requirements.txt | tr -d '\r' | sed '1s/^\xEF\xBB\xBF//' | grep -v torch-vision > requirements.utf8.txt
pip install -r requirements.utf8.txt
playwright install chromium
python pipeline.py
```

- The first run downloads the Donut model, about 800 MB.
- `headless=False` needs a display. Under WSL that means WSLg, or you can switch it to headless.
- Stale files are never cleared: `screenshots/` and `processed_screenshots/` are not emptied between runs, and `output.csv` keeps growing.
- To change the target, edit `TARGET_URL` in `pipeline.py`. There is no CLI argument or config file.

## Inputs, outputs and data formats

The only input is a URL, and the only durable output is a two-column CSV. All the useful intermediate data, such as box coordinates and which screenshot a crop came from, is discarded.

| Stage | Input | Output | Format |
| --- | --- | --- | --- |
| Screenshot | URL string | `screenshots/screenshot_{i}.png` | 1280×800 PNG, `i` from 1 |
| Detect | folder of images | `processed_screenshots/{stem}_content{NN}_c{conf}.png` | PNG crop, +3 px padding |
| Detection dict (in memory only) | — | `id, x, y, width, height, area, aspect_ratio, confidence` | Python dict, thrown away after cropping |
| OCR | folder of crops | `List[str]` | Donut CORD tag string |
| Save | URL + list | `output.csv` | `url, extracted_text`, appended |

A sample of the current output:

```csv
url,extracted_text
https://spellrock.com/articles/government-seized-vehicles-1039/?utm_source=...,<s_menu><s_nm> Used Vehicle Auctions Near Me</s_nm></s_total>
https://spellrock.com/articles/government-seized-vehicles-1039/?utm_source=...,<s_menu><s_nm> Government Seized Cars for Sale Online</s_total>
https://spellrock.com/articles/government-seized-vehicles-1039/?utm_source=...,<s_menu><s_nm>
```

Three things are lost between stages:

- **Order.** `Path.glob` and `iterdir` return files in arbitrary order, so CSV rows don't follow reading order.
- **Position.** A block's page-level y position would be `(i−1)×700 + y`, but neither `i` nor `y` reaches the CSV.
- **Provenance.** The CSV has no screenshot name, crop file, confidence, timestamp or run id.

## Integration notes for the Playwright crawler

The crawler should own the browser and call detection and OCR as in-process functions per page. The current folder-to-folder handoff can't tell pages apart, and it reloads the model every time.

### Proposed shape

```mermaid
flowchart LR
    Q[URL frontier<br/>queue + seen set] --> W[Crawler worker<br/>shared browser context]
    W -->|links| Q
    W -->|screenshots in memory| D[Box detector<br/>np.ndarray in]
    D -->|crops + coords| O[OCR service<br/>model loaded once]
    O --> R[(results store<br/>one row per block)]
```

### Interface points to change

| Current code | Problem for a crawler | Change |
| --- | --- | --- |
| `run_screenshotter(url, folder)` | Launches and closes a browser per URL; headed | Take a `page` or `context` argument; run headless; return the image bytes and scroll offsets |
| `run_box_detector(in, out)` | Folder-based, loses coordinates | Call `ContentRectangleDetector().detect_content_rectangles(img)` directly and keep the dicts |
| `run_ocr_on_folder(folder)` | Reloads Donut per call, drops file names | Load the processor and model once at startup; expose `ocr(image) -> str` |
| `append_to_csv(file, url, texts)` | 2 columns, no provenance | Write `url, crawl_ts, shot_index, page_y, x, w, h, confidence, text` |
| `TARGET_URL` constant | Single hardcoded page | Seed list plus a frontier with domain, depth and robots rules |

### Fix before building on it

- [ ] Replace the Donut CORD-v2 receipt model with a general OCR engine such as Tesseract, PaddleOCR, docTR or TrOCR, or at least strip the `<s_…>` tags.
- [ ] Normalise the variance term in `_calculate_content_confidence` so confidence means something.
- [ ] Deduplicate blocks from the 100 px overlap, either by page-y coordinate or by text hash.
- [ ] Use a fresh output directory per page or run, or keep everything in memory.
- [ ] Re-encode `requirements.txt` as UTF-8 and remove `torch-vision`.
- [ ] Remove the unused `import json` in `box_detector.py`.

### Crawler-side opportunities

Playwright already has the DOM, so the crawler can take `page.inner_text()` and element bounding boxes for free. OCR is then needed only for text inside images, canvas, video frames or ads. Comparing DOM text with OCR text on the same region is also a cheap accuracy check.

Other things to handle on the crawler side:

- `document.body.scrollHeight` can be 0 or wrong on pages that scroll an inner container. Use `document.documentElement.scrollHeight` or measure the scroller.
- Sticky headers and cookie banners appear in every screenshot slice and get cropped repeatedly. Hide them with injected CSS before screenshotting.
- The target pages are ad-network landers (`utm_*`, `network_code`, `rsoc`). Plan for redirects, consent walls and bot detection, and record the final URL as well as the requested one.
- GPU memory limits OCR throughput, so run OCR as a single worker fed by a queue while several browser workers crawl.

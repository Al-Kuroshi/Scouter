"""Renders the visual test pages, runs visual detection on the screenshots, and checks the controls found.

    python -m tests.test_visual_fixtures        (or: python -m pytest tests)
"""
import asyncio
import io
import sys

from PIL import Image
from playwright.async_api import async_playwright

from scout import paths
from scout.page import page_scout  # noqa: F401  (sets LD_LIBRARY_PATH for Chromium where needed)
from scout.vision import visual_detect

EXPECTED = {
    "visual_canvas.html": "text_field text_field dropdown date_field radio radio checkbox checkbox button button",
    "visual_divs.html": "text_field dropdown radio radio button",
    "visual_canvas_app.html": "text_field text_field radio radio checkbox button",
}


async def _screens():
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        page = await browser.new_page(viewport={"width": 1280, "height": 800})
        shots = {}
        for name in EXPECTED:
            await page.goto((paths.FIXTURES / name).as_uri())
            await page.wait_for_timeout(500)
            shots[name] = Image.open(io.BytesIO(await page.screenshot(full_page=True)))
        await browser.close()
        return shots


def run():
    failures = []
    for name, img in asyncio.run(_screens()).items():
        got = " ".join(c["kind"] for c in visual_detect.detect(img))
        ok = got == EXPECTED[name]
        print(f"{'ok  ' if ok else 'FAIL'} {name:24} {got}")
        if not ok:
            failures.append(f"{name}: expected {EXPECTED[name]!r}, got {got!r}")
    return failures


def test_visual_fixtures():
    assert not run()


if __name__ == "__main__":
    sys.exit(1 if run() else 0)

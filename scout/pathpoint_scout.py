#!/usr/bin/env python3
"""Logs in to the Pathpoint demo, opens Submissions -> "CRAWL PROBE DO NOT QUOTE", then scouts that page.

Credentials are read from scout/credentials.json (see the "pathpoint" entry).
The scout runs in scout-only mode: it finds and classifies every element but clicks nothing.

    python scout/pathpoint_scout.py
    python scout/pathpoint_scout.py --headed          # watch it
    python scout/pathpoint_scout.py --credentials path/to/credentials.json

For the full interactive run, use pathpoint_full_run.py.
"""
import argparse
import asyncio
import json
import re
import sys
import time
from pathlib import Path

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import async_playwright

import scout as scout_mod
from scout import Scout, short_error

HERE = Path(__file__).resolve().parent
SUBMISSIONS = re.compile(r"submissions", re.I)
TARGET = re.compile(r"crawl probe do not quote", re.I)


def load_credentials(path):
    try:
        creds = json.loads(Path(path).read_text(encoding="utf-8"))["pathpoint"]
    except FileNotFoundError:
        sys.exit(f"error: credentials file not found: {path}")
    except (KeyError, json.JSONDecodeError) as e:
        sys.exit(f"error: {path} needs a \"pathpoint\" entry with login_url, username and password ({e})")
    if not creds.get("username") or not creds.get("password"):
        sys.exit(f"error: fill in username and password in {path}")
    return creds


async def click_by_text(page, pattern, what, timeout=15_000):
    """Clicks the first visible button, link, tab or text matching pattern."""
    candidates = [
        page.get_by_role("button", name=pattern),
        page.get_by_role("link", name=pattern),
        page.get_by_role("tab", name=pattern),
        page.get_by_role("menuitem", name=pattern),
        page.get_by_text(pattern),
    ]
    deadline = time.monotonic() + timeout / 1000
    while time.monotonic() < deadline:
        for loc in candidates:
            try:
                for i in range(await loc.count()):
                    item = loc.nth(i)
                    if await item.is_visible():
                        await item.click(timeout=5000)
                        print(f"  clicked {what}")
                        return
            except PlaywrightError:
                continue
        await page.wait_for_timeout(500)
    raise RuntimeError(f"could not find {what} on {page.url}")


async def settle(page, ms=8000):
    try:
        await page.wait_for_load_state("networkidle", timeout=ms)
    except PlaywrightError:
        pass
    await page.wait_for_timeout(1000)


class PathpointScout(Scout):
    """Scout that logs in and navigates before scouting, instead of opening a URL directly."""

    def __init__(self, args, creds):
        super().__init__(args)
        self.creds = creds
        self.steps_dir = self.run_dir / "steps"

    async def _shot(self, name):
        self.steps_dir.mkdir(parents=True, exist_ok=True)
        await self.page.screenshot(path=str(self.steps_dir / f"{name}.png"))

    async def _log_in_and_navigate(self):
        page = self.page
        print(f"Logging in at {self.creds['login_url']}")
        await page.goto(self.creds["login_url"], wait_until="domcontentloaded")
        await settle(page)
        await self._shot("1_login")

        await page.locator("form input:not([type=password]):not([type=hidden])").first.fill(self.creds["username"])
        await page.locator("form input[type=password]").first.fill(self.creds["password"])
        await page.locator("form button[type=submit]").first.click()
        try:
            await page.wait_for_url(lambda u: "/login" not in u, timeout=20_000)
        except PlaywrightError:
            await self._shot("2_login_failed")
            raise RuntimeError("still on the login page after signing in; check the credentials "
                               f"(screenshot: {self.steps_dir / '2_login_failed.png'})")
        await settle(page)
        print(f"  logged in, now at {page.url}")
        await self._shot("2_logged_in")
        await self._dismiss_overlays(record=True)   # e.g. the "AI-assisted submissions" welcome dialog

        await click_by_text(page, SUBMISSIONS, '"Submissions"')
        await settle(page)
        await self._dismiss_overlays(record=True)
        await self._shot("3_submissions")

        before = page.url
        await click_by_text(page, TARGET, '"CRAWL PROBE DO NOT QUOTE"')
        try:
            await page.wait_for_url(lambda u: u != before, timeout=15_000)
        except PlaywrightError:
            print("  note: the URL did not change after clicking; scouting the page as it is")
        await settle(page)
        await self._shot("4_target")
        print(f"  target page: {page.url}")

    async def _load(self, url, first=False):
        # The first "load" is the page we navigated to ourselves: don't goto, just prepare it.
        if first:
            await self._settle(self.args.load_settle_ms)
            await self._dismiss_overlays(record=True)
            await self._scroll_through()
            await self.page.wait_for_timeout(300)
            return
        await super()._load(url, first)

    async def run(self):
        self.shots.mkdir(parents=True, exist_ok=True)
        started = time.monotonic()
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=not self.args.headed)
            self.context = await browser.new_context(
                viewport={"width": self.args.width, "height": self.args.height},
                accept_downloads=True,
                ignore_https_errors=True,
            )
            await self._setup_page()
            try:
                await self._log_in_and_navigate()
                self.url = self.page.url
                await self._scout()
                if not self.args.scout_only:
                    await self._interact_all(started)
            except KeyboardInterrupt:
                print("\nInterrupted; writing what we have.")
            finally:
                self._finish(time.monotonic() - started)
                await browser.close()


def run_cli(scout_only, description, default_deny=""):
    """Shared entry point. Unrecognised options (e.g. --max-elements 20) are passed to the scout."""
    ap = argparse.ArgumentParser(description=description,
                                 epilog="Any other option is passed to scout.py, e.g. --max-elements 20 --max-minutes 10.")
    ap.add_argument("--credentials", default=str(HERE / "credentials.json"))
    ap.add_argument("--out", default=str(HERE / "runs"))
    opts, passthrough = ap.parse_known_args()

    creds = load_credentials(opts.credentials)
    argv = [creds["login_url"], "--out", opts.out] + (["--scout-only"] if scout_only else [])
    if default_deny and "--deny" not in passthrough:
        argv += ["--deny", default_deny]
    args = scout_mod.parse_args(argv + passthrough)
    try:
        asyncio.run(PathpointScout(args, creds).run())
    except (PlaywrightError, RuntimeError) as e:
        print(f"error: {short_error(e)}", file=sys.stderr)
        return 1
    return 0


def main():
    return run_cli(scout_only=True, description=__doc__.splitlines()[0])


if __name__ == "__main__":
    sys.exit(main())

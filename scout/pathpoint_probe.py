#!/usr/bin/env python3
"""Logs in, opens "CRAWL PROBE DO NOT QUOTE", goes to one of its edit forms and PROBES every form field.

Probing finds out how each field really behaves (plain text, autocomplete, searchable dropdown,
date picker, multi-select, toggle...) by focusing it, typing, leaving without choosing, and picking
an option, with a screenshot per step. After each field, every value on the form is put back to what
it was; at the end the page is reloaded and all fields are compared with their original values.

Every control is probed (hover, click, type, Escape, choose, leave). Buttons whose label matches the
Pathpoint skip-words (submit, save, continue, bind...) are never clicked. Choices that couldn't be undone
(answering an unanswered Yes/No, filling an empty list-only field) are never made.

    python scout/pathpoint_probe.py                           # General Information form
    python scout/pathpoint_probe.py --form coverageDetails
    python scout/pathpoint_probe.py --form exposures --headed

Forms: classOfBusiness, subcontractors, generalInformation, exposures, coverageDetails
"""
import argparse
import asyncio
import sys
from pathlib import Path

from playwright.async_api import Error as PlaywrightError

import scout as scout_mod
from pathpoint_full_run import PATHPOINT_DENY
from pathpoint_scout import PathpointScout, load_credentials, settle
from scout import short_error

HERE = Path(__file__).resolve().parent
FORMS = ["classOfBusiness", "subcontractors", "generalInformation", "exposures", "coverageDetails"]


class PathpointFormProbe(PathpointScout):
    def __init__(self, args, creds, form):
        super().__init__(args, creds)
        self.form = form

    async def _log_in_and_navigate(self):
        await super()._log_in_and_navigate()             # ends on .../edit/review
        base = self.page.url.split("?")[0].rsplit("/", 1)[0]
        target = f"{base}/{self.form}"
        print(f"Opening the {self.form} form: {target}")
        await self.page.goto(target, wait_until="domcontentloaded")
        await settle(self.page)
        await self._dismiss_overlays(record=True)
        await self._shot("5_form")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0],
                                 epilog="Any other option is passed to scout.py, e.g. --max-minutes 10.")
    ap.add_argument("--form", default="generalInformation", choices=FORMS)
    ap.add_argument("--credentials", default=str(HERE / "credentials.json"))
    ap.add_argument("--out", default=str(HERE / "runs"))
    opts, passthrough = ap.parse_known_args()

    creds = load_credentials(opts.credentials)
    deny = [] if "--deny" in passthrough else ["--deny", PATHPOINT_DENY]
    args = scout_mod.parse_args([creds["login_url"], "--out", opts.out, "--probe",
                                 "--max-minutes", "30"] + deny + passthrough)
    try:
        asyncio.run(PathpointFormProbe(args, creds, opts.form).run())
    except (PlaywrightError, RuntimeError) as e:
        print(f"error: {short_error(e)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

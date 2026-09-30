#!/usr/bin/env python3
"""Logs in to the Pathpoint demo, opens Submissions -> "CRAWL PROBE DO NOT QUOTE", then runs a FULL scout.

Same login and navigation as pathpoint_scout.py, but after discovering every element it
interacts with each one (clicks, types, selects), records before/after screenshots and the
outcome, and resets the page between interactions (go back, or reload the submission URL,
which works because the browser session stays logged in).

Pathpoint-specific guardrails are on by default: anything labelled with the words in
PATHPOINT_DENY is recorded but never clicked, on top of the scout's usual delete/pay/logout list.

    python scout/pathpoint_full_run.py                          # full run
    python scout/pathpoint_full_run.py --max-elements 10        # first 10 elements only
    python scout/pathpoint_full_run.py --headed --max-minutes 5
    python scout/pathpoint_full_run.py --deny "submit,bind"     # replace the default deny list
"""
import sys

from pathpoint_scout import run_cli

# Words that could change the submission or move it forward in the workflow.
PATHPOINT_DENY = ",".join([
    "submit", "bind", "quote", "request", "approve", "decline", "withdraw", "archive",
    "duplicate", "copy", "issue", "sign", "e-sign", "save", "publish", "assign", "invite",
    "upload", "confirm", "continue",
])


def main():
    return run_cli(scout_only=False, description=__doc__.splitlines()[0], default_deny=PATHPOINT_DENY)


if __name__ == "__main__":
    sys.exit(main())

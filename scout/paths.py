"""Where Scout reads its configuration and writes its output. Each can be overridden with an environment variable."""
import os
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
OUTPUT = Path(os.environ.get("SCOUT_OUTPUT", REPO / "output"))          # everything a run writes (git-ignored)
RUNS = OUTPUT / "runs"                                                  # Page Scout reports
SESSIONS = OUTPUT / "sessions"                                          # live browser sessions (logs, screenshots)
CREDENTIALS = Path(os.environ.get("SCOUT_CREDENTIALS", REPO / "config" / "credentials.json"))
BENCHMARKS = REPO / "benchmarks" / "visual"                             # visual-detection benchmark screens
FIXTURES = REPO / "tests" / "fixtures"                                  # local test pages

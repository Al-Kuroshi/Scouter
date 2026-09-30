"""Scout: lets any AI agent or program read and complete web forms.

    scout.page    Page Scout: map one page (elements, labels, what each control does) into a report
    scout.vision  the visual fallback: OCR (RapidOCR) and OpenCV shape detection of form controls
    scout.tools   Live Browser Tools: a browser session driven one call at a time (observe / fill / click)
    scout.llm     an OpenRouter LLM that drives the Live Browser Tools

Command line: python -m scout <command> ...   (python -m scout  lists the commands)
"""

import os as _os
from pathlib import Path as _Path


def _load_dotenv(path=_Path(__file__).resolve().parent.parent / ".env"):
    """KEY=value lines from the repo's .env (git-ignored) into the environment; real env vars win."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.removeprefix("export ").strip(), value.strip().strip("'\"")
        if key and value and key not in _os.environ:
            _os.environ[key] = value


_load_dotenv()


def __getattr__(name):                     # `from scout import BrowserSession` without importing it eagerly
    if name == "BrowserSession":
        from scout.tools.browser_tools import BrowserSession
        return BrowserSession
    if name == "detect":
        from scout.vision.visual_detect import detect
        return detect
    raise AttributeError(name)

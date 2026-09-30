"""python -m scout <command> [args...]"""
import runpy
import sys

COMMANDS = {
    "page":       ("scout.page.page_scout",      "map one page: python -m scout page <url> [--scout-only] [--visual] [--headed]"),
    "session":    ("scout.tools.session_server", "start a live browser session server: python -m scout session [--headed] [--port 8765]"),
    "call":       ("scout.tools.agent_cli",      "call one tool on the running session: python -m scout call observe | fill <qid> <value> | click <id> ..."),
    "agent":      ("scout.llm.agent",            "let an OpenRouter LLM drive a session: python -m scout agent <url> --task \"...\" [--facts f.json]"),
    "openrouter": ("scout.llm.openrouter",       "OpenRouter helpers: python -m scout openrouter models | key | ping"),
    "detect":     ("scout.vision.visual_detect", "find form controls in a screenshot: python -m scout detect <image.png>"),
    "usage":      ("scout.usage",                "LLM token + cost ledger: python -m scout usage [--by run|model|day|source] [--last N] [--account]"),
    "bench":      ("scout.vision.bench",         "visual-detection benchmark: python -m scout bench score [--details] | capture <url>..."),
}


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in COMMANDS:
        print("usage: python -m scout <command> [args...]\n")
        for name, (_, help_) in COMMANDS.items():
            print(f"  {name:11} {help_}")
        return 0 if len(sys.argv) < 2 else 2
    module = COMMANDS[sys.argv[1]][0]
    sys.argv = [f"scout {sys.argv[1]}"] + sys.argv[2:]
    runpy.run_module(module, run_name="__main__", alter_sys=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())

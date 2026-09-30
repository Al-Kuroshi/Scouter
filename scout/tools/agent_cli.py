#!/usr/bin/env python3
"""Calls one tool on the running session server and prints the result.

    python -m scout call goto https://example.com
    python -m scout call observe
    python -m scout call fill q:named-insured "The Morning Fork"
    python -m scout call fill q:serves-alcohol true
    python -m scout call fill_secret q:password config/credentials.json pathpoint.password
    python -m scout call click a:continue          (or: click "Continue")
    python -m scout call errors | text | shutdown
    add --json to print the raw result; SCOUT_PORT=<port> if the session runs on another port
"""
import json
import os
import socket
import sys


def call(cmd, args, port=None):
    port = port or int(os.environ.get("SCOUT_PORT", 8765))    # match `python -m scout session --port`
    with socket.create_connection(("127.0.0.1", port), timeout=600) as s:
        s.sendall((json.dumps({"cmd": cmd, "args": args}) + "\n").encode())
        buf = b""
        while not buf.endswith(b"\n"):
            chunk = s.recv(1 << 20)
            if not chunk:
                break
            buf += chunk
    return json.loads(buf)


def main(argv):
    raw = "--json" in argv
    argv = [a for a in argv if a != "--json"]
    if not argv:
        print(__doc__)
        return 1
    cmd, rest = argv[0], argv[1:]
    args = {}
    if cmd == "goto":
        args = {"url": rest[0]}
    elif cmd == "fill":
        value = rest[1]
        if value.lower() in ("true", "false"):
            value = value.lower() == "true"
        args = {"qid": rest[0], "value": value}
        if "--search" in rest:
            i = rest.index("--search")
            args["search"] = rest[i + 1]
            rest = rest[:i] + rest[i + 2:]
        if len(rest) > 2:
            args["context"] = rest[2:]
    elif cmd == "fill_secret":
        args = {"qid": rest[0], "creds_file": rest[1], "key_path": rest[2], "typed": "--typed" in rest}
    elif cmd in ("click_field",):
        args = {"qid": rest[0]}
    elif cmd == "screenshot":
        args = {"name": rest[0]} if rest else {}
    elif cmd == "narrate":
        args = {"text": " ".join(rest)}
    elif cmd == "set_timezone":
        args = {"timezone_id": rest[0]}
    elif cmd == "eval_js":                               # development: python -m scout call eval_js "() => document.title"
        args = {"js": " ".join(rest)}
    elif cmd == "click":
        args = {"target": " ".join(rest)}
    res = call(cmd, args)
    if raw or "text" not in res:
        print(json.dumps(res, indent=2, ensure_ascii=False, default=str)[:20000])
    else:
        print(res["text"])
        extra = {k: v for k, v in res.items() if k not in ("text", "questions", "actions", "headings", "messages")}
        if cmd != "observe" and extra:
            print(json.dumps(extra, ensure_ascii=False, default=str)[:3000])
    return 0 if res.get("ok") else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

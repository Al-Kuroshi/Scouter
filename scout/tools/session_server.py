#!/usr/bin/env python3
"""Keeps one BrowserSession alive and serves tool calls over a local socket (one JSON object per line).

    python -m scout session [--headed] [--port 8765]      # start (leave running)
    python -m scout call observe                            # then call tools from anywhere
"""
import argparse
import asyncio
import json
import traceback

from playwright.async_api import async_playwright

from scout.tools.browser_tools import BrowserSession

TOOLS = {"goto", "observe", "fill", "fill_secret", "click", "errors", "text", "set_timezone"}


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--video", help="record a video into this folder")
    ap.add_argument("--narrator", help="show the showcase overlay with this name in captions")
    opts = ap.parse_args()
    stop = asyncio.Event()
    async with async_playwright() as p:
        session = BrowserSession(headed=opts.headed, video_dir=opts.video, narrator=opts.narrator)
        info = await session.start(p)
        lock = asyncio.Lock()

        async def handle(reader, writer):
            try:
                req = json.loads(await reader.readline())
                cmd, args = req.get("cmd"), req.get("args") or {}
                if cmd == "reload_code":
                    # Development: load edited probe/browser_tools code into the running session.
                    import importlib
                    from scout.page import probe
                    from scout.tools import browser_tools
                    importlib.reload(probe)
                    importlib.reload(browser_tools)
                    session.__class__ = browser_tools.BrowserSession
                    session.prober.__class__ = probe.Prober
                    resp = {"ok": True, "text": "reloaded probe.py and browser_tools.py"}
                elif cmd == "eval_js":
                    # Development: run a JS expression in the page (e.g. to inspect a widget's DOM). Local socket only.
                    resp = {"ok": True, "result": await session.page.evaluate(args["js"])}
                elif cmd == "shutdown":
                    resp = {"ok": True, "text": "shutting down"}
                    stop.set()
                elif cmd.startswith("_") or cmd in ("start", "close") or not callable(getattr(session, cmd, None)):
                    resp = {"ok": False, "error": f"unknown command {cmd}"}
                else:
                    async with lock:
                        resp = await getattr(session, cmd)(**args)
            except Exception as e:                            # report, keep serving
                resp = {"ok": False, "error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc()[-1500:]}
            writer.write((json.dumps(resp, ensure_ascii=False, default=str) + "\n").encode())
            await writer.drain()
            writer.close()

        server = await asyncio.start_server(handle, "127.0.0.1", opts.port, limit=2 ** 24)
        print(f"session server on 127.0.0.1:{opts.port}; session dir {info['session_dir']}", flush=True)
        async with server:
            await stop.wait()
        closed = await session.close()
        print(f"closed; video: {closed.get('video')}", flush=True)


if __name__ == "__main__":
    asyncio.run(main())

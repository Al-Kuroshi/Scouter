#!/usr/bin/env python3
"""Autopilot: fills a site for a business without anyone driving it. Explores once with the LLM agent, writes a
recipe from that run, then replays the recipe (no LLM); repairs itself when a replay fails.

    python -m apps.insurance.autopilot --url https://demo.pathpoint.dev/login --credentials pathpoint \\
        --name pathpoint_auto --business morning_fork

  no recipe yet      explore (LLM agent) -> write the recipe from that run -> replay it to prove it works
  recipe exists      replay it (the AI answerer fills in any question the recipe has no rule for)
  replay fails       explore again for this business -> rewrite the recipe from all runs so far -> replay

Every step's output goes to output/autopilot/<name>/<time>_<business>/ (agent log, recipe versions, replays).
Final submissions are never made: runs stop at ready_to_submit.
"""
import argparse
import datetime
import json
import re
import subprocess
import sys
from pathlib import Path

from apps.insurance.recipe_runner import HERE
from scout import paths

PY = sys.executable


def run(cmd, log):
    """Runs a module in a subprocess, teeing its output to `log`; returns the output."""
    print(f"  $ {' '.join(cmd[2:])}")
    with open(log, "w", encoding="utf-8") as f:
        p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, cwd=paths.REPO)
        f.write(p.stdout)
    return p.stdout


def explore(o, facts, out):
    task = (f"Log in with the credential keys {o.credentials}.username and {o.credentials}.password. " if o.credentials else "") + \
           (o.task or "Complete every page of the application for this business from the facts, until the page where "
                      "it would be submitted. Do not submit; finish with status ready_to_submit there.")
    cmd = [PY, "-m", "scout.llm.agent", o.url, "--facts", str(facts), "--max-turns", str(o.max_turns), "--task", task]
    for n in o.notes or []:
        cmd += ["--notes", n]
    if o.video:
        cmd += ["--video", str(out / "video"), "--narrator", "LLM explorer"]
    text = run(cmd, out / "explore.log")
    lines = text.splitlines()
    start = max((i for i, l in enumerate(lines) if l == "{"), default=None)   # the agent prints its result last
    try:
        result = json.loads("\n".join(lines[start:])) if start is not None else {"status": "error"}
    except json.JSONDecodeError:
        result = {"status": "error"}
    session = Path(result["log"]).parent if result.get("log") else None
    print(f"  explore: {result.get('status')} ({result.get('usage', {}).get('calls', '?')} LLM calls) {result.get('summary', '')[:120]}")
    return result.get("status") in ("ready_to_submit", "done"), session


def write(o, runs, recipe_path, out):
    cmd = [PY, "-m", "apps.insurance.recipe_writer", "--name", o.name, "--out", str(recipe_path)]
    for s, b in runs:
        cmd += ["--run", f"{s}:{b}"]
    if o.ai:
        cmd += ["--ai", "openrouter"]
    print("  " + run(cmd, out / "write.log").strip().replace("\n", "\n  "))


def replay(o, recipe_path, out, tag):
    cmd = [PY, "-m", "apps.insurance.recipe_runner", str(recipe_path), "facts", "--business", o.business,
           "--resume", "never", "--max-minutes", "30", "--ai-fallback", "openrouter"]
    text = run(cmd, out / f"replay_{tag}.log")
    status = next((l for l in reversed(text.splitlines()) if re.match(r"^(READY_TO_SUBMIT|COMPLETED|STOPPED|FAILED)", l)), "no status")
    wrong = [l.strip() for l in text.splitlines() if l.strip().startswith("✗")]
    print(f"  replay: {status}" + (f" ({len(wrong)} answers not confirmed)" if wrong else ""))
    return status.startswith(("READY_TO_SUBMIT", "COMPLETED")), status


def main(argv):
    ap = argparse.ArgumentParser(description="Explore once, write the recipe, replay; repair on failure.")
    ap.add_argument("--url", required=True, help="the site's start page (its login page)")
    ap.add_argument("--name", required=True, help="recipe name (apps/insurance/recipes/<name>.json)")
    ap.add_argument("--business", required=True)
    ap.add_argument("--credentials", help="credentials.json prefix for the site's login (e.g. pathpoint)")
    ap.add_argument("--task", help="what to do on the site (default: complete the application, stop before submitting)")
    ap.add_argument("--notes", action="append", help="optional site notes for the agent")
    ap.add_argument("--max-turns", type=int, default=90)
    ap.add_argument("--ai", action="store_true", help="let the recipe writer ask the LLM for rules the facts don't give")
    ap.add_argument("--video", action="store_true", help="record the exploration")
    o = ap.parse_args(argv)
    recipe_path = HERE / "recipes" / f"{o.name}.json"
    out = paths.OUTPUT / "autopilot" / o.name / f"{datetime.datetime.now():%Y%m%d-%H%M%S}_{o.business}"
    out.mkdir(parents=True, exist_ok=True)
    facts = out / "facts.json"
    facts.write_text(subprocess.run([PY, "-m", "apps.insurance.facts", "export", o.business], capture_output=True,
                                    text=True, cwd=paths.REPO).stdout)
    runs = []
    if recipe_path.exists():
        runs = [(r["session"], r["business"]) for r in json.loads(recipe_path.read_text()).get("generated_from", {}).get("runs", [])]
        print(f"replaying {recipe_path.name} for {o.business}")
        ok, status = replay(o, recipe_path, out, "1")
        if ok:
            print(f"DONE: {status}")
            return 0
        print(f"replay failed ({status}); exploring {o.business} to repair the recipe")
    else:
        print(f"no recipe {recipe_path.name}: exploring {o.url} for {o.business}")
    explored, session = explore(o, facts, out)
    if not explored or not session:
        print("FAILED: the exploration did not complete the application; see " + str(out / "explore.log"))
        return 1
    runs = [r for r in runs if r[1] != o.business] + [(str(session), o.business)]
    if recipe_path.exists():
        (out / "recipe_before.json").write_text(recipe_path.read_text())
    write(o, runs, recipe_path, out)
    (out / "recipe_after.json").write_text(recipe_path.read_text())
    ok, status = replay(o, recipe_path, out, "2")
    print(("DONE: " if ok else "FAILED: recipe written but its replay failed: ") + status)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

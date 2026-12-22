"""Asks a headless Claude Code about the recorded events, through the MCP server: one run for each event.

`python -m evaluation.with_claude_code MODEL DIR claude` writes the answers to DIR; `python -m evaluation DIR` scores
them. Claude Code signs in by itself. It gets the prompt of the Claude writer, the four tools and nothing else.

This is not the path through the API. It shares the prompt, the tools and the checker with it, but not the loop.
"""

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import uvicorn

from copilot.claude import ANSWER, SYSTEM
from evaluation.cases import CASES
from evaluation.replay import app

HERE = Path(__file__).parents[1]
PORT = 7461
TOOLS = [f"mcp__ballast__{name}" for name in ("list_events", "read_event", "read_telemetry", "try_curve")]


def main() -> None:
    model, out, claude = sys.argv[1], Path(sys.argv[2]).resolve(), sys.argv[3:]
    out.mkdir(parents=True, exist_ok=True)
    config = uvicorn.Config(app({c.event_id: c.book() for c in CASES}), host="127.0.0.1", port=PORT, log_level="error")
    replay = uvicorn.Server(config)
    threading.Thread(target=replay.run, daemon=True).start()
    while not replay.started:
        time.sleep(0.05)
    env = {"COPILOT_URL": f"http://127.0.0.1:{PORT}", "PYTHONPATH": os.environ["PYTHONPATH"]}
    server = {"command": sys.executable, "args": ["-m", "copilot.mcp_server"], "env": env}
    options = [
        "--model", model, "--effort", "medium", "--system-prompt", SYSTEM, "--json-schema", json.dumps(ANSWER),
        "--tools", "", "--allowedTools", ",".join(TOOLS), "--strict-mcp-config",
        "--mcp-config", json.dumps({"mcpServers": {"ballast": server}}),
        "--setting-sources", "", "--no-session-persistence", "--output-format", "json",
    ]  # fmt: skip
    for case in CASES:
        question = f"Explain the event {case.event_id}."
        done = subprocess.run(  # noqa: S603 - the command is the caller's own
            [*claude, "-p", question, *options], cwd=HERE, capture_output=True, text=True, timeout=300, check=False
        )
        try:
            said = json.loads(done.stdout)
            (out / f"{case.name}.json").write_text(json.dumps(said["structured_output"], indent=1) + "\n")
            print(f"{case.name}: {said['num_turns']} turns, {said['duration_ms'] / 1000:.0f} s", flush=True)
        except KeyError, ValueError:
            print(
                f"{case.name}: no answer, exit {done.returncode}: {done.stdout[-300:]}{done.stderr[-300:]}", flush=True
            )


if __name__ == "__main__":
    main()

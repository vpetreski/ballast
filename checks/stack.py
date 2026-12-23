"""What the checks of a running stack have in common."""

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROJECT, PORTS = os.environ.get("BALLAST_PROJECT", "ballast"), os.environ.get("BALLAST_PORTS", "74")


def docker(*words: str) -> str:
    done = subprocess.run(["docker", *words], capture_output=True, text=True)
    if done.returncode:
        sys.exit(f"docker {words[0]}: {done.stderr.strip()}")
    return done.stdout


def containers(*more: str) -> list[dict]:
    """The running containers of this stack, with "--all" the stopped ones too. The number is what Compose gives to containers only: images it has built carry
    its other labels too, and so does everything that somebody starts from them."""
    ids = docker("ps", *more, "--quiet", "--no-trunc", "--filter", f"label=com.docker.compose.project={PROJECT}",
                 "--filter", "label=com.docker.compose.container-number").split()
    if not ids:
        sys.exit("nothing is running: ./ballast up")
    return [{"id": c["Id"], "service": c["Config"]["Labels"]["com.docker.compose.service"],
             "stand_in": "io.ballast.stand-in" in c["Config"]["Labels"], "limit": c["HostConfig"]["Memory"]}
            for c in json.loads(docker("inspect", *ids))]


def commit() -> str:
    """The commit that was measured, or a word of warning. New reports do not count as a change."""
    def git(*words: str) -> str:
        return subprocess.run(["git", "-C", str(ROOT), *words], capture_output=True, text=True, check=True).stdout.strip()

    return git("rev-parse", "HEAD") + "-dirty" * bool(git("status", "--porcelain", "--", ".", ":!reports"))


def report(name: str, content: dict) -> None:
    path = ROOT / "reports" / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({"commit": commit(), **content}, indent=1) + "\n")

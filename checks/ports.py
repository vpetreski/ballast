#!/usr/bin/env python3
"""Every published port listens on 127.0.0.1 and nowhere else (decision 0010). Kafka asks nobody who they are, so on an open port
anybody in the same network could write an award or a verdict. Docker's short form `7430:7430` means every address of the computer.
A list that this script cannot read is an error too: it wants strings between brackets."""

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORTS = re.compile(r"\bports:[ \t]*(?:![a-z]+[ \t]*)?(?P<list>\[[^\]]*\])?")
PUBLISHED = re.compile(r"\"([^\"]*)\"|'([^']*)'|([^\s,\[\]]+)")
HOST = re.compile(r"\bnetwork_mode:[ \t]*[\"']?host\b")


def problems(text: str) -> tuple[list[tuple[int, str]], int]:
    """What is wrong, each with its line, and how many ports were looked at."""
    text = re.sub(r"(?m)(^|\s)#.*$", r"\1", text)
    found, seen = [(m.start(), "shares the network of the computer, with every port open") for m in HOST.finditer(text)], 0
    for m in PORTS.finditer(text):
        if m["list"] is None:
            found.append((m.start(), 'write the ports as ["127.0.0.1:…"]'))
            continue
        ports = ["".join(p) for p in PUBLISHED.findall(m["list"])]
        seen += len(ports)
        found += [(m.start(), f"{p} does not start with 127.0.0.1:, so the network can reach it") for p in ports if not p.startswith("127.0.0.1:")]
    return [(text.count("\n", 0, at) + 1, why) for at, why in found], seen


def main() -> int:
    # In a cluster, network policies say who may connect: infra/kubernetes has its own tests.
    listed = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "*.yaml", "*.yml", ":!infra/kubernetes"], cwd=ROOT, capture_output=True, text=True, check=True)
    wrong, ports, files = [], 0, 0
    for name in listed.stdout.splitlines():
        if (ROOT / name).is_file():
            bad, seen = problems((ROOT / name).read_text())
            wrong += [f"{name}:{line}: {why}" for line, why in bad]
            ports, files = ports + seen, files + bool(seen)
    print("\n".join(wrong) or f"ports: {ports} published in {files} files, all on 127.0.0.1 only")
    return bool(wrong or not ports)


sys.exit(main())

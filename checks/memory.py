#!/usr/bin/env python3
"""Measures the memory of the running stack, container by container, and compares it with what a small laptop can give.
The numbers are the kernel's own (cgroup v2). `peak` is the most a container has held since it started, page cache included,
and the peaks of different containers need not coincide, so their sum is more than was ever needed at one time."""

import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent.parent
PROJECT, PORTS = os.environ.get("BALLAST_PROJECT", "ballast"), os.environ.get("BALLAST_PORTS", "74")
# Docker Desktop gives its machine half of the laptop's memory: 4096 MiB of 8 GB. A quarter of that stays free for the
# machine itself and for building the images. What is watched and what watches it have to share the rest.
TARGET_MIB = 3072
READER = "postgres:18.7-trixie"  # part of the stack, so already here
READ = """cd /cgroup && for id; do
  d=$(find . -type d \\( -name "$id" -o -name "docker-$id.scope" \\) | head -n 1)
  echo "$id $(cat "$d/memory.current") $(awk '$1 == "inactive_file" {print $2}' "$d/memory.stat") $(cat "$d/memory.peak")"
done"""


def docker(*words: str) -> str:
    done = subprocess.run(["docker", *words], capture_output=True, text=True)
    if done.returncode:
        sys.exit(f"docker {words[0]}: {done.stderr.strip()}")
    return done.stdout


def commit() -> str:
    """What was measured. The reports themselves may change, nothing else."""
    git = ["git", "-C", str(ROOT)]
    head = subprocess.run([*git, "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    changed = subprocess.run([*git, "status", "--porcelain", "--", ".", ":!reports"], capture_output=True, text=True, check=True).stdout
    return head + "-dirty" * bool(changed)


def main() -> int:
    ids = docker("ps", "--quiet", "--no-trunc", "--filter", f"label=com.docker.compose.project={PROJECT}").split()
    if not ids:
        sys.exit("nothing is running: ./ballast up")
    about = {c["Id"]: c for c in json.loads(docker("inspect", *ids))}
    lines = docker("run", "--rm", "--network", "none", "--cap-drop", "ALL", "--volume", "/sys/fs/cgroup:/cgroup:ro",
                   "--entrypoint", "bash", READER, "-euo", "pipefail", "-c", READ, "read", *ids).splitlines()
    rows = []
    for line in lines:
        container, current, idle_cache, peak = line.split()
        labels, limit = about[container]["Config"]["Labels"], about[container]["HostConfig"]["Memory"]
        rows.append({"service": labels["com.docker.compose.service"],
                     "stand_in": about[container]["Config"]["Image"] == "ballast-standin",
                     "in_use_mib": round((int(current) - int(idle_cache)) / 2**20), "peak_mib": round(int(peak) / 2**20), "limit_mib": limit // 2**20})
    rows.sort(key=lambda r: -r["peak_mib"])
    with urlopen(f"http://127.0.0.1:{PORTS}10/v1/state", timeout=5) as answer:
        homes = json.load(answer)["homes"]
    in_use, peak = (sum(r[k] for r in rows) for k in ("in_use_mib", "peak_mib"))
    unlimited = [r["service"] for r in rows if not r["limit_mib"]]

    print(f"{'MiB':<16}{'in use':>8}{'peak':>8}{'limit':>8}")
    for r in rows:
        print(f"{r['service']:<16}{r['in_use_mib']:>8}{r['peak_mib']:>8}{r['limit_mib'] or 'none':>8}{'  stand-in' if r['stand_in'] else ''}")
    print(f"{'total':<16}{in_use:>8}{peak:>8}\n")
    print(f"{homes} homes: the peaks add up to {peak} MiB, the target is {TARGET_MIB} MiB" + (f"; no limit on {', '.join(unlimited)}" if unlimited else ""))

    report = ROOT / "reports" / ("memory.json" if homes == 50 else f"memory-{homes}.json")
    report.parent.mkdir(exist_ok=True)
    report.write_text(json.dumps({"commit": commit(), "homes": homes, "observed": any(r["service"] == "collector" for r in rows),
                                  "total_mib": peak, "in_use_mib": in_use, "target_mib": TARGET_MIB, "containers": rows}, indent=1) + "\n")
    return peak > TARGET_MIB or bool(unlimited)


if __name__ == "__main__":
    sys.exit(main())

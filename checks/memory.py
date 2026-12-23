#!/usr/bin/env python3
"""Measures the memory of the running stack, container by container, and compares it with what a small laptop can give.
The numbers are the kernel's own (cgroup v2). `peak` is the most a container has held since it started, file cache included,
and the peaks of different containers need not coincide, so their sum is more than was ever needed at one time."""

import json
import sys
from urllib.request import urlopen

from stack import PORTS, containers, docker, report

# Docker Desktop gives its machine half of the laptop's memory: 4096 MiB of 8 GB. A quarter of that stays free for the
# machine itself. Whatever runs has to live in the rest.
TARGET_MIB = 3072
READER = "postgres:18.7-trixie"  # part of the stack, so already here
READ = """cd /cgroup && for id; do
  d=$(find . -type d \\( -name "$id" -o -name "docker-$id.scope" \\) 2>/dev/null | head -n 1) || true # other containers come and go meanwhile
  echo "$id $(cat "$d/memory.current") $(awk '$1 == "inactive_file" {print $2}' "$d/memory.stat") $(cat "$d/memory.peak")"
done"""


def main() -> int:
    about = {c["id"]: c for c in containers()}
    lines = docker("run", "--rm", "--network", "none", "--cap-drop", "ALL", "--volume", "/sys/fs/cgroup:/cgroup:ro",
                   "--entrypoint", "bash", READER, "-euo", "pipefail", "-c", READ, "read", *about).splitlines()
    rows = []
    for line in lines:
        container, current, idle_cache, peak = line.split()
        c = about[container]
        rows.append({"service": c["service"], "stand_in": c["stand_in"], "in_use_mib": round((int(current) - int(idle_cache)) / 2**20),
                     "peak_mib": round(int(peak) / 2**20), "limit_mib": c["limit"] // 2**20})
    rows.sort(key=lambda r: -r["peak_mib"])
    with urlopen(f"http://127.0.0.1:{PORTS}10/v1/state", timeout=5) as answer:
        homes = json.load(answer)["homes"]
    in_use, peak = (sum(r[k] for r in rows) for k in ("in_use_mib", "peak_mib"))
    unlimited = [r["service"] for r in rows if not r["limit_mib"]]

    print(f"{'MiB':<16}{'in use':>8}{'peak':>8}{'limit':>8}")
    for r in rows:
        print(f"{r['service']:<16}{r['in_use_mib']:>8}{r['peak_mib']:>8}{r['limit_mib'] or 'none':>8}{'  stand-in' if r['stand_in'] else ''}")
    print(f"{'total':<16}{in_use:>8}{peak:>8}\n")
    fits = peak <= TARGET_MIB and not unlimited
    print(f"{'ok  ' if fits else 'FAIL'} {homes} homes: the peaks add up to {peak} MiB, the target is {TARGET_MIB} MiB"
          + (f"; no limit on {', '.join(unlimited)}" if unlimited else ""))

    observed = any(r["service"] == "collector" for r in rows)
    name = "memory" + "-observed" * observed + (f"-{homes}" if homes != 50 else "") + ".json"
    report(name, {"homes": homes, "observed": observed, "total_mib": peak, "in_use_mib": in_use, "target_mib": TARGET_MIB, "containers": rows})
    return not fits


if __name__ == "__main__":
    sys.exit(main())

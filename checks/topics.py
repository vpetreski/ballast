#!/usr/bin/env python3
"""contracts/topics.toml is the truth about topics: the code uses no other name, every declared producer and consumer
really mentions its topic, every message exists, and docs/topics.md is generated from it (--write)."""

import re
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGE = ROOT / "docs/topics.md"
NAME = re.compile(r"\b[a-z]+(?:\.[a-z]+)+\.v[0-9]+\b")
CODE = {".rs", ".go", ".kt", ".java", ".py", ".cs", ".ex", ".exs", ".rb", ".ts", ".tsx", ".yaml", ".yml", ".toml", ".json"}
TESTS = {"test", "tests", "integrationTest", "spec", "vendor", "gen"}


def page(topics: dict, defaults: dict) -> str:
    rows = []
    for name, t in topics.items():
        message = t["message"] + (f" carrying {t['payload']}" if "payload" in t else "")
        kept = "newest per key" if t.get("compacted") else f"{t['retention_hours']} h"
        partitions = t.get("partitions", defaults["partitions"])
        rows.append(f"| `{name}` | {message} | {t['key']} | {partitions} | {kept} | {t['from']} | {', '.join(t['to'])} |")
    return "\n".join(["# Topics", "", "Generated from [`contracts/topics.toml`](../contracts/topics.toml) by `python3 checks/topics.py --write`.", "",
                      "| Topic | Message | Key | Partitions | Kept | From | To |", "|---|---|---|---:|---|---|---|", *rows, ""])


def main() -> int:
    declared = tomllib.loads((ROOT / "contracts/topics.toml").read_text())
    topics = declared["topics"]
    wrong = []

    protos = "\n".join(f"{p.parent.relative_to(ROOT / 'contracts/proto').as_posix().replace('/', '.')}.{m}"
                       for p in (ROOT / "contracts/proto").rglob("*.proto") for m in re.findall(r"^message (\w+)", p.read_text(), re.MULTILINE)).split()
    wrong += [f"{name}: no message {t[k]}" for name, t in topics.items() for k in ("message", "payload") if k in t and t[k] not in protos]

    services = sorted(p.name for p in (ROOT / "services").iterdir() if p.is_dir())
    listed = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "services"], cwd=ROOT, capture_output=True, text=True, check=True)
    uses = {s: set() for s in services}
    for path in map(Path, listed.stdout.splitlines()):
        if path.suffix in CODE and not TESTS & set(path.parts) and (ROOT / path).is_file():
            found = set(NAME.findall((ROOT / path).read_text()))
            uses[path.parts[1]] |= found & topics.keys()
            families = {t.split(".")[0] for t in topics}
            wrong += [f"{path}: {name} is not in topics.toml" for name in sorted(found - topics.keys()) if name.split(".")[0] in families]
    for name, t in topics.items():
        # "all" and a remark such as "control-room (through the copilot API)" name no direct reader.
        for service in [t["from"], *(s for s in t["to"] if s != "all" and "(" not in s)]:
            if name not in uses.get(service, ()):
                wrong.append(f"{name}: declared for {service}, which does not use it")
    for service, found in uses.items():
        wrong += [f"{service}: uses {name} without being declared" for name in sorted(found)
                  if service not in (topics[name]["from"], *topics[name]["to"]) and "all" not in topics[name]["to"]]

    if "--write" in sys.argv:
        PAGE.write_text(page(topics, declared["defaults"]))
    elif not PAGE.exists() or PAGE.read_text() != page(topics, declared["defaults"]):
        wrong.append("docs/topics.md is out of date: python3 checks/topics.py --write")
    print("\n".join(wrong) or f"topics: {len(topics)} declared, {len(services)} services, all agree")
    return bool(wrong)


sys.exit(main())

#!/usr/bin/env python3
"""infra/cloud/topics.json is contracts/topics.toml in the words of the clouds: who may write, who may read, how long it is kept.
Terraform cannot read TOML, so the file is generated (--write) and this check keeps the two equal."""

import json
import sys
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
TRUTH = HERE.parents[1] / "contracts/topics.toml"
COPY = HERE / "topics.json"


def translate(declared: dict) -> str:
    topics, usual = declared["topics"], declared["defaults"]["partitions"]
    named = [n for t in topics.values() for n in (t["from"], *t["to"]) if n != "all" and "(" not in n]
    services = sorted(set(named))
    result = {}
    for name, t in topics.items():
        # "all" is everyone else. A remark such as "control-room (through the copilot API)" is no reader of Kafka.
        readers = services if t["to"] == ["all"] else [s for s in t["to"] if s in services]
        result[name] = {
            "partitions": t.get("partitions", usual),
            "retention_hours": None if t.get("compacted") else t["retention_hours"],  # null: compacted, the newest per key stays
            "writer": t["from"],
            "readers": sorted(set(readers) - {t["from"]}),
        }
    return json.dumps(result, indent=2) + "\n"


def main() -> int:
    wanted = translate(tomllib.loads(TRUTH.read_text()))
    if "--write" in sys.argv:
        COPY.write_text(wanted)
    elif not COPY.exists() or COPY.read_text() != wanted:
        print("infra/cloud/topics.json is out of date: python3 infra/cloud/topics.py --write")
        return 1
    print(f"topics.json: {len(json.loads(wanted))} topics, as in contracts/topics.toml")
    return 0


sys.exit(main())

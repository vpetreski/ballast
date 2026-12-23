#!/usr/bin/env python3
"""Clocks are read in one place per service, so that scenario time and wall time cannot be mixed up by accident.
Every other reading of a clock needs a line in ALLOWED with its reason, and a line nobody needs any more is an error too."""

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
READS = {
    ".rs": r"\b(?:SystemTime|Instant)::now\b",
    ".go": r"\btime\.(?:Now|Since|Until)\(",
    ".kt": r"Instant\.now\(|System\.(?:currentTimeMillis|nanoTime)\(|Clock\.system|TimeSource\.Monotonic",
    ".java": r"(?:Instant|LocalDateTime|OffsetDateTime|ZonedDateTime)\.now\(|System\.(?:currentTimeMillis|nanoTime)\(|Clock\.system",
    ".py": r"\btime\.(?:time|monotonic|perf_counter)(?:_ns)?\(|\bdate(?:time)?\.(?:now|utcnow|today)\(",
    ".cs": r"\bDateTime(?:Offset)?\.(?:Utc)?Now\b|\bStopwatch\.(?:StartNew|GetTimestamp)\b|\bTimeProvider\.System\b",
    ".ex": r"\bSystem\.(?:system_time|os_time|monotonic_time)\b|\b(?:DateTime|NaiveDateTime)\.utc_now\b|:erlang\.(?:system_time|monotonic_time|now)\b",
    ".rb": r"\bTime\.(?:now|current)\b|\bDateTime\.now\b|\bProcess\.clock_gettime\b",
    ".ts": r"\bDate\.now\(|\bnew Date\(\)|\bperformance\.now\(",
    ".tsx": r"\bDate\.now\(|\bnew Date\(\)|\bperformance\.now\(",
    ".sql": r"(?!)",  # nothing but the SQL below
}
# The database has a clock too, and SQL is written inside every other language. A bare now() is SQL in all of them.
SQL = re.compile(r"(?<![\w.:])now\(\)|\b(?:clock|statement|transaction)_timestamp\(|\bcurrent_(?:timestamp|date|time)\b", re.IGNORECASE)
ADAPTER = re.compile(r"clock\.\w+$", re.IGNORECASE)
NOT_THE_SERVICE = {"test", "tests", "integrationTest", "bench", "benches", "vendor", "spec", "e2e", "scripts"}
ALLOWED = {
    "services/control-room/src/physics/sweep.worker.ts": "gives the browser a pause every 30 ms",
    "services/control-room/src/stage/player.ts": "the clock of the picture itself",
    "services/dispatch/src/main/kotlin/Arming.kt": "how long a sent order stays in the outbox",
    "services/dispatch/src/main/kotlin/Database.kt": "the lease, by the one clock that all instances share",
    "services/dispatch/src/main/kotlin/Kafka.kt": "when a message left the outbox",
    "services/dispatch/src/main/resources/db/migration/V1__dispatch.sql": "the first lease has run out already",
    "services/edge/crates/edge/src/concentrator.rs": "Tokio's timer clock, for retries only; tests can stop it",
    "services/ledger/src/main/java/io/vanja/ballast/ledger/LedgerApplication.java": "creates the one Clock that is passed around",
    "services/market/src/Program.cs": "creates the one TimeProvider that is passed around",
}


def main() -> int:
    listed = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "services"], cwd=ROOT, capture_output=True, text=True, check=True)
    wrong, used, seen = [], set(), 0
    for name in listed.stdout.splitlines():
        path = Path(name)
        pattern = READS.get(path.suffix)
        if pattern is None or NOT_THE_SERVICE & set(path.parts) or path.stem.endswith("_test") or not (ROOT / path).is_file():
            continue
        seen += 1
        lines = [n for n, line in enumerate((ROOT / path).read_text().splitlines(), 1) if re.search(pattern, line) or SQL.search(line)]
        if lines and name in ALLOWED:
            used.add(name)
        elif lines and not ADAPTER.search(path.name):
            wrong += [f"{name}:{n}: reads a clock outside the clock adapter" for n in lines]
    wrong += [f"{name}: allowed here, but it reads no clock any more" for name in sorted(ALLOWED.keys() - used)]
    print("\n".join(wrong) or f"clocks: {seen} source files, {len(used)} allowed exceptions, nothing else reads a clock")
    return bool(wrong or not seen)


sys.exit(main())

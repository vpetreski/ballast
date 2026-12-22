"""One power trip, followed from the battery to the member's statement, through real Kafka and PostgreSQL."""

import json
import os
import subprocess
import sys
import time
import tomllib
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
DEADLINE = time.monotonic() + 60
PORTS = os.environ.get("BALLAST_PORTS", "74")


def get(url: str):
    """Asks until the story has reached this service, or time is up."""
    while True:
        try:
            with urlopen(f"http://127.0.0.1:{PORTS}{url}", timeout=3) as r:
                body = json.load(r)
            if body and body != {"postings": 0, "sum_micros": 0, "unbalanced_entries": 0}:
                return body
        except (HTTPError, URLError, ConnectionError, TimeoutError):
            pass
        if time.monotonic() > DEADLINE:
            sys.exit(f"FAIL nothing at port {PORTS}{url}")
        time.sleep(0.3)


def check(what: str, ok: bool, seen) -> None:
    print("ok  " if ok else "FAIL", what, "|", seen)
    if not ok:
        sys.exit(1)


proposal = get("60/v1/proposals")[0]
statement = get("90/v1/statements/home-00001")
books = get("80/v1/books")
trip = json.loads((ROOT / "conformance/vectors/trip.json").read_text())["B"]

check("the books balance", books["sum_micros"] == 0 and books["unbalanced_entries"] == 0, books)
check("the member was paid for this event", statement["lines"][0]["event_id"] == proposal["event_id"], statement)
check("paid more than nothing, once", len(statement["lines"]) == 1 and statement["total_micros"] > 0, statement["total_micros"])
check("the copilot saw the same fall as the model", f"{trip['nadir_hz']:.1f}" in proposal["finding"], proposal["finding"])

# The statement must follow from the physics: integrate the droop curve over the reference trace, by hand.
sys.path.insert(0, str(ROOT / "conformance/reference"))
import island  # noqa: E402

share = int(island.SCENARIO["homes"]["awarded_mw"] * 1e6) // island.SCENARIO["homes"]["count"]
joules = sum(island.droop_w(round(hz * 1e6), 50_000_000, 15_000, 500_000, share) // 10 for _, hz, _, _ in trip["trace"])
check("the amount follows from the physics", statement["total_micros"] == joules * 180_000_000 // 3_600_000_000, f"{joules} J")

"""One power trip, followed from the battery to the member's statement, through real Kafka and PostgreSQL."""

import json
import os
import re
import sys
import time
import tomllib
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
DEADLINE = time.monotonic() + 100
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


def start_trip() -> None:
    """The real edge waits for the word; its stand-in trips by itself and answers nothing here."""
    try:
        with urlopen(f"http://127.0.0.1:{PORTS}10/healthz", timeout=3):
            pass
    except HTTPError:
        pass  # it is there, and still getting ready
    except (URLError, ConnectionError):
        return
    while (state := get("10/v1/state"))["armed"] < state["homes"]:
        if time.monotonic() > DEADLINE:
            sys.exit(f"FAIL only {state['armed']} of {state['homes']} homes armed")
        time.sleep(0.3)
    body = json.dumps({"case": "B", "speed": 10}).encode()
    try:
        with urlopen(Request(f"http://127.0.0.1:{PORTS}10/v1/trips", body, {"content-type": "application/json"}), timeout=5):
            print(f"     {state['homes']} homes armed, the unit trips")
    except HTTPError as e:
        sys.exit(f"FAIL the trip did not start: {e.code} {e.read().decode()[:200]}")


def near(value: float, wanted: float, within: float) -> bool:
    return abs(value - wanted) <= within


start_trip()
proposal = get("60/v1/proposals")[0]
statement = get("90/v1/statements/home-00001")
books = get("80/v1/books")
while len(statement["lines"]) < 4 and time.monotonic() < DEADLINE:
    time.sleep(0.3)  # standing ready and delivering are booked separately
    statement = get("90/v1/statements/home-00001")
while not books.get("settled_events", books["unbalanced_entries"] == 0) and time.monotonic() < DEADLINE:
    time.sleep(0.3)  # the first posting is visible before the last one
    books = get("80/v1/books")

# What the fall and the money must be follows from what the market sold, by the reference model, not by the services' code.
sys.path.insert(0, str(ROOT / "conformance/reference"))
import island  # noqa: E402

homes = int(os.environ.get("BALLAST_HOMES", "50"))
sold = next(a for a in get("70/v1/awards") if a["period_start_us"] == 0)
share = sold["awarded_w"] // homes
trip = island.simulate(share * island.SCENARIO["homes"]["count"] / 1e6)

check("the books balance", books["sum_micros"] == 0 and books["unbalanced_entries"] == 0, books)
for_event = [line for line in statement["lines"] if line["event_id"] == proposal["event_id"]]
check("paid for this event once: energy and the fee on it", len(for_event) == 2, for_event)
check("paid for standing ready once: the period and the fee on it", len(statement["lines"]) == 4, statement["lines"])
seen_hz = float(re.search(r"(4\d\.\d+) Hz", proposal["findings"][0]["text"])[1])
check("the copilot saw the same fall as the model", near(seen_hz, trip["nadir_hz"], 0.02), proposal["findings"][0]["text"])

# The statement must follow from the physics: integrate the droop curve over the reference trace, by hand.
joules = sum(island.droop_w(round(hz * 1e6), 50_000_000, 15_000, 500_000, share) // 10 for _, hz, _, _ in trip["trace"])
energy = homes * joules * sold["utilisation_price_micros_per_mwh"] // 3_600_000_000  # joules in a megawatt hour
hours = (sold["period_end_us"] - sold["period_start_us"]) // 3_600_000_000
ready = homes * share * hours * sold["availability_price_micros_per_mw_h"] // 1_000_000


def first(whole: int) -> int:
    """home-00001's part of an amount split evenly: it comes first in the tie-break, so it is rounded up."""
    return -(-whole // homes)


expected = first(ready) - first(ready // 10) + first(energy) - first(energy // 10)
check("the amount follows from the physics and the prices", near(statement["total_micros"], expected, 0.01 * first(energy)), f"{expected} expected, {statement['total_micros']} paid")

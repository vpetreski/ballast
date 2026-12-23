"""The gateway or Kafka is away while the unit trips, so nobody sees it live. The homes still acted, and must still be paid.

    ./ballast up && python3 -I skeleton/outage.py gateway      # or kafka
    python3 -I skeleton/outage.py kafka 7                      # so many trips in one outage

A trip takes 150 seconds of island time, and 15 of ours. Seven of them put the first one more than 15 minutes into the past
before anybody hears of it: later than dispatch gives a home to prove what it did, counted from the event itself.
"""

import json
import os
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

PROJECT, PORTS = os.environ.get("BALLAST_PROJECT", "ballast"), os.environ.get("BALLAST_PORTS", "74")
US = 1_000_000


def ask(path: str, body: dict | None = None):
    """The answer, or None if there is none. The path begins with the two last digits of the port."""
    data = None if body is None else json.dumps(body).encode()
    try:
        with urlopen(Request(f"http://127.0.0.1:{PORTS}{path}", data, {"content-type": "application/json"}), timeout=5) as r:
            return json.load(r)
    except (HTTPError, URLError, ConnectionError, TimeoutError):
        return None


def until(what: str, condition, patience_s: float = 180):
    deadline = time.monotonic() + patience_s
    while not (answer := condition()):
        if time.monotonic() > deadline:
            sys.exit(f"FAIL waited {patience_s:.0f} s in vain: {what}")
        time.sleep(0.5)
    return answer


def check(what: str, ok: bool, seen) -> None:
    print("ok  " if ok else "FAIL", what, "|", seen, flush=True)
    if not ok:
        sys.exit(1)


def docker(action: str, service: str) -> None:
    subprocess.run(["docker", action, f"{PROJECT}-{service}-1"], check=True, capture_output=True, timeout=60)


def resting() -> dict | None:
    state = ask("10/v1/state")
    return state if state and state["trip"] is None and state["armed"] == state["homes"] else None


def trip() -> int:
    """Lets the unit fail, waits until the run is over, and says when it began."""
    until("a quiet island", resting)
    began_us = ask("10/v1/trips", {"case": "B", "speed": 10})["began_us"]
    until("the end of the run", resting)
    return began_us


def judged(event_id: str, homes: int) -> dict | None:
    """The settlement of an event, when it is complete."""
    found = ask(f"30/v1/events/{event_id}/deliveries")
    return found if found and found["settled"] and len(found["deliveries"]) == homes else None


def main(away: str, trips: int) -> None:
    homes = until("every home armed", resting)["homes"]
    known = {e["event_id"] for e in until("the events so far", lambda: {"all": ask("40/v1/events")})["all"]}
    settled_before = until("the books", lambda: ask("80/v1/books"))["settled_events"]

    docker("stop", away)
    try:
        began = [trip() for _ in range(trips)]
        behind_s = (until("the time", resting)["scenario_us"] - began[0]) // US
        print(f"     {away} was away for {trips} trips, the first {behind_s} s of island time ago", flush=True)
    finally:
        docker("start", away)

    def new():
        return sorted((e for e in ask("40/v1/events") or [] if e["event_id"] not in known), key=lambda e: e["opened_at_us"])

    until("the events", lambda: len(new()) >= trips and all(e["closed_at_us"] for e in new()))
    for event in new():
        found = until(f"the settlement of {event['event_id']}", lambda e=event: judged(e["event_id"], homes))
        verdicts = {d["verdict"] for d in found["deliveries"]}
        joules = found["manifest"]["accepted_j"]
        check("every home is judged and delivered", verdicts == {"DELIVERED"}, f"{event['event_id']}: {homes} homes, {joules} J")

    # Now everything has had its time to go wrong a second time.
    time.sleep(20)
    after = [(e["opened_at_us"] - at_us) / US for e, at_us in zip(new(), began)]
    check("one event for each trip, from its first second", len(new()) == trips and all(5 <= s < 6 for s in after), after)
    books = until("the books to settle", lambda: (b := ask("80/v1/books")) and b["settled_events"] >= settled_before + trips and b)
    check("every event is paid once", books["settled_events"] == settled_before + trips, books["settled_events"])
    check("the books balance", books["sum_micros"] == 0 and books["unbalanced_entries"] == 0, books)


if len(sys.argv) not in (2, 3) or sys.argv[1] not in ("gateway", "kafka"):
    sys.exit("usage: outage.py gateway|kafka [trips]")
main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) == 3 else 1)

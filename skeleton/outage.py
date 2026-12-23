"""The gateway or Kafka is away while the unit trips, so nobody sees it live. The homes still acted, and must still be paid.

    ./ballast up && python3 -I skeleton/outage.py gateway      # or kafka
    python3 -I skeleton/outage.py gateway 800                  # stays away for so many seconds after the run

The run takes 150 seconds of island time, and 15 of ours. With 800 more, the event is over for more than the 15 minutes that
dispatch gives a home to prove what it did, before anybody hears of it.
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


def judged(event_id: str, homes: int) -> dict | None:
    """The settlement of an event, when it is complete."""
    found = ask(f"30/v1/events/{event_id}/deliveries")
    return found if found and found["settled"] and len(found["deliveries"]) == homes else None


def main(away: str, stay_s: int) -> None:
    homes = until("every home armed", resting)["homes"]
    known = {e["event_id"] for e in until("the events so far", lambda: {"all": ask("40/v1/events")})["all"]}
    settled_before = until("the books", lambda: ask("80/v1/books"))["settled_events"]

    docker("stop", away)
    try:
        # The edge refuses while the homes still owe the gateway something from the last trip.
        run = until("the word to trip", lambda: ask("10/v1/trips", {"case": "B", "speed": 10}))
        back_us = run["ends_at_us"] + stay_s * US
        until("the end of the outage", lambda: (s := resting()) and s["scenario_us"] >= back_us, 180 + stay_s)
        print(f"     {away} was away until {150 + stay_s} s of island time after the run began", flush=True)
    finally:
        docker("start", away)

    def new():
        return [e for e in ask("40/v1/events") or [] if e["event_id"] not in known]

    event = until("the event", lambda: (e := new()) and e[0]["closed_at_us"] and e[0])
    found = until("the settlement", lambda: judged(event["event_id"], homes))
    joules, verdicts = found["manifest"]["accepted_j"], {d["verdict"] for d in found["deliveries"]}
    check("every home is judged and delivered", verdicts == {"DELIVERED"}, f"{event['event_id']}: {homes} homes, {joules} J")

    # Now everything has had its time to go wrong a second time.
    time.sleep(20)
    after_s = [(e["opened_at_us"] - run["began_us"]) / US for e in new()]
    check("one event, from the first second of the fall", len(after_s) == 1 and 5 <= after_s[0] < 6, after_s)
    books = until("the books to settle", lambda: (b := ask("80/v1/books")) and b["settled_events"] > settled_before and b)
    check("it is paid once", books["settled_events"] == settled_before + 1, books["settled_events"])
    check("the books balance", books["sum_micros"] == 0 and books["unbalanced_entries"] == 0, books)


if len(sys.argv) not in (2, 3) or sys.argv[1] not in ("gateway", "kafka"):
    sys.exit("usage: outage.py gateway|kafka [seconds]")
main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) == 3 else 0)

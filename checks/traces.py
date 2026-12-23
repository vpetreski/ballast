#!/usr/bin/env python3
"""One event has to be visible in every service that handles it, and every step has to be linked to the one that caused it.
Needs `./ballast up --observe` and a trip. A service that is still a stand-in says nothing, so nothing is expected of it."""

import sys
import time

from stack import ROOT, containers, report

sys.path.insert(0, str(ROOT / "infra/observability"))
import story  # noqa: E402

FORECAST, AUCTION, ARM, ROUTE = ("forecast", "publish forecast"), ("market", "hold auction"), ("dispatch", "arm award"), ("gateway", "route order")
CLOSED, SETTLE, PAY = ("pulse", "grid event closed"), ("dispatch", "settle event"), ("ledger", "settle")
STEPS = {
    "award": [FORECAST, AUCTION, ARM, ROUTE, ("edge", "accept order"), PAY],
    "event": [("pulse", "grid event opened"), CLOSED, SETTLE, PAY, ("members", "project batch"), ("copilot", "explain event")],
}
LINKS = [  # what happened, and what it has to point back to
    (AUCTION, FORECAST), (ARM, AUCTION), (ROUTE, ARM), (PAY, AUCTION),
    (SETTLE, CLOSED), (SETTLE, AUCTION), (PAY, SETTLE), (("members", "project batch"), PAY), (("copilot", "explain event"), SETTLE),
]
PATIENCE_S = 30  # the last spans of a fresh event are still on their way


def look(real: set[str]) -> dict:
    event = story.newest(story.EVENT)
    spans = {"award": set(), "event": story.event_story(event) if event else set()}
    award = next((s.about[story.AWARD] for s in spans["event"] if story.AWARD in s.about), None) or story.newest(story.AWARD)
    spans["award"] = story.award_story(award) if award else set()

    missing = [f"{part}: no step \"{name}\" in {service}" for part, steps in STEPS.items() for service, name in steps
               if service in real and not any((s.service, s.name) == (service, name) for s in spans[part])]
    everything, links = spans["award"] | spans["event"], []
    for effect, cause in LINKS:
        causes = {s.trace for s in everything if (s.service, s.name) == cause}
        count = sum(bool(s.links & causes) for s in everything if (s.service, s.name) == effect)
        if count:
            links.append({"step": " ".join(effect), "caused_by": " ".join(cause), "count": count})
        elif {effect[0], cause[0]} <= real:
            missing.append(f"link: \"{effect[1]}\" in {effect[0]} does not point to \"{cause[1]}\" in {cause[0]}")
    return {"award": award, "event": event, "award_spans": len(spans["award"]), "event_spans": len(spans["event"]), "links": links,
            "services_seen": sorted({s.service for s in everything}), "missing": missing}


def main() -> int:
    stack = containers("--all")  # one that has crashed is no excuse
    real = {c["service"] for c in stack if not c["stand_in"]}
    if "collector" not in real:
        sys.exit("nobody is watching: ./ballast up --observe, then ./ballast test")
    patience = time.monotonic() + PATIENCE_S
    while (seen := look(real))["missing"] and time.monotonic() < patience:
        time.sleep(2)
    seen["stand_ins"] = sorted({service for steps in STEPS.values() for service, _ in steps} - real)
    report("traces.json", seen)
    for line in seen["missing"]:
        print("FAIL", line)
    print(f"traces: event {seen['event']} under {seen['award']}: {seen['award_spans']} spans before it and {seen['event_spans']} about it in "
          f"{len(seen['services_seen'])} services, {len(seen['links'])} of {len(LINKS)} kinds of links"
          + (f"; stand-ins: {', '.join(seen['stand_ins'])}" if seen["stand_ins"] else ""))
    return bool(seen["missing"])


sys.exit(main())

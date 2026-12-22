"""From Kafka messages to rows. Pure: it reads bytes, and says what to keep or why not."""

import re
from collections.abc import Callable
from dataclasses import asdict
from typing import Any

from ballast.dispatch.v1.dispatch_pb2 import DeliveryManifest, DeliveryVerdict, DeliveryVerified
from ballast.grid.v1.grid_pb2 import (
    GRID_EVENT_KIND_UNDERFREQUENCY,
    GRID_EVENT_PHASE_CLOSED,
    GRID_EVENT_PHASE_OPENED,
    GridEvent,
)
from ballast.sim.v1.clock_pb2 import ClockAnchor

from copilot.clock import Anchor
from copilot.evidence import VERDICTS, Event, Manifest, Verdict

CLOCK, EVENTS, VERIFIED, MANIFESTS = "sim.clock.v1", "grid.events.v1", "delivery.verified.v1", "delivery.manifest.v1"

type Kept = tuple[type, dict[str, Any]]


def event_id(text: str) -> str:
    """It becomes part of paths, so it is spelled like the ids of conformance/vectors/event_id.json, or simpler."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", text):
        raise ValueError("malformed event id")
    return text


def clock(raw: bytes, _: str) -> Kept:
    return Anchor, asdict(Anchor.read(ClockAnchor.FromString(raw)))


def event(raw: bytes, _: str) -> Kept | None:
    e = GridEvent.FromString(raw)
    if e.kind != GRID_EVENT_KIND_UNDERFREQUENCY:
        raise ValueError("unknown kind of event")
    if e.phase == GRID_EVENT_PHASE_OPENED:
        return None  # there will be something to explain when it is over
    if e.phase != GRID_EVENT_PHASE_CLOSED or not 0 <= e.opened_at_us <= e.nadir_at_us <= e.closed_at_us:
        raise ValueError("an event that did not open, reach its lowest point and close, in this order")
    if e.nadir_uhz <= 0:
        raise ValueError("no frequency")
    return Event, asdict(
        Event(event_id(e.event_id), e.opened_at_us, e.closed_at_us, e.nadir_uhz, e.nadir_at_us, e.rocof_uhz_per_s)
    )


def verdict(raw: bytes, _: str) -> Kept:
    v = DeliveryVerified.FromString(raw)
    name = DeliveryVerdict.Name(v.verdict).removeprefix("DELIVERY_VERDICT_")  # raises for one from the future
    if name not in VERDICTS:
        raise ValueError("no verdict")
    if not 1 <= len(v.device_id) <= 200 or re.search(r"[\x00-\x1f\x7f-\x9f]", v.device_id):
        raise ValueError("malformed device id")  # a line break in it could forge a line of the manifest
    if min(v.owed_j, v.evidence_j, v.metered_j, v.accepted_j) < 0:
        raise ValueError("negative energy")
    kept = Verdict(v.device_id, name, v.owed_j, v.evidence_j, v.metered_j, v.accepted_j)
    return Verdict, asdict(kept) | {"event_id": event_id(v.event_id)}


def manifest(raw: bytes, traceparent: str) -> Kept:
    m = DeliveryManifest.FromString(raw)
    if m.deliveries < 0 or m.accepted_j < 0 or not re.fullmatch(r"[0-9a-f]{64}", m.deliveries_sha256):
        raise ValueError("malformed manifest")
    kept = Manifest(m.deliveries, m.accepted_j, m.deliveries_sha256)
    return Manifest, asdict(kept) | {"event_id": event_id(m.event_id), "traceparent": traceparent}


READ: dict[str, Callable[[bytes, str], Kept | None]] = {
    CLOCK: clock, EVENTS: event, VERIFIED: verdict, MANIFESTS: manifest,
}  # fmt: skip

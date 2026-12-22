"""When to publish. Pure: it is told the time and everything else it needs."""

import re
from dataclasses import dataclass

US = 1_000_000
PERIOD_US = 4 * 3600 * US
LEAD_US = 3600 * US  # the forecast for a period leaves one hour before it starts, as in training
MATERIAL = 0.05  # a new P10 this much away from the published one is worth another message
ENOUGH = 0.9  # of the homes that should be there
QUIET_S = 5.0  # with enough homes known, how long to wait for a new one before going without the rest
EVENT_OVER_US = 3600 * US  # an event nobody closed stops counting after an hour

FLEET = "fleet"


@dataclass(frozen=True, slots=True)
class Published:
    """The newest forecast of a period and scope, as it stands in Kafka."""

    revision: int
    message_id: str
    at_us: int
    model_version: str
    quantiles: tuple[tuple[int, int], ...]  # (probability in thousandths, watts)

    @property
    def p10_w(self) -> int:
        return dict(self.quantiles)[100]


def period_start(now_us: int) -> int:
    """The period to forecast: the running one until an hour before the next."""
    return (now_us + LEAD_US) // PERIOD_US * PERIOD_US


def message_id(start_us: int, scope: str, revision: int) -> str:
    """A revision is written once, together with all its scopes, so one id never means two different forecasts."""
    return f"forecast-{start_us}-{scope}-r{revision}"


def revision_of(message_id: str) -> int | None:
    found = re.fullmatch(r"forecast-\d+-.+-r(\d+)", message_id)
    return int(found[1]) if found else None


def enough(known: int, expected: int, quiet_s: float) -> bool:
    return known >= expected or (known >= ENOUGH * expected and quiet_s >= QUIET_S)


def next_revision(now_us: int, start_us: int, last: Published | None, p10_w: int, *, event_open: bool) -> int | None:
    """The revision to publish now, or None.

    The first one always goes out, even for a period that is running, because market and dispatch wait for it. Another
    one only while it can still change what is sold, and not in the middle of an event: the batteries are at work, and
    they report what is left when it is over.
    """
    if last is None:
        return 1
    if now_us >= start_us or event_open:
        return None
    changed = abs(p10_w - last.p10_w) > MATERIAL * last.p10_w
    return last.revision + 1 if changed else None


class Events:
    """Which grid events are open. Closed is final, whichever message arrives first."""

    def __init__(self) -> None:
        self._opened: dict[str, int] = {}
        self._closed: set[str] = set()

    def opened(self, event_id: str, at_us: int) -> None:
        self._opened[event_id] = at_us

    def closed(self, event_id: str) -> None:
        self._closed.add(event_id)

    def open_at(self, now_us: int) -> bool:
        return any(now_us - at < EVENT_OVER_US for event, at in self._opened.items() if event not in self._closed)

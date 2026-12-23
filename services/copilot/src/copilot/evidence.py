"""What a sentence may rest on: named whole numbers, with a question that brings them back and a hash that proves them.

Everything here has pulse's form. The question is a path, the answer is rows of (name or moment, whole number), and the
hash covers both. No free text from a device, a message or a person is ever part of an answer.
"""

import hashlib
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

from copilot.scenario import Curve, Scenario

US = 1_000_000
BEFORE_US = 5 * US  # telemetry is read from a little before the event
WORST = 5  # so many homes are named per verdict
METRICS = ("frequency_median_uhz", "frequency_min_uhz", "frequency_max_uhz", "homes_power_w", "reporting")
VERDICTS = ("DELIVERED", "SHORT", "ABSENT", "DISPUTED")

type Rows = tuple[tuple[str | int, int], ...]


@dataclass(frozen=True, slots=True)
class Result:
    query_id: str
    rows: Rows
    result_sha256: str

    @classmethod
    def of(cls, query_id: str, rows: Rows) -> Result:
        return cls(query_id, rows, fingerprint(query_id, rows))

    def __getitem__(self, name: str) -> int:
        return next(value for key, value in self.rows if key == name)


def fingerprint(query_id: str, rows: Rows) -> str:
    """SHA-256 over the question and one line `name:value` per row, every line ending in a line feed: pulse's recipe."""
    lines = [query_id, *(f"{key}:{value}" for key, value in rows)]
    return hashlib.sha256("".join(f"{line}\n" for line in lines).encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class Event:
    event_id: str
    opened_at_us: int
    closed_at_us: int
    nadir_uhz: int
    nadir_at_us: int
    rocof_uhz_per_s: int


@dataclass(frozen=True, slots=True)
class Verdict:
    device_id: str
    verdict: str
    owed_j: int
    evidence_j: int
    metered_j: int
    accepted_j: int


@dataclass(frozen=True, slots=True)
class Manifest:
    deliveries: int
    accepted_j: int
    deliveries_sha256: str

    def matches(self, verdicts: list[Verdict]) -> bool:
        lines = sorted(f"{v.device_id}:{v.accepted_j}\n" for v in verdicts)
        return (
            len(verdicts) == self.deliveries
            and sum(v.accepted_j for v in verdicts) == self.accepted_j
            and hashlib.sha256("".join(lines).encode()).hexdigest() == self.deliveries_sha256
        )


def shown_name(device_id: str) -> str:
    """A device chooses its own id. One that is not a plain home number could be a sentence, so it is not shown."""
    if re.fullmatch(r"home-\d{1,8}", device_id, re.ASCII):
        return device_id
    return f"unnamed-{hashlib.sha256(device_id.encode()).hexdigest()[:8]}"


@dataclass(frozen=True, slots=True)
class Telemetry:
    """One of pulse's questions, about the time of one event."""

    scope: str
    metric: str
    from_us: int
    to_us: int
    step: int

    @property
    def query_id(self) -> str:
        return (
            f"/v1/telemetry/query?scope={self.scope}&metric={self.metric}"
            f"&from_us={self.from_us}&to_us={self.to_us}&step={self.step}"
        )

    @classmethod
    def during(cls, event: Event, scope: str, metric: str) -> Telemetry:
        if not re.fullmatch(r"grid|district-\d\d", scope, re.ASCII):
            raise ValueError("scope is grid or district-NN")
        if metric not in METRICS:
            raise ValueError(f"metric is one of {', '.join(METRICS)}")
        start, end = max(event.opened_at_us - BEFORE_US, 0), event.closed_at_us
        step = next(s for s in (1, 10, 60) if end - start < 600 * s * US or s == 60)
        size = step * US
        return cls(scope, metric, start // size * size, (end // size + 1) * size, step)

    @classmethod
    def read(cls, query_id: str) -> Telemetry | None:
        m = re.fullmatch(
            r"/v1/telemetry/query\?scope=([a-z0-9-]+)&metric=([a-z_]+)&from_us=(\d+)&to_us=(\d+)&step=(\d+)",
            query_id,
            re.ASCII,
        )
        return None if m is None else cls(m[1], m[2], int(m[3]), int(m[4]), int(m[5]))


type AskPulse = Callable[[Telemetry], Result | None]


@dataclass(slots=True)
class Notebook:
    """The questions one run may ask about one settled event, and the answers it got."""

    event: Event
    manifest: Manifest
    verdicts: list[Verdict]
    scenario: Scenario
    ask_pulse: AskPulse
    asked: dict[str, Result | None] = field(default_factory=dict)

    def path(self, name: str) -> str:
        return f"/v1/evidence/{self.event.event_id}/{name}"

    def basics(self) -> list[Result]:
        """What is known without asking pulse."""
        found = [self.ask(self.path(name)) for name in ("event", "reference", "verdicts", "manifest")]
        return [r for r in found if r is not None]

    def telemetry(self, scope: str, metric: str) -> Result | None:
        return self.ask(Telemetry.during(self.event, scope, metric).query_id)

    def curve(self, curve: Curve) -> Result | None:
        return self.ask(self.path(f"curve/{curve.deadband_uhz}/{curve.full_at_uhz}"))

    def ask(self, query_id: str) -> Result | None:
        """Asks once. None: the question is not one of ours, or there is no trustworthy answer."""
        if query_id not in self.asked:
            self.asked[query_id] = self._answer(query_id)
        return self.asked[query_id]

    def _answer(self, query_id: str) -> Result | None:
        if (question := Telemetry.read(query_id)) is not None:
            try:
                ours = Telemetry.during(self.event, question.scope, question.metric) == question
            except ValueError:
                return None
            found = self.ask_pulse(question) if ours else None
            honest = found is not None and found == Result.of(query_id, found.rows)
            return found if honest else None
        about = self.path("")
        rows = self._rows(query_id.removeprefix(about)) if query_id.startswith(about) else None
        return None if rows is None else Result.of(query_id, rows)

    def _rows(self, name: str) -> Rows | None:
        e, s = self.event, self.scenario
        match name.split("/"):
            case ["event"]:
                return (
                    ("opened_at_us", e.opened_at_us),
                    ("closed_at_us", e.closed_at_us),
                    ("lasted_us", e.closed_at_us - e.opened_at_us),
                    ("nadir_uhz", e.nadir_uhz),
                    ("nadir_at_us", e.nadir_at_us),
                    ("opened_to_nadir_us", e.nadir_at_us - e.opened_at_us),
                    ("steepest_per_s_uhz", e.rocof_uhz_per_s),
                )
            case ["reference"]:
                return (
                    ("nominal_uhz", s.nominal_uhz),
                    ("event_opens_below_uhz", s.open_below_uhz),
                    ("event_closes_above_uhz", s.close_above_uhz),
                    ("customers_cut_from_uhz", s.first_cut_uhz),
                    ("standard_deadband_uhz", s.curve.deadband_uhz),
                    ("standard_full_at_uhz", s.curve.full_at_uhz),
                )
            case ["manifest"]:
                return (("homes", self.manifest.deliveries), ("accepted_j", self.manifest.accepted_j))
            case ["verdicts"]:
                return self._verdicts()
            case ["curve", *distances] if re.fullmatch(r"[1-9]\d{0,8}/[1-9]\d{0,8}", "/".join(distances), re.ASCII):
                return self._curve(Curve(*map(int, distances)))
        return None

    def _curve(self, curve: Curve) -> Rows | None:
        s = self.scenario
        if curve.deadband_uhz >= curve.full_at_uhz:
            return None
        return (
            ("deadband_uhz", curve.deadband_uhz),
            ("full_at_uhz", curve.full_at_uhz),
            ("event_opens_below_uhz", s.open_below_uhz),
            ("asked_then_permille", curve.asked_permille(s.nominal_uhz, s.open_below_uhz)),
            ("standard_asks_then_permille", s.curve.asked_permille(s.nominal_uhz, s.open_below_uhz)),
        )

    def _verdicts(self) -> Rows:
        count = Counter(v.verdict for v in self.verdicts)
        rows: list[tuple[str | int, int]] = [("homes", len(self.verdicts))]
        rows += [(f"{kind.lower()}_homes", count[kind]) for kind in VERDICTS]
        for name in ("owed_j", "evidence_j", "metered_j", "accepted_j"):
            rows.append((name, sum(getattr(v, name) for v in self.verdicts)))
        for kind in VERDICTS[1:]:
            of_kind = [v for v in self.verdicts if v.verdict == kind]
            of_kind.sort(key=lambda v: (v.accepted_j - max(v.owed_j, v.evidence_j), v.device_id))
            for v in of_kind[:WORST]:
                at = f"{kind.lower()}/{shown_name(v.device_id)}"
                rows += [(f"{at}/{n}", getattr(v, n)) for n in ("owed_j", "evidence_j", "metered_j", "accepted_j")]
        return tuple(rows)

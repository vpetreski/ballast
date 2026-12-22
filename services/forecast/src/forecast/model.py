"""From the homes as they are now to the fleet's quantiles, through joint scenarios.

A scenario is one remembered day: how much harder than usual it was on the batteries, and which districts lost their
internet. Both are shared, so in one scenario all homes have the same bad day. Only then are the homes added up, and
only then are quantiles taken.
"""

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Self

import numpy as np
from numpy.typing import NDArray

type Ints = NDArray[np.int64]
type Floats = NDArray[np.float64]
type Keys = NDArray[np.uint64]

PROBABILITIES_MILLI = (100, 500, 900)
HOLD_S = 900  # a home must be able to give its rated power for 15 minutes
GOLDEN = np.uint64(0x9E3779B97F4A7C15)


@dataclass(frozen=True, slots=True)
class Fleet:
    """The homes that count now. One row per home; the order of the rows means nothing."""

    districts: tuple[str, ...]
    remembered_as: tuple[int, ...]  # for each of these districts, the one of the model's that it behaves like
    key: Keys
    district: Ints  # which of the districts
    rated_w: Ints
    spare_kwh: Floats  # above the household's floor and above what the promise itself needs
    known_w: int  # rated power of every known home, counted or not

    @property
    def eligible_share(self) -> float:
        return int(self.rated_w.sum()) / self.known_w if self.known_w else 0.0


@dataclass(frozen=True, slots=True)
class Period:
    """What is remembered about one of the six periods of a day."""

    usual: Floats  # [level]: log-odds that a home with this much to spare lasts to the end
    day: Floats  # [scenario]: how that day differed, for all homes alike, in log-odds
    reached: Floats  # [scenario, district]: share of homes that could be armed and did not break
    eligible_share: tuple[float, float]  # the range seen in training
    highest_promise: float  # the largest P10 of the backtest, as a share of all rated power


@dataclass(frozen=True, slots=True)
class Quantiles:
    p10_w: int
    p50_w: int
    p90_w: int

    def pairs(self) -> tuple[tuple[int, int], ...]:
        return tuple(zip(PROBABILITIES_MILLI, (self.p10_w, self.p50_w, self.p90_w), strict=True))


@dataclass(frozen=True, slots=True)
class Model:
    version: str
    step_kwh: float
    districts: tuple[str, ...]
    periods: tuple[Period, ...]

    @classmethod
    def load(cls, path: Path) -> Self:
        """Numbers in JSON: loading a model must never be able to run code. Its version is the hash of its bytes."""
        raw = path.read_bytes()
        data = json.loads(raw)
        periods = tuple(
            Period(
                usual=np.array(p["usual_milli"], np.float64) / 1000,
                day=np.array(p["day_milli"], np.float64) / 1000,
                reached=np.array(p["reached_milli"], np.float64) / 1000,
                eligible_share=(p["eligible_share_milli"][0] / 1000, p["eligible_share_milli"][1] / 1000),
                highest_promise=p["highest_promise_milli"] / 1000,
            )
            for p in data["periods"]
        )
        version = f"scenarios-{hashlib.sha256(raw).hexdigest()[:12]}"
        return cls(version, data["step_kwh"], tuple(data["districts"]), periods)

    def column(self, district_id: str) -> int:
        """Which remembered district this one behaves like. One the model never saw borrows another, always the same."""
        if district_id in self.districts:
            return self.districts.index(district_id)
        return int(home_key(district_id)) % len(self.districts)


def home_key(device_id: str) -> int:
    return int.from_bytes(hashlib.sha256(device_id.encode()).digest()[:8])


def luck(key: Keys, scenarios: int) -> Floats:
    """A number in [0, 1) for each home and scenario, from the home's id alone (splitmix64).

    No random generator with a state: a home keeps its luck whoever else is in the fleet, in whatever order the homes
    arrived and after a restart. That is why one more healthy home can never lower a forecast.
    """
    z = key[:, None] + np.arange(1, scenarios + 1, dtype=np.uint64) * GOLDEN
    z = (z ^ (z >> np.uint64(30))) * np.uint64(0xBF58476D1CE4E5B9)
    z = (z ^ (z >> np.uint64(27))) * np.uint64(0x94D049BB133111EB)
    z ^= z >> np.uint64(31)
    lucky: Floats = (z >> np.uint64(11)).astype(np.float64) * 2.0**-53
    return lucky


def level(spare_kwh: Floats, step_kwh: float, levels: int) -> Ints:
    """The training counts homes by these levels and the service looks them up by the same, so that a home is judged as
    the homes were from which that was learned. Interpolating would treat a battery just below its charge limit as one
    that is half way to being used."""
    return np.clip(np.rint(spare_kwh / step_kwh), 0, levels - 1).astype(np.int64)


def chances(period: Period, step_kwh: float, district: int, spare_kwh: Floats) -> Floats:
    """[home, scenario]: how likely a home with this much to spare is still there at the end of the period."""
    odds = period.usual[level(spare_kwh, step_kwh, len(period.usual))][:, None] + period.day
    chance: Floats = period.reached[:, district] / (1 + np.exp(-odds))
    return chance


def scenarios(period: Period, step_kwh: float, fleet: Fleet) -> Ints:
    """[scenario, district]: the watts that would have been there on each remembered day."""
    count = len(period.day)
    power = np.zeros((count, len(fleet.districts)), np.int64)
    for d, remembered_as in enumerate(fleet.remembered_as):
        here = fleet.district == d
        there = luck(fleet.key[here], count) < chances(period, step_kwh, remembered_as, fleet.spare_kwh[here])
        power[:, d] = fleet.rated_w[here] @ there
    return power


def quantiles(power_w: Ints) -> Quantiles:
    """Of one sum per scenario. Always a value that occurred, so watts stay whole."""
    p10, p50, p90 = np.quantile(power_w, [p / 1000 for p in PROBABILITIES_MILLI], method="inverted_cdf")
    return Quantiles(int(p10), int(p50), int(p90))


def careful(q: Quantiles, period: Period, fleet: Fleet) -> Quantiles:
    """Lowers the P10 of a fleet unlike any in training. Only downwards: nobody sells the other side.

    Fewer eligible homes than ever seen: in proportion to how far outside. More than ever seen: no promise larger than
    the largest one that was ever tested. Both keep the rule that one more healthy home never lowers the forecast.
    """
    lowest = period.eligible_share[0]
    trust = min(1.0, fleet.eligible_share / lowest) if lowest > 0 else 1.0
    return Quantiles(min(int(q.p10_w * trust), int(period.highest_promise * fleet.known_w)), q.p50_w, q.p90_w)

"""An invented past for an invented fleet. Every number here is an assumption, none is a measurement.

It exists because the island is fictional and so has no history. It was written to contain what makes a real fleet hard
to promise: homes that share the weather, districts that share a cable, and households that differ. The seed is fixed.
"""

import tomllib
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from forecast.model import HOLD_S, Floats, Ints

HOMES = tomllib.loads((Path(__file__).parents[3] / "scenario/island.toml").read_text())["homes"]
SLOTS_PER_HOUR = 2
DAY = 24 * SLOTS_PER_HOUR
PERIOD = 4 * SLOTS_PER_HOUR
LEAD = 1 * SLOTS_PER_HOUR  # a forecast is made one hour before its period
PERIODS_PER_DAY = DAY // PERIOD
FIRST_HOUR = 18  # scenario time 0 is a summer evening
NEEDED_KWH = HOMES["rated_power_w"] * HOLD_S / 3.6e6

type Bools = NDArray[np.bool_]
type Reals = NDArray[np.float32]


@dataclass(frozen=True)
class Assumptions:
    seed: int = 20261222
    homes: int = 2000
    days: int = 728
    # Weather, one value a day for the whole island. No seasons: it is always the warm half of the year.
    temperature_c: float = 25.0
    temperature_sd: float = 3.0
    temperature_memory: float = 0.8  # correlation with yesterday
    clearness: float = 0.75  # share of a clear day's sun
    clearness_sd: float = 0.2
    clearness_memory: float = 0.5
    clearness_district_sd: float = 0.07
    # Households.
    load_kwh_per_day: float = 10.0
    load_home_sd: float = 0.4  # of the logarithm: large and small households
    load_day_sd: float = 0.25  # of the logarithm: guests, laundry
    load_slot_sd: float = 0.5
    weekend: float = 1.1
    cooled_share: float = 0.6
    cooling_per_c: float = 0.08  # more load per degree above 24, from noon to midnight, in cooled homes
    # Batteries stop charging at 80 %, where the scenario's fleet stands: room to take power in, and a longer life.
    charge_limit: float = 0.8
    # Sun on the roof and cheap power at night.
    solar_kwp: float = 4.0
    solar_home_sd: float = 0.3
    solar_peak: float = 0.75  # kW per kWp at noon on a clear day
    night_kw: float = 2.5  # topped up from the grid between 1 and 5 o'clock
    # What breaks: how often a day, and for how many hours on average.
    home_offline: tuple[float, float] = (1 / 45, 6.0)
    district_offline: tuple[float, float] = (1 / 60, 3.0)
    island_offline: tuple[float, float] = (1 / 90, 2.0)  # takes each district with probability one half
    fault: tuple[float, float] = (1 / 500, 96.0)


# Relative household load for each hour of the day.
LOAD_SHAPE = np.array(
    [
        0.6,
        0.5,
        0.45,
        0.45,
        0.45,
        0.5,
        0.8,
        1.1,
        1.0,
        0.9,
        0.85,
        0.9,
        1.0,
        0.95,
        0.85,
        0.85,
        1.0,
        1.3,
        1.7,
        1.9,
        1.9,
        1.7,
        1.3,
        0.9,
    ]
)


@dataclass(frozen=True)
class History:
    """One row per period, one column per home. A forecast may know `spare` and `eligible`; the rest comes after it."""

    district: Ints
    spare_kwh: Reals  # as last reported, above floor and need
    eligible: Bools
    drawn_kwh: Reals  # the deepest the household went from then to the end of the period
    reached: Bools  # online when orders go out, and no fault until the end
    kept: Bools

    @property
    def periods(self) -> int:
        return len(self.kept)


@dataclass
class Watch:
    """One period being observed, from the hour before it."""

    start: int
    spare: Floats
    eligible: Bools
    used_before: Floats
    drawn: Floats
    lowest: Floats
    reached: Bools


def remembered(rng: np.random.Generator, days: int, mean: float, sd: float, memory: float) -> Floats:
    """A daily series that leans on yesterday."""
    out = np.empty(days)
    x = rng.normal()
    for day in range(days):
        x = memory * x + np.sqrt(1 - memory**2) * rng.normal()
        out[day] = mean + sd * x
    return out


def broken(rng: np.random.Generator, now: Bools, rate: tuple[float, float]) -> Bools:
    """The next half hour of something that fails and is repaired."""
    per_day, hours = rate
    draw = rng.random(now.shape)
    return np.where(now, draw >= 1 / (hours * SLOTS_PER_HOUR), draw < per_day / DAY)


def lognormal(rng: np.random.Generator, sd: float, size: int) -> Floats:
    """With mean one."""
    return rng.lognormal(-(sd**2) / 2, sd, size)


def simulate(a: Assumptions) -> History:  # noqa: PLR0915 - one pass over time reads best in one piece
    rng = np.random.default_rng(a.seed)
    n, districts = a.homes, HOMES["districts"]
    full, floor = a.charge_limit * HOMES["capacity_kwh"], HOMES["household_floor"] * HOMES["capacity_kwh"]
    district = np.arange(n) % districts

    warm_up = 14
    days = warm_up + a.days + 1
    temperature = remembered(rng, days, a.temperature_c, a.temperature_sd, a.temperature_memory)
    clearness = remembered(rng, days, a.clearness, a.clearness_sd, a.clearness_memory)

    size = lognormal(rng, a.load_home_sd, n) * a.load_kwh_per_day
    cooled = rng.random(n) < a.cooled_share
    panels = lognormal(rng, a.solar_home_sd, n) * a.solar_kwp
    shape = LOAD_SHAPE / LOAD_SHAPE.sum()

    stored = np.full(n, full)
    reported = stored - floor - NEEDED_KWH
    healthy = np.ones(n, np.bool_)
    used = np.zeros(n)  # taken from the battery since the beginning, or wanted from it when it was empty
    offline, faulty = np.zeros(n, np.bool_), np.zeros(n, np.bool_)
    cut, incident = np.zeros(districts, np.bool_), np.zeros(1, np.bool_)
    in_incident = np.zeros(districts, np.bool_)
    today = np.ones(n)
    sky = np.ones(districts)

    first = warm_up * DAY + FIRST_HOUR * SLOTS_PER_HOUR
    last = first + a.days * DAY
    watches: list[Watch] = []
    done: list[tuple[Floats, Bools, Floats, Bools, Bools]] = []

    for slot in range(last + 1):
        day, hour = slot // DAY, (slot % DAY) / SLOTS_PER_HOUR
        if slot % DAY == 0:
            today = lognormal(rng, a.load_day_sd, n) * (a.weekend if day % 7 >= 5 else 1.0)
            sky = np.clip(clearness[day] + rng.normal(0, a.clearness_district_sd, districts), 0.1, 1.0)

        # State at the beginning of this half hour: what a period is judged by.
        spare = stored - floor - NEEDED_KWH
        online = ~(offline | cut[district] | (incident[0] & in_incident[district]))
        reported = np.where(online, spare, reported)
        healthy = np.where(online, ~faulty, healthy)
        for w in watches:
            if slot == w.start:
                w.reached = online.copy()
            if slot >= w.start:
                w.drawn = np.maximum(w.drawn, used - w.used_before)
                w.lowest = np.minimum(w.lowest, spare)
                w.reached &= ~faulty
        if watches and slot == watches[0].start + PERIOD:
            w = watches.pop(0)
            kept = w.eligible & w.reached & (w.lowest >= 0)
            done.append((w.spare, w.eligible, w.drawn, w.reached, kept))
        if slot >= first - LEAD and (slot - first + LEAD) % PERIOD == 0 and slot + LEAD + PERIOD <= last:
            eligible = healthy & (reported >= 0)
            watches.append(
                Watch(slot + LEAD, reported, eligible, used.copy(), np.zeros(n), np.full(n, np.inf), eligible)
            )

        # The half hour itself.
        heat = max(0.0, temperature[day] - 24) * a.cooling_per_c if hour >= 12 else 0.0
        load = (
            size * today * shape[int(hour)] / SLOTS_PER_HOUR * lognormal(rng, a.load_slot_sd, n) * (1 + heat * cooled)
        )
        sun = max(0.0, np.sin(np.pi * (hour + 0.25 - 6) / 13)) if 6 <= hour < 19 else 0.0
        solar = panels * a.solar_peak * sun * sky[district] / SLOTS_PER_HOUR
        wanted = np.clip(full - stored, 0, a.night_kw / SLOTS_PER_HOUR) if 1 <= hour < 5 else 0.0
        net = load - solar - wanted
        after = np.minimum(stored - net, full)  # sun that finds the battery full is lost
        used += stored - after
        stored = np.maximum(after, floor)

        offline, faulty = broken(rng, offline, a.home_offline), broken(rng, faulty, a.fault)
        cut = broken(rng, cut, a.district_offline)
        was = incident[0]
        incident = broken(rng, incident, a.island_offline)
        if incident[0] and not was:
            in_incident = rng.random(districts) < 0.5

    spare_kwh, eligible, drawn, reached, kept = (np.stack(column) for column in zip(*done, strict=True))
    return History(district, spare_kwh.astype(np.float32), eligible, drawn.astype(np.float32), reached, kept)

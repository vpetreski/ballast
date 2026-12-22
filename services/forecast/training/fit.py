"""Learns the usual, and remembers how each day differed from it."""

import numpy as np
from sklearn.isotonic import IsotonicRegression

from forecast.model import Fleet, Floats, Keys, Period, home_key
from training.synthetic import HOMES, NEEDED_KWH, PERIODS_PER_DAY, Assumptions, Bools, History, Reals

STEP_KWH = 0.25
FULL_KWH = HOMES["capacity_kwh"] * (Assumptions.charge_limit - HOMES["household_floor"]) - NEEDED_KWH
LEVELS = round(FULL_KWH / STEP_KWH) + 1  # the last level is a battery at its charge limit
WINDOW = 364  # days remembered: 52 whole weeks
NEVER_CERTAIN = 0.002


def fit(history: History, until: int) -> tuple[Period, ...]:
    """Uses the WINDOW days before period `until` and nothing else. Only a backtest can tell the highest promise."""
    return tuple(_learn(history, _same_time_of_day(until, of_day)) for of_day in range(PERIODS_PER_DAY))


def _same_time_of_day(until: int, of_day: int) -> slice:
    first = until - WINDOW * PERIODS_PER_DAY
    if first < 0:
        raise ValueError(f"{WINDOW} days of history are needed before period {until}")
    return slice(first + (of_day - first) % PERIODS_PER_DAY, until, PERIODS_PER_DAY)


def _learn(history: History, days: slice) -> Period:
    eligible, reached = history.eligible[days], history.reached[days]
    asked, lasted = _count(history.spare_kwh[days], history.drawn_kwh[days], eligible)
    curve = _usual(asked.sum(axis=0), lasted.sum(axis=0))
    districts = range(history.district.max() + 1)
    counted = np.stack([eligible[:, history.district == d].sum(axis=1) for d in districts], axis=1)
    there = np.stack([(eligible & reached)[:, history.district == d].sum(axis=1) for d in districts], axis=1)
    share = eligible.mean(axis=1)
    return Period(
        usual=curve.round(3),
        day=_differences(asked, lasted.sum(axis=1), curve).round(3),
        reached=np.where(counted > 0, there / np.maximum(counted, 1), 1.0).round(3),
        eligible_share=(float(share.min().round(3)), float(share.max().round(3))),
        highest_promise=1.0,
    )


def _count(spare: Reals, drawn: Reals, eligible: Bools) -> tuple[Floats, Floats]:
    """[day, level]: homes that had about this much to spare, and those of them whose household needed no more."""
    level = np.clip(np.rint(spare / STEP_KWH), 0, LEVELS - 1).astype(np.int64)
    cell = level + np.arange(len(spare))[:, None] * LEVELS
    asked = np.bincount(cell[eligible], minlength=len(spare) * LEVELS)
    lasted = np.bincount(cell[eligible & (drawn <= spare)], minlength=len(spare) * LEVELS)
    return asked.reshape(-1, LEVELS).astype(np.float64), lasted.reshape(-1, LEVELS).astype(np.float64)


def _usual(asked: Floats, lasted: Floats) -> Floats:
    """For each level, the log-odds that a home lasts, over all days. Isotonic: more to spare never lasts shorter."""
    seen = asked > 0
    line = IsotonicRegression(y_min=NEVER_CERTAIN, y_max=1 - NEVER_CERTAIN, out_of_bounds="clip")
    line.fit(np.flatnonzero(seen), lasted[seen] / asked[seen], sample_weight=asked[seen])
    share: Floats = line.predict(np.arange(LEVELS))
    odds: Floats = np.log(share / (1 - share))
    return odds


def _differences(asked: Floats, lasted: Floats, curve: Floats) -> Floats:
    """For each day the one number that, added to the usual log-odds, gives as many homes as really lasted."""
    low, high = np.full(len(asked), -6.0), np.full(len(asked), 6.0)
    for _ in range(30):
        middle = (low + high) / 2
        expected = (asked / (1 + np.exp(-(curve + middle[:, None])))).sum(axis=1)
        low, high = np.where(expected < lasted, middle, low), np.where(expected < lasted, high, middle)
    found: Floats = (low + high) / 2
    return found


def fleet_at(history: History, period: int, keys: Keys) -> Fleet:
    """What the service would have seen one hour before this period."""
    counts = history.eligible[period]
    spare: Floats = history.spare_kwh[period][counts].astype(np.float64)
    rated = np.full(len(spare), HOMES["rated_power_w"], np.int64)
    districts = range(history.district.max() + 1)
    names = tuple(f"district-{d:02d}" for d in districts)
    return Fleet(
        names,
        tuple(districts),
        keys[counts],
        history.district[counts],
        rated,
        spare,
        HOMES["rated_power_w"] * len(counts),
    )


def device_keys(homes: int) -> Keys:
    return np.array([home_key(f"home-{n:05d}") for n in range(1, homes + 1)], np.uint64)

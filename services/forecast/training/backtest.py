"""Replays the second year: every forecast is made with what was known one hour before its period, then judged."""

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from sklearn.ensemble import HistGradientBoostingRegressor

from forecast.model import (
    PROBABILITIES_MILLI,
    Fleet,
    Floats,
    Ints,
    Period,
    careful,
    chances,
    luck,
    quantiles,
    scenarios,
)
from training.fit import STEP_KWH, WINDOW, device_keys, fit, fleet_at
from training.synthetic import FIRST_HOUR, HOMES, PERIODS_PER_DAY, History

FOLD = 28 * PERIODS_PER_DAY  # the model learns again every four weeks
TAUS = np.array(PROBABILITIES_MILLI) / 1000
WEEK = 7 * PERIODS_PER_DAY


@dataclass(frozen=True)
class Backtest:
    periods: Ints  # which ones were forecast
    kept: Floats  # share of rated power that was there
    forecasts: dict[str, Floats]  # method -> [period, quantile], as a share of rated power


def folds(history: History) -> list[tuple[int, int]]:
    first = WINDOW * PERIODS_PER_DAY
    return [(origin, min(origin + FOLD, history.periods)) for origin in range(first, history.periods, FOLD)]


def run(history: History, *, only_shipped: bool = False) -> Backtest:
    kept = history.kept.mean(axis=1)
    keys = device_keys(history.kept.shape[1])
    parts: dict[str, list[Floats]] = {}
    for origin, end in folds(history):
        test = np.arange(origin, end)
        if not only_shipped:
            for name, method in METHODS.items():
                parts.setdefault(name, []).append(method(history, kept, origin, test))
        for name, rows in _by_adding_homes(history, origin, test, keys, only_shipped=only_shipped).items():
            parts.setdefault(name, []).append(rows)
    tested = np.arange(folds(history)[0][0], history.periods)
    forecasts = {name: np.concatenate(rows) for name, rows in parts.items()}
    return Backtest(tested, kept[tested], forecasts)


def _past(origin: int, period: int, lag: int = 0) -> slice:
    """The same time of day in the training window, leaving room for a lag."""
    first = origin - WINDOW * PERIODS_PER_DAY
    first += (period - first) % PERIODS_PER_DAY
    return slice(first + -(-lag // PERIODS_PER_DAY) * PERIODS_PER_DAY, origin, PERIODS_PER_DAY)


def nameplate(_history: History, _kept: Floats, _origin: int, test: np.ndarray) -> Floats:
    return np.ones((len(test), 3))


def eligible_now(history: History, _kept: Floats, _origin: int, test: np.ndarray) -> Floats:
    return np.repeat(history.eligible[test].mean(axis=1)[:, None], 3, axis=1)


def usual(_history: History, kept: Floats, origin: int, test: np.ndarray) -> Floats:
    """The quantiles of the same time of day over the past year."""
    return np.stack([np.quantile(kept[_past(origin, p)], TAUS) for p in test])


def _like(lag: int) -> Callable[[History, Floats, int, np.ndarray], Floats]:
    """As it was `lag` periods ago, plus the quantiles of the error this made during the past year."""

    def forecast(_history: History, kept: Floats, origin: int, test: np.ndarray) -> Floats:
        rows = []
        for p in test:
            past = np.arange(*_past(origin, p, lag).indices(origin))
            rows.append(kept[p - lag] + np.quantile(kept[past] - kept[past - lag], TAUS))
        return np.stack(rows)

    return forecast


def features(history: History, periods: np.ndarray) -> Floats:
    """Only what the running service knows as well: the time of day and the homes' last reports."""
    rows = []
    for p in periods:
        spare = history.spare_kwh[p][history.eligible[p]]
        rows.append(
            [p % PERIODS_PER_DAY, history.eligible[p].mean(), spare.mean(), *np.quantile(spare, [0.1, 0.25, 0.5])]
        )
    return np.array(rows)


def boosted(history: History, kept: Floats, origin: int, test: np.ndarray) -> Floats:
    """Gradient boosting, one model per quantile, on the fleet's kept share."""
    past = np.arange(origin - WINDOW * PERIODS_PER_DAY, origin - 1)  # the last one is still running
    known, asked = features(history, past), features(history, test)
    out = [
        HistGradientBoostingRegressor(
            loss="quantile",
            quantile=tau,
            learning_rate=0.05,
            max_iter=200,
            max_leaf_nodes=15,
            categorical_features=[0],
            random_state=0,
        )
        .fit(known, kept[past])
        .predict(asked)
        for tau in TAUS
    ]
    return np.sort(np.stack(out, axis=1), axis=1)


METHODS = {
    "nameplate": nameplate,
    "eligible now": eligible_now,
    "last period": _like(2),  # the one before is still running when the forecast is made
    "last week": _like(WEEK),
    "usual for the hour": usual,
    "gradient boosting": boosted,
}
SHIPPED = "joint scenarios"


def _by_adding_homes(
    history: History, origin: int, test: np.ndarray, keys: np.ndarray, *, only_shipped: bool
) -> dict[str, Floats]:
    """The shipped model and the shortcuts it exists to avoid, all with the same chances for the same homes."""
    periods = fit(history, origin)
    whole = HOMES["rated_power_w"] * len(keys)
    rows: dict[str, list[Floats]] = {}
    for p in test:
        fleet, period = fleet_at(history, p, keys), periods[p % PERIODS_PER_DAY]
        power = scenarios(period, STEP_KWH, fleet)
        q = careful(quantiles(power.sum(axis=1)), period, fleet)
        forecasts = {SHIPPED: np.array([q.p10_w, q.p50_w, q.p90_w])}
        if not only_shipped:
            forecasts |= _shortcuts(fleet, period, power)
        for name, watts in forecasts.items():
            rows.setdefault(name, []).append(watts / whole)
    return {name: np.stack(r) for name, r in rows.items()}


def _shortcuts(fleet: Fleet, period: Period, power: Ints) -> dict[str, Floats]:
    rated_w = HOMES["rated_power_w"]
    chance = np.empty(len(fleet.key))
    for d, remembered_as in enumerate(fleet.remembered_as):
        here = fleet.district == d
        chance[here] = chances(period, STEP_KWH, remembered_as, fleet.spare_kwh[here]).mean(axis=1)
    alone = luck(fleet.key, WINDOW) < chance[:, None]
    return {
        # One home is there or it is not, so its own quantile is all or nothing.
        "sum of homes' quantiles": np.array([rated_w * (1 - chance < tau).sum() for tau in TAUS]),
        "sum of districts' quantiles": np.quantile(power, TAUS, axis=0, method="inverted_cdf").sum(axis=1),
        "independent homes": np.quantile(rated_w * alone.sum(axis=0), TAUS, method="inverted_cdf"),
    }


def pinball(kept: Floats, forecast: Floats) -> Floats:
    """The loss that quantiles minimise, averaged over the three of them."""
    miss = kept[:, None] - forecast
    loss: Floats = np.maximum(TAUS * miss, (TAUS - 1) * miss).mean(axis=1)
    return loss


def interval(values: Floats, week: int) -> tuple[float, float]:
    """95 % for the mean, drawing whole weeks again: neighbouring days share their weather and are not independent."""
    weeks = values[: len(values) // week * week].reshape(-1, week).mean(axis=1)
    again = np.random.default_rng(1).choice(weeks, (10_000, len(weeks))).mean(axis=1)
    low, high = np.quantile(again, [0.025, 0.975])
    return float(low), float(high)


type Score = dict[str, float]


def score(b: Backtest, name: str, of_day: int | None = None) -> Score:
    """Everything in percent. `of_day` picks one of the six periods of the day."""
    pick = np.ones(len(b.kept), np.bool_) if of_day is None else b.periods % PERIODS_PER_DAY == of_day
    f, kept = b.forecasts[name][pick], b.kept[pick]
    p10_kept = f[:, 0] <= kept
    missing = np.maximum(f[:, 0] - kept, 0)
    low, high = interval(p10_kept.astype(np.float64), WEEK if of_day is None else 7)
    percent = {
        "p10_kept": p10_kept.mean(),
        "p10_kept_low": low,
        "p10_kept_high": high,
        "p50_kept": (f[:, 1] <= kept).mean(),
        "p90_kept": (f[:, 2] <= kept).mean(),
        "promised": f[:, 0].mean(),
        "missing_when_broken": missing[~p10_kept].mean() if (~p10_kept).any() else 0.0,
    }
    return {"pinball": round(100 * float(pinball(kept, f).mean()), 3)} | {
        k: round(100 * float(v), 1) for k, v in percent.items()
    }


def hour(period_of_day: int) -> str:
    start = (FIRST_HOUR + 4 * period_of_day) % 24
    return f"{start:02d}:00"

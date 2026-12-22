"""The training: nothing from the future gets in, and what is committed is what the code makes."""

import json
from dataclasses import replace

import numpy as np
import pytest

from forecast.model import Model, careful, level, quantiles, scenarios
from training import backtest, train
from training.card import card
from training.fit import STEP_KWH, WINDOW, device_keys, fit, fleet_at
from training.synthetic import PERIODS_PER_DAY, Assumptions, History, simulate


@pytest.fixture(scope="module")
def history() -> History:
    return simulate(Assumptions(homes=100, days=WINDOW + 35))


def test_forecasts_use_only_the_past(history: History) -> None:
    """Everything that happened from the origin on is replaced by noise. No method may notice, except in what it was
    allowed to see: the last reports before each period."""
    origin = WINDOW * PERIODS_PER_DAY
    rng = np.random.default_rng(0)

    def spoil(column: np.ndarray) -> np.ndarray:
        out = column.copy()
        out[origin:] = rng.permuted(out[origin:], axis=None)
        return out

    spoiled = replace(
        history,
        drawn_kwh=spoil(history.drawn_kwh),
        reached=spoil(history.reached),
        kept=spoil(history.kept),
    )
    assert not np.array_equal(spoiled.kept, history.kept)
    first_day = np.arange(origin, origin + 1)
    keys = device_keys(100)
    for h in (history, spoiled):
        assert h.kept[:origin].tobytes() == history.kept[:origin].tobytes()
    for name, method in backtest.METHODS.items():
        want, got = (method(h, h.kept.mean(axis=1), origin, first_day) for h in (history, spoiled))
        assert np.array_equal(want, got), name

    def shipped(h: History) -> list[tuple[tuple[int, int], ...]]:
        periods = fit(h, origin)
        out = []
        for p in range(origin, h.periods):
            fleet, period = fleet_at(h, p, keys), periods[p % PERIODS_PER_DAY]
            out.append(careful(quantiles(scenarios(period, STEP_KWH, fleet).sum(axis=1)), period, fleet).pairs())
        return out

    assert shipped(history) == shipped(spoiled)


def test_fitting_needs_a_whole_window(history: History) -> None:
    with pytest.raises(ValueError, match="days of history"):
        fit(history, WINDOW * PERIODS_PER_DAY - 1)


def test_the_model_reproduces_the_days_it_remembers(history: History) -> None:
    """With the homes of a remembered day, the scenario of that day gives as many homes as really lasted."""
    until = WINDOW * PERIODS_PER_DAY
    evening = fit(history, until)[0]
    for scenario, p in ((0, 0), (100, 600), (363, 363 * 6)):
        spare = history.spare_kwh[p][history.eligible[p]].astype(np.float64)
        odds = evening.usual[level(spare, STEP_KWH, len(evening.usual))]
        expected = (1 / (1 + np.exp(-odds - evening.day[scenario]))).sum()
        really = (history.eligible[p] & (history.drawn_kwh[p] <= history.spare_kwh[p])).sum()
        assert expected == pytest.approx(really, abs=0.5)


def test_the_committed_model_is_the_one_the_committed_numbers_are_about() -> None:
    metrics = json.loads(train.METRICS.read_text())
    assert Model.load(train.MODEL).version == metrics["model_version"]
    assert card(metrics) == train.CARD.read_text()


def test_quantiles_are_honest() -> None:
    """The claim of this service, on the committed backtest: nine in ten lies inside the interval."""
    shipped = json.loads(train.METRICS.read_text())["all_day"][backtest.SHIPPED]
    assert shipped["p10_kept_low"] <= 90 <= shipped["p10_kept_high"]

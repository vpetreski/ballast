"""The training: nothing from the future gets in, and the committed model is what the code makes."""

import json
from dataclasses import replace

import numpy as np
import pytest

from forecast.model import Model, level
from training import backtest, train
from training.card import card, off_target
from training.fit import STEP_KWH, WINDOW, fit
from training.synthetic import PERIODS_PER_DAY, Assumptions, History, simulate


@pytest.fixture(scope="module")
def history() -> History:
    return simulate(Assumptions(homes=100, days=WINDOW + 28))


def test_forecasts_use_only_the_past(history: History) -> None:
    """A whole fold, by every method. At several moments all that is not known yet is replaced by noise: what the
    running period and all after it will keep, and the reports of the homes from the next period but one on. No forecast
    made until then may notice."""
    ((first, end),) = backtest.folds(history)
    rng = np.random.default_rng(0)
    want = backtest.run(history).forecasts
    for running in range(first - 1, end - 1, 19):  # 19 and 6 have no common factor: every time of day has its turn

        def spoil(column: np.ndarray, start: int) -> np.ndarray:
            out = column.copy()
            out[start:] = rng.permuted(out[start:], axis=None)
            return out

        spoiled = replace(
            history,
            drawn_kwh=spoil(history.drawn_kwh, running),
            reached=spoil(history.reached, running),
            kept=spoil(history.kept, running),
            spare_kwh=spoil(history.spare_kwh, running + 2),
            eligible=spoil(history.eligible, running + 2),
        )
        made = running + 2 - first  # so many forecasts of this fold are made by now, the last one for the next period
        for name, got in backtest.run(spoiled).forecasts.items():
            assert np.array_equal(got[:made], want[name][:made]), f"{name}, while period {running} is running"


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


def test_the_committed_model_and_its_numbers_are_what_the_code_makes() -> None:
    """Learns and judges the shipped model again. The baselines and the other worlds take minutes: `./check train`."""
    whole = simulate(Assumptions())
    again = backtest.run(whole, only_shipped=True)
    assert train.model(whole, again) == train.MODEL.read_text()
    metrics = json.loads(train.METRICS.read_text())
    assert backtest.score(again, backtest.SHIPPED) == metrics["all_day"][backtest.SHIPPED]
    assert {backtest.hour(n): backtest.score(again, backtest.SHIPPED, n) for n in range(PERIODS_PER_DAY)} == metrics[
        "shipped_by_hour"
    ]


def test_the_model_card_is_about_the_committed_model() -> None:
    metrics = json.loads(train.METRICS.read_text())
    assert Model.load(train.MODEL).version == metrics["model_version"]
    assert card(metrics) == train.CARD.read_text()


def test_quantiles_are_as_honest_as_the_readme_says() -> None:
    """On the committed backtest nine in ten lies inside the interval over the whole day and in three of its periods.
    The other three are known: too few promises kept in the evening, too many at 02:00 and 06:00."""
    metrics = json.loads(train.METRICS.read_text())
    missed = {"all day": off_target(metrics["all_day"][backtest.SHIPPED])}
    missed |= {start: off_target(s) for start, s in metrics["shipped_by_hour"].items()}
    assert {when: how for when, how in missed.items() if how} == {
        "18:00": "too few",
        "02:00": "too many",
        "06:00": "too many",
    }

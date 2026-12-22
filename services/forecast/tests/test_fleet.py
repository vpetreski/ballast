import random
from dataclasses import replace

import pytest
from ballast.device.v1.device_pb2 import DEVICE_HEALTH_DEGRADED, DEVICE_HEALTH_OK, DeviceState
from hypothesis import given, settings
from hypothesis import strategies as st

from forecast.fleet import KWH, Home, Homes
from forecast.model import Quantiles, careful, quantiles, scenarios
from tests.worlds import EVENING, MODEL, home, reports


def promised(homes: Homes) -> Quantiles:
    fleet = homes.fleet(MODEL)
    return careful(quantiles(scenarios(EVENING, MODEL.step_kwh, fleet).sum(axis=1)), EVENING, fleet)


def told(messages: list[Home]) -> Homes:
    homes = Homes()
    for m in messages:
        homes.take(m)
    return homes


@settings(deadline=None)
@given(st.lists(reports(), min_size=1, max_size=60), st.randoms(use_true_random=False))
def test_order_and_duplicates_change_nothing(messages: list[Home], rng: random.Random) -> None:
    again = messages + rng.choices(messages, k=len(messages))
    rng.shuffle(again)
    assert promised(told(messages)) == promised(told(again))


@settings(deadline=None)
@given(st.lists(reports(), max_size=60), st.integers(1, 40), st.floats(1.25, 8))
def test_one_more_healthy_home_never_lowers_a_quantile(messages: list[Home], n: int, above_floor_kwh: float) -> None:
    """Whether it is new or was broken before, and also where the fleet is outside the range of the training."""
    homes = told([m for m in messages if m.device_id != home(n).device_id or not m.eligible])
    before = promised(homes) if len(homes) else Quantiles(0, 0, 0)
    homes.take(home(n, at_us=9, above_floor_kwh=above_floor_kwh))
    after = promised(homes)
    assert after.p10_w >= before.p10_w
    assert after.p50_w >= before.p50_w
    assert after.p90_w >= before.p90_w


@settings(deadline=None)
@given(st.lists(reports(), min_size=1, max_size=60))
def test_quantiles_never_cross_and_never_pass_what_is_there(messages: list[Home]) -> None:
    homes = told(messages)
    q = promised(homes)
    assert 0 <= q.p10_w <= q.p50_w <= q.p90_w <= int(homes.fleet(MODEL).rated_w.sum())


def test_a_home_counts_with_fifteen_minutes_of_full_power_above_the_floor() -> None:
    just = home(1, above_floor_kwh=1.25)
    assert just.eligible
    assert not replace(just, above_floor_j=just.above_floor_j - 1).eligible
    assert not replace(just, healthy=False).eligible


def test_reads_a_report() -> None:
    m = DeviceState(
        device_id="home-1",
        district_id="d",
        rated_power_w=5000,
        stored_j=8 * KWH,
        household_floor_j=2 * KWH,
        health=DEVICE_HEALTH_OK,
    )
    assert Home.read(m) == Home(0, "home-1", "d", 5000, 6 * KWH, healthy=True)
    m.health = DEVICE_HEALTH_DEGRADED
    assert not Home.read(m).eligible
    m.stored_j = -1
    with pytest.raises(ValueError, match="negative"):
        Home.read(m)


def test_a_home_that_only_accepted_an_order_is_no_news() -> None:
    homes = Homes()
    assert homes.take(home(1))
    assert not homes.take(home(1, at_us=5))
    assert homes.take(home(1, at_us=6, above_floor_kwh=5.0))
    assert not homes.take(home(1, at_us=5))

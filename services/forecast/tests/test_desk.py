from hypothesis import given
from hypothesis import strategies as st

from forecast import desk
from forecast.clock import Anchor
from forecast.desk import LEAD_US, PERIOD_US, US, Published

SENT = Published(3, "forecast-0-fleet-r3", 0, "m", ((100, 100_000), (500, 110_000), (900, 120_000)))


def test_the_first_period_is_forecast_at_once_and_the_next_an_hour_ahead() -> None:
    assert desk.period_start(0) == 0
    assert desk.period_start(PERIOD_US - LEAD_US - 1) == 0
    assert desk.period_start(PERIOD_US - LEAD_US) == PERIOD_US
    assert desk.next_revision(5 * US, 0, None, 1, event_open=True) == 1


@given(p10_w=st.integers(0, 200_000), event_open=st.booleans(), late_us=st.integers(0, PERIOD_US))
def test_revises_only_a_material_change_before_the_period(p10_w: int, event_open: bool, late_us: int) -> None:
    before = desk.next_revision(PERIOD_US - 1, PERIOD_US, SENT, p10_w, event_open=event_open)
    assert before == (4 if abs(p10_w - 100_000) > 5_000 and not event_open else None)
    assert desk.next_revision(PERIOD_US + late_us, PERIOD_US, SENT, p10_w, event_open=event_open) is None


def test_waits_for_the_fleet_but_not_for_ever() -> None:
    assert desk.enough(50, 50, 0)
    assert not desk.enough(49, 50, 1)
    assert desk.enough(45, 50, 5)
    assert not desk.enough(44, 50, 60)


def test_the_id_carries_the_revision() -> None:
    assert desk.revision_of(desk.message_id(PERIOD_US, "district-03", 12)) == 12
    assert desk.revision_of("forecast-1") is None  # the stand-in's


def test_an_event_is_open_until_closed_or_an_hour_old() -> None:
    events = desk.Events()
    events.closed("a")
    events.opened("a", 0)
    assert not events.open_at(1)
    events.opened("b", 0)
    assert events.open_at(1)
    assert not events.open_at(desk.EVENT_OVER_US)


def test_scenario_time_follows_the_newest_anchor() -> None:
    first, fast = Anchor(1, 1_000_000, 0, 1000), Anchor(2, 3_000_000, 2_000_000, 10_000)
    assert first.at(3_000_000) == 2_000_000
    assert max(fast, first).at(3_000_100) == 2_001_000

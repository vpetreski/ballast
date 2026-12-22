"""Small fleets and a small model for the tests of the rules. The real model is tested in test_training.py."""

from pathlib import Path

from hypothesis import strategies as st

from forecast.fleet import KWH, Home
from forecast.model import Model

MODEL = Model.load(Path(__file__).parents[1] / "model/model.json")
EVENING = MODEL.periods[0]


def home(n: int, *, at_us: int = 0, above_floor_kwh: float = 6.0, healthy: bool = True, rated_w: int = 5000) -> Home:
    return Home(at_us, f"home-{n:05d}", f"district-{n % 20:02d}", rated_w, int(above_floor_kwh * KWH), healthy)


def reports(homes: int = 30) -> st.SearchStrategy[Home]:
    return st.builds(
        home,
        st.integers(1, homes),
        at_us=st.integers(0, 5),
        above_floor_kwh=st.floats(0, 8),
        healthy=st.booleans(),
        rated_w=st.sampled_from([3000, 5000]),
    )

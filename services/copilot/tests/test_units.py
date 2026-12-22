from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from copilot.units import spell, unsupported

UNITS = ("_uhz", "_us", "_permille", "_j", "_w", "_homes")
SIZE = {"Hz": 10**6, "s": 10**6, "%": 10, "G": 10**9, "M": 10**6, "k": 10**3}


@pytest.mark.parametrize(
    ("name", "value", "text"),
    [
        ("nadir_uhz", 49_195_499, "49.195 Hz"),
        ("nadir_uhz", 49_195_500, "49.196 Hz"),  # half up, not half to even: 49.1945 is 49.195 as well
        ("nadir_uhz", 49_194_500, "49.195 Hz"),
        ("lasted_us", 85_849_999, "85.8 s"),
        ("asked_permille", 381, "38.1 %"),
        ("owed_j", 999, "999 J"),
        ("owed_j", 114_739, "115 kJ"),
        ("owed_j", 999_499, "999 kJ"),
        ("owed_j", 999_500, "1.00 MJ"),  # rounded first, then given its prefix
        ("owed_j", 1_147_390_800, "1.15 GJ"),
        ("peak_w", 40_000_000, "40.0 MW"),
        ("metered_j", -12_345, "-12.3 kJ"),
        ("homes", 10_000, "10,000"),
    ],
)
def test_there_is_one_spelling(name: str, value: int, text: str) -> None:
    assert spell(name, value) == text


@given(st.sampled_from(UNITS), st.integers(0, 10**13))
def test_a_spelling_is_as_near_as_its_digits_allow(name: str, value: int) -> None:
    number, _, symbol = spell(name, value).replace(",", "").partition(" ")
    size = SIZE.get(symbol) or SIZE.get(symbol[:1], 1)
    step = Decimal(1).scaleb(Decimal(number).as_tuple().exponent)  # type: ignore[arg-type]
    if name in {"_j", "_w"} and "." not in number:
        step = max(Decimal(1), Decimal(10) ** (len(number) - 3))  # three digits count
    assert abs(Decimal(number) * size - value) <= step * size / 2


@given(st.sampled_from(UNITS), st.integers(0, 10**13), st.integers(0, 10**13))
def test_another_number_is_noticed(name: str, value: int, other: int) -> None:
    text = f"It was {spell(name, value)}, and that is all."
    assert unsupported(text, [(name, value)], []) == []
    assert bool(unsupported(text, [(name, other)], [])) == (spell(name, value) != spell(name, other))


def test_the_unit_counts() -> None:
    assert unsupported("40.0 MW", [("power_w", 40_000_000)], []) == []
    assert unsupported("40.0 MJ", [("power_w", 40_000_000)], []) == ["40.0 MJ"]
    assert unsupported("40 homes", [("power_w", 40), ("peak_us", 40_000_000)], []) == ["40"]


def test_a_name_must_be_known_and_is_not_a_number() -> None:
    known = ["disputed/home-00007/owed_j"]
    assert unsupported("home-00007 is known.", [], known) == []
    assert unsupported("home-0000 and home-00008 are not.", [], known) == ["home-0000", "home-00008"]

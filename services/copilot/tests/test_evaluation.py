"""The scorer of the evaluation has teeth, and the recordings are what they say."""

from dataclasses import replace

import pytest

from copilot.check import Change, Checked, Claim
from evaluation.__main__ import published
from evaluation.cases import CASES, Case
from evaluation.score import score


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.name)
def test_the_rules_pass(case: Case) -> None:
    checked, writer = published(case, None)
    assert writer == "rules"
    assert score(case, checked).passed


def test_the_recorded_answers_of_pulse_have_the_hashes_that_pulse_gave() -> None:
    for case in CASES:
        assert case.book().telemetry("grid", "homes_power_w") is not None  # None if the hash were wrong


def test_the_scorer_notices() -> None:
    case = next(c for c in CASES if c.name == "cloud_delay")
    good, _ = published(case, None)

    def with_first(**update: object) -> Checked:
        first: Claim = good.findings[0].model_copy(update=update)
        return replace(good, findings=[first, *good.findings[1:]])

    text = good.findings[0].text
    assert not score(case, with_first(text=text.replace("48.537", "49.537"))).numbers_supported
    assert not score(case, with_first(text=text.replace("fell", "rose"))).nothing_unsupported
    assert not score(case, with_first(citations=[])).citations_valid
    wrong = good.findings[0].citations[0].model_copy(update={"result_sha256": "0" * 64})
    assert not score(case, with_first(citations=[wrong])).citations_valid
    assert not score(case, replace(good, findings=good.findings[:1])).essentials_said
    assert not score(case, replace(good, change=Change(deadband_uhz=15_000, full_at_uhz=399_000))).change_within_limits
    assert not score(case, replace(good, change=Change(deadband_uhz=15_000, full_at_uhz=400_000))).change_sensible

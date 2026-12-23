"""The scorer of the evaluation has teeth, and the recordings are what they say."""

import json
from dataclasses import replace
from pathlib import Path

import pytest

from copilot.check import Change, Checked, Claim
from evaluation.__main__ import explained
from evaluation.cases import CASES, Case
from evaluation.score import score


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.name)
def test_the_rules_pass(case: Case) -> None:
    _, checked, writer = explained(case, None)
    assert writer == "rules"
    assert score(case, checked).passed


def test_the_recorded_answers_of_pulse_have_the_hashes_that_pulse_gave() -> None:
    for case in CASES:
        assert case.book().telemetry("grid", "homes_power_w") is not None  # None if the hash were wrong


def test_what_a_model_wrote_is_scored_before_the_checker_mends_it(tmp_path: Path) -> None:
    """One true sentence and one that is invented: the reader gets a good explanation, the model no credit for it."""
    case = next(c for c in CASES if c.name == "cloud_delay")
    true = explained(case, None)[1].findings[0].text
    answer = {"findings": [true, "The operator was asleep."], "change": None}
    (tmp_path / "cloud_delay.json").write_text(json.dumps(answer))
    draft, checked, writer = explained(case, tmp_path)
    assert (writer, len(checked.dropped), score(case, checked).passed) == ("claude", 1, True)
    written = score(case, draft)
    assert (written.findings, written.nothing_unsupported, written.essentials_said) == (2, False, False)


def test_the_scorer_notices() -> None:
    case = next(c for c in CASES if c.name == "cloud_delay")
    _, good, _ = explained(case, None)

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

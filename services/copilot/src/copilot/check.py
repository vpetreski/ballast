"""Decides what may be published. Nobody is trusted here: not a model, not the network, not our own rules."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

from pydantic import BaseModel, ConfigDict, Field

from copilot.evidence import Result, Telemetry, fingerprint
from copilot.scenario import Curve
from copilot.sentences import kind_of, sentences
from copilot.units import unsupported

# How far a proposal may move the curve [chosen]. README.md, "The limits of a change", says where these come from.
# Dispatch has wider bounds of its own (10 to 50 and 200 to 800 mHz) and refuses what is outside, whoever approved it.
DEADBAND_UHZ = range(10_000, 30_001, 1_000)
FULL_AT_UHZ = range(400_000, 600_001, 1_000)

MOST_FINDINGS = 12
Text = Field(max_length=400)
WholeNumber = Field(strict=True, ge=0, le=10**9)


class Untrusted(BaseModel):
    """A draft may come from a model through another process. Everything has a size."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class Citation(Untrusted):
    query_id: str = Text
    result_sha256: str = Text


class Claim(Untrusted):
    text: str = Text
    citations: list[Citation] = Field(max_length=4)


class Change(Untrusted):
    deadband_uhz: int = WholeNumber
    full_at_uhz: int = WholeNumber


class Draft(Untrusted):
    findings: list[Claim] = Field(max_length=MOST_FINDINGS)
    change: Change | None = None
    rationale: Claim | None = None


@dataclass(slots=True)
class Checked:
    findings: list[Claim] = field(default_factory=list)
    change: Change | None = None
    rationale: Claim | None = None
    dropped: list[str] = field(default_factory=list)  # one reason per claim or change


def check(draft: Draft, ask: Callable[[str], Result | None], standard: Curve) -> Checked:
    """Keeps what is true. `ask` puts a question to the source itself, so an answer is never taken from the draft."""
    checked = Checked()
    for claim in draft.findings:
        if claim in checked.findings:
            continue
        if (why := fault(claim, ask)) is None:
            checked.findings.append(claim)
        else:
            checked.dropped.append(why)
    if draft.change is not None:
        if (why := fault_of_change(draft.change, draft.rationale, ask, standard)) is None:
            checked.change, checked.rationale = draft.change, draft.rationale
        else:
            checked.dropped.append(f"change: {why}")
    return checked


def fault(claim: Claim, ask: Callable[[str], Result | None]) -> str | None:
    if not claim.citations:
        return "cites nothing"
    cited = []
    for citation in claim.citations:
        result = ask(citation.query_id)
        if result is None:
            return "cites a question without an answer"
        if not citation.result_sha256 == result.result_sha256 == fingerprint(result.query_id, result.rows):
            return "cites a hash that the answer does not have"
        cited.append(result)
    numbers = [pair for result in cited for pair in named_numbers(result)]
    names = [str(key) for result in cited for key, _ in result.rows] + [result.query_id for result in cited]
    if strangers := unsupported(claim.text, numbers, names):
        return f"says {', '.join(strangers[:3])}, which the evidence does not"
    if not any(s.text == claim.text and len(s.cites) == len(cited) for s in sentences(cited)):
        return "says something that does not follow from the evidence"
    return None


def fault_of_change(
    change: Change, rationale: Claim | None, ask: Callable[[str], Result | None], standard: Curve
) -> str | None:
    if change.deadband_uhz not in DEADBAND_UHZ or change.full_at_uhz not in FULL_AT_UHZ:
        return "outside the limits, or not in whole millihertz"
    if (change.deadband_uhz, change.full_at_uhz) == (standard.deadband_uhz, standard.full_at_uhz):
        return "this is the standard curve"
    if rationale is None:
        return "no rationale"
    if (why := fault(rationale, ask)) is not None:
        return f"rationale {why}"
    about = [r for c in rationale.citations if (r := ask(c.query_id)) is not None and kind_of(r) == "curve"]
    if [(r["deadband_uhz"], r["full_at_uhz"]) for r in about] != [(change.deadband_uhz, change.full_at_uhz)]:
        return "the rationale is about another curve"
    return None


def named_numbers(result: Result) -> Iterator[tuple[str, int]]:
    """Each number with a name whose ending tells its unit."""
    question = Telemetry.read(result.query_id)
    for key, value in result.rows:
        if question is None:
            yield str(key), value
        else:
            yield from (("at_us", int(key)), (question.metric, value))

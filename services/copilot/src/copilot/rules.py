"""The writer that needs no key: fixed questions, a fixed order, and one rule for when to propose a change."""

from copilot.check import DEADBAND_UHZ, FULL_AT_UHZ, MOST_FINDINGS, Change, Citation, Claim, Draft
from copilot.evidence import Notebook, Result
from copilot.scenario import Curve
from copilot.sentences import Sentence, sentences

ORDER = (
    "nadir", "cut", "no_cut", "late", "in_time", "nobody", "delivered", "disputed", "short", "absent", "accepted",
    "disputed_home",
)  # fmt: skip

NEVER_LEFT_OUT = {"nadir", "cut", "late", "nobody", "disputed", "short", "absent"}


def essentials(notebook: Notebook) -> list[Claim]:
    """How deep the fall was, and everything that went wrong. A true selection could still hide these."""
    true = known(notebook)
    return [cited(s) for kind in ORDER if kind in NEVER_LEFT_OUT for s in true if s.kind == kind]


def known(notebook: Notebook) -> list[Sentence]:
    live = [notebook.telemetry("grid", metric) for metric in ("homes_power_w", "reporting")]
    return sentences([*notebook.basics(), *(r for r in live if r is not None)])


def write(notebook: Notebook) -> Draft:
    basics, true = notebook.basics(), known(notebook)
    findings = [cited(s) for kind in ORDER for s in true if s.kind == kind][:MOST_FINDINGS]
    kinds = {s.kind for s in true}
    by_name = {r.query_id.rsplit("/", 1)[-1]: r for r in basics}
    if "in_time" in kinds and deep(by_name["event"], by_name["reference"]) and delivered(by_name["verdicts"]):
        steeper = Curve(notebook.scenario.curve.deadband_uhz, FULL_AT_UHZ.start)
        if (asked := notebook.curve(steeper)) is not None and steeper.deadband_uhz in DEADBAND_UHZ:
            return Draft(
                findings=findings,
                change=Change(deadband_uhz=steeper.deadband_uhz, full_at_uhz=steeper.full_at_uhz),
                rationale=cited(sentences([asked])[0]),
            )
    return Draft(findings=findings)


def deep(event: Result, reference: Result) -> bool:
    """The fall used up more than half of the way from nominal to the first customers cut off."""
    nominal = reference["nominal_uhz"]
    return 2 * (nominal - event["nadir_uhz"]) > nominal - reference["customers_cut_from_uhz"]


def delivered(verdicts: Result) -> bool:
    """Nine homes in ten did their part. If not, the homes are the trouble and not the curve."""
    return 10 * verdicts["delivered_homes"] >= 9 * verdicts["homes"] > 0


def cited(sentence: Sentence) -> Claim:
    return Claim(
        text=sentence.text,
        citations=[Citation(query_id=r.query_id, result_sha256=r.result_sha256) for r in sentence.cites],
    )

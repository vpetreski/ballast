"""`python -m evaluation` scores the rules; `python -m evaluation ANSWERS_DIR` scores a model's answers to the events.

An answer is `<case>.json` in the form that the Claude writer asks for. It goes the same way as in the service: through
the checker, and to the rules if nothing is left. Both are scored: "written" is the draft before the checker dropped
what is false and added what was left out, "published" is what a reader gets. Exits with 1 if that fails a check.
"""

import sys
from pathlib import Path

from copilot import rules
from copilot.check import Checked, Draft
from copilot.claude import Answer, draft_of
from copilot.evidence import METRICS, Notebook
from copilot.rules import cited
from copilot.scenario import Curve
from copilot.sentences import sentences
from copilot.service import Service
from evaluation.cases import CASES, SCENARIO, Case
from evaluation.score import Score, score

DISTRICTS = [f"district-{n:02d}" for n in range(20)]


def explained(case: Case, answers: Path | None) -> tuple[Draft, Checked, str]:
    """What was written, what is published of it, and who wrote that."""
    service = Service("", "", SCENARIO, lambda _: None, "")
    if answers is None:
        checked, writer, _ = service.write(case.book())
        return rules.write(case.book()), checked, writer
    answer = Answer.model_validate_json((answers / f"{case.name}.json").read_text())
    draft = Draft.model_validate(draft_of(answer, known(case.book(), answer)))
    checked, writer, _ = service.publishable(case.book(), draft)
    return draft, checked, writer


def known(book: Notebook, answer: Answer) -> dict[str, list[dict[str, str]]]:
    """The citations of everything that can truly be said about the event."""
    results = [*book.basics(), *(book.telemetry(scope, metric) for scope in ["grid", *DISTRICTS] for metric in METRICS)]
    if answer.change is not None:
        results.append(book.curve(Curve(answer.change.deadband_uhz, answer.change.full_at_uhz)))
    found = sentences([r for r in results if r is not None])
    return {s.text: [c.model_dump() for c in cited(s).citations] for s in found}


def row(case: Case, what: str, said: Draft | Checked, s: Score) -> str:
    change = "none" if said.change is None else f"{said.change.full_at_uhz // 1000} mHz"
    marks = [
        "yes" if mark else "NO"
        for mark in (
            s.citations_valid,
            s.numbers_supported,
            s.nothing_unsupported,
            s.essentials_said,
            s.change_within_limits and s.change_sensible,
        )
    ]
    return f"| {case.name} | {what} | {s.findings} | {' | '.join(marks)} | {change} |"


def main() -> int:
    answers = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    print("| event | text | findings | citations | numbers | no invention | essentials | change ok | change |")
    print("|---|---|---:|---|---|---|---|---|---|")
    passed = True
    for case in CASES:
        draft, checked, writer = explained(case, answers)
        result = score(case, checked)
        passed &= result.passed
        print(row(case, "written", draft, score(case, draft)))
        print(row(case, f"published, {writer}, {len(checked.dropped)} dropped", checked, result))
    print(f"\n{len(CASES)} events published, {'all checks passed' if passed else 'A CHECK FAILED'}")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())

"""Invented events for the tests. The recorded ones are in evaluation/."""

import hashlib
from collections.abc import Callable
from typing import Any

from hypothesis import strategies as st

from copilot.check import Citation
from copilot.evidence import METRICS, US, VERDICTS, Event, Manifest, Notebook, Result, Telemetry, Verdict
from copilot.rules import cited
from copilot.sentences import sentences
from evaluation.cases import SCENARIO

EVENT_ID = "d2047b8d40e36d40"


def manifest(verdicts: list[Verdict]) -> Manifest:
    lines = "".join(sorted(f"{v.device_id}:{v.accepted_j}\n" for v in verdicts))
    return Manifest(len(verdicts), sum(v.accepted_j for v in verdicts), hashlib.sha256(lines.encode()).hexdigest())


def silent(_: Telemetry) -> Result | None:
    """A pulse that cannot be asked."""
    return None


def pulse(value: Callable[[int], int], heard: int = 40) -> Callable[[Telemetry], Result]:
    """A pulse that heard so many homes in every second, and in which all else has this value."""

    def ask(q: Telemetry) -> Result:
        moments = range(q.from_us, q.to_us, q.step * US)
        return Result.of(q.query_id, tuple((at, heard if q.metric == "reporting" else value(at)) for at in moments))

    return ask


def notebook(verdicts: list[Verdict] | None = None, ask: Any = silent, **event: int) -> Notebook:
    times = {"opened_at_us": 5_400_000, "nadir_at_us": 7_300_000, "closed_at_us": 91_200_000}
    e = Event(EVENT_ID, **times | {"nadir_uhz": 49_195_178, "rocof_uhz_per_s": -812_345} | event)
    verdicts = [good(n) for n in range(1, 4)] if verdicts is None else verdicts
    return Notebook(e, manifest(verdicts), verdicts, SCENARIO, ask)


def good(n: int) -> Verdict:
    return Verdict(f"home-{n:05d}", "DELIVERED", 100_000, 99_950, 100_010, 99_950)


ids = st.one_of(
    st.integers(1, 99_999).map("home-{:05d}".format), st.text(st.characters(exclude_categories=["C"]), min_size=1)
)
joules = st.integers(0, 10**9)
verdicts = st.lists(
    st.builds(Verdict, ids, st.sampled_from(VERDICTS), joules, joules, joules, joules),
    max_size=12,
    unique_by=lambda v: v.device_id,
)


@st.composite
def notebooks(draw: st.DrawFn) -> Notebook:
    opened = draw(st.integers(0, 10**12))
    nadir_at = opened + draw(st.integers(0, 60 * US))
    values = draw(st.lists(st.integers(0, 10**8), min_size=1, max_size=7))
    return notebook(
        draw(verdicts),
        pulse(lambda at: values[at // US % len(values)]),
        opened_at_us=opened,
        nadir_at_us=nadir_at,
        closed_at_us=nadir_at + draw(st.integers(0, 120 * US)),
        nadir_uhz=draw(st.integers(47_000_000, 49_800_000)),
        rocof_uhz_per_s=draw(st.integers(-3_000_000, 0)),
    )


def forged_citation(book: Notebook, query_id: str, name: str) -> Citation:
    """What a writer cites that knows how the hashes are made: the true rows of `name`, under any question it likes."""
    answer = book.ask(book.path(name))
    assert answer is not None
    return Citation(query_id=query_id, result_sha256=Result.of(query_id, answer.rows).result_sha256)


def drafts(book: Notebook) -> st.SearchStrategy[Any]:
    """What a taken-over writer may send: anything, and better, almost the right thing."""
    results = everything(book)
    true = sentences(results)
    names = st.sampled_from(["event", "reference", "verdicts", "manifest", "curve/15000/400000"])
    before = st.sampled_from(
        ["", "/", "/v1/evidence/", "/v1/evidence/another-event/", book.path(""), book.path("") * 2]
    )
    questions = st.one_of(st.text(max_size=30), st.sampled_from([r.query_id for r in results]))
    citations = st.one_of(
        st.builds(lambda start, name: forged_citation(book, start + name, name), before, names),
        st.builds(lambda question, name: forged_citation(book, question, name), questions, names),
        st.sampled_from([c for s in true for c in cited(s).citations]),
    ).map(Citation.model_dump)
    texts = st.one_of(st.text(max_size=50), st.sampled_from([s.text for s in true]))
    claims = st.fixed_dictionaries({"text": texts, "citations": st.lists(citations, max_size=4)})
    changes = st.fixed_dictionaries(
        {"deadband_uhz": st.just(15_000), "full_at_uhz": st.sampled_from([200_000, 400_000])}
    )
    almost = st.fixed_dictionaries(
        {"findings": st.lists(claims, max_size=12)}, optional={"change": changes, "rationale": claims}
    )
    leaves = st.one_of(st.none(), st.booleans(), st.integers(), st.floats(), st.text())
    return st.one_of(almost, st.recursive(leaves, lambda x: st.lists(x) | st.dictionaries(st.text(), x), max_leaves=10))


def everything(book: Notebook) -> list[Result]:
    """Every kind of answer about an event."""
    asked = [book.telemetry(scope, metric) for scope in ("grid", "district-07") for metric in METRICS]
    asked += [
        book.ask(book.path(f"curve/{deadband}/{full}")) for deadband, full in ((15_000, 400_000), (30_000, 600_000))
    ]
    return book.basics() + [r for r in asked if r is not None]

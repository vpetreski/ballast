"""Everything that can be said, and when it is true.

Each function here gets cited answers and yields the sentences that follow from them. No other sentence is ever
published: a model may choose among them, but one that this module would not write from the same evidence is dropped.
"""

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from itertools import product

from copilot.evidence import US, Result, Telemetry
from copilot.units import spell

PEAK_IS_LATE_US = 2 * US  # homes report once a second, so the picture may be a second or so behind the homes

type Said = Iterator[tuple[str, str]]  # what kind of sentence, and the sentence


@dataclass(frozen=True, slots=True)
class Sentence:
    kind: str
    text: str
    cites: tuple[Result, ...]


def kind_of(result: Result) -> str:
    """`event`, `curve`, ... or `telemetry`."""
    return "telemetry" if Telemetry.read(result.query_id) else result.query_id.split("/")[4]


def sentences(results: Iterable[Result]) -> list[Sentence]:
    """All sentences that follow from these answers."""
    by_kind: dict[str, list[Result]] = {}
    for result in results:
        by_kind.setdefault(kind_of(result), []).append(result)
    return [
        Sentence(kind, text, cites)
        for needs, say in FORMS
        for cites in product(*(by_kind.get(need, []) for need in needs))
        for kind, text in say(*cites)
    ]


def of_event(e: Result) -> Said:
    fall, after = spell("_uhz", e["nadir_uhz"]), spell("_us", e["opened_to_nadir_us"])
    yield "nadir", f"The frequency fell to {fall}, {after} after the event began."
    if e["steepest_per_s_uhz"] < 0:
        yield "steepest", f"At its steepest the frequency fell by {spell('_uhz', -e['steepest_per_s_uhz'])} per second."


def of_event_and_reference(e: Result, r: Result) -> Said:
    nadir, cut = spell("_uhz", e["nadir_uhz"]), spell("_uhz", r["customers_cut_from_uhz"])
    if e["nadir_uhz"] > r["customers_cut_from_uhz"]:
        yield "no_cut", f"At {nadir} the frequency stayed above {cut}, where the grid starts to cut customers off."
    else:
        yield "cut", f"At {nadir} the frequency was not above {cut}, where the grid starts to cut customers off."
    yield (
        "lasted",
        f"The event lasted {spell('_us', e['lasted_us'])}, from the fall below"
        f" {spell('_uhz', r['event_opens_below_uhz'])} to a steady return above"
        f" {spell('_uhz', r['event_closes_above_uhz'])}.",
    )


def of_verdicts(v: Result) -> Said:
    homes = v["homes"]
    total = f"{homes:,}"
    if homes == 0:
        yield "nobody", "No home is in the settlement of this event."
        return
    if v["delivered_homes"] == homes:
        yield "delivered", f"All {total} homes in the settlement delivered what they owed."
    else:
        yield "delivered", f"Of {total} homes in the settlement, {v['delivered_homes']:,} delivered what they owed."
    for kind, what in (
        ("short", "delivered less than they owed"),
        ("absent", "did not prove what they did, so nothing was accepted from them"),
        ("disputed", "reported energy that their meters contradict, so nothing was accepted from them"),
    ):
        if v[f"{kind}_homes"] > 0:
            yield kind, f"Of {total} homes in the settlement, {v[f'{kind}_homes']:,} {what}."
    for key, reported in v.rows:
        match str(key).split("/"):
            case ["disputed", home, "evidence_j"]:
                metered = spell("_j", v[f"disputed/{home}/metered_j"])
                yield (
                    "disputed_home",
                    f"{home} reported {spell('_j', reported)} and its meter counted {metered}; nothing was accepted.",
                )
            case ["short", home, "accepted_j"]:
                owed = spell("_j", v[f"short/{home}/owed_j"])
                yield "short_home", f"{home} owed {owed} and proved {spell('_j', reported)}."


def of_manifest(m: Result) -> Said:
    yield "accepted", f"{spell('_j', m['accepted_j'])} were accepted from {m['homes']:,} homes."


def of_event_and_telemetry(e: Result, t: Result) -> Said:
    """Only from an answer without gaps: the highest value of half an answer is not the highest."""
    question = Telemetry.read(t.query_id)
    if question is None or question.step != 1 or len(t.rows) != (question.to_us - question.from_us) // US:
        return
    if question.metric == "homes_power_w":
        peak = max(value for _, value in t.rows)
        if peak <= 0:
            return
        who = "The homes" if question.scope == "grid" else f"The homes of {question.scope}"
        most = f"{who} gave most power, {spell('_w', peak)}, in the second from"
        at = next(int(moment) for moment, value in t.rows if value == peak)
        when, lowest = spell("_us", at), f"the frequency was lowest at {spell('_us', e['nadir_at_us'])}"
        if at - e["nadir_at_us"] > PEAK_IS_LATE_US:
            yield "late", f"{most} {when} of scenario time, late: {lowest}."
        else:
            yield "in_time", f"{most} {when} of scenario time; {lowest}."
    elif question.metric == "reporting":
        during = [value for moment, value in t.rows if e["opened_at_us"] - US < int(moment) <= e["closed_at_us"]]
        where = "" if question.scope == "grid" else f" of {question.scope}"
        yield "reporting", f"During the event at least {min(during):,} homes{where} were reporting live."


def of_curve(c: Result) -> Said:
    yield (
        "curve",
        f"At {spell('_uhz', c['event_opens_below_uhz'])}, where an event begins, the proposed curve asks a home for"
        f" {spell('_permille', c['asked_then_permille'])} of its power;"
        f" the standard curve asks for {spell('_permille', c['standard_asks_then_permille'])}.",
    )


FORMS: tuple[tuple[tuple[str, ...], Callable[..., Said]], ...] = (
    (("event",), of_event),
    (("event", "reference"), of_event_and_reference),
    (("verdicts",), of_verdicts),
    (("manifest",), of_manifest),
    (("event", "telemetry"), of_event_and_telemetry),
    (("curve",), of_curve),
)

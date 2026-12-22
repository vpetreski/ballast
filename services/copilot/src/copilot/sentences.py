"""Everything that can be said, and when it is true.

Each function here gets cited answers and yields the sentences that follow from them. No other sentence is ever
published: a model may choose among them, but one that this module would not write from the same evidence is dropped.
"""

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from fractions import Fraction
from itertools import product

from copilot.evidence import US, Result, Telemetry
from copilot.units import spell

type Said = Iterator[tuple[str, str]]  # what kind of sentence, and the sentence


@dataclass(frozen=True, slots=True)
class Sentence:
    kind: str
    text: str
    cites: tuple[Result, ...]


def kind_of(result: Result) -> str:
    """`event`, `curve`, ... or what was asked of pulse: `reporting`, ..."""
    question = Telemetry.read(result.query_id)
    return question.metric if question else result.query_id.split("/")[4]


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
    yield "accepted", f"{spell('_j', m['accepted_j'])} were accepted in the settlement of {m['homes']:,} homes."


def of_live_homes(e: Result, power: Result, heard: Result) -> Said:
    """Whether the homes were quick enough: were they at work by the last full second before the lowest frequency?

    Not every home is heard in every second, so a total alone says little. Compared is the average of the homes heard.
    """
    about, also = Telemetry.read(power.query_id), Telemetry.read(heard.query_id)
    if about is None or also is None or about.scope != also.scope or not (complete(power) and complete(heard)):
        return
    watts, homes = dict(power.rows), dict(heard.rows)
    seconds = [at for at in homes if homes[at] > 0]
    before = max((int(at) for at in seconds if int(at) + US <= e["nadir_at_us"]), default=None)
    best = max(seconds, key=lambda at: Fraction(watts[at], homes[at]), default=None)
    if before is None or best is None or watts[best] <= 0:
        return
    who = "homes" if about.scope == "grid" else f"homes of {about.scope}"
    then, most = spell("_w", watts[before]), spell("_w", watts[best])
    start = f"In the last full second before the lowest frequency the {homes[before]:,} {who} heard gave {then}"
    if 2 * Fraction(watts[before], homes[before]) >= Fraction(watts[best], homes[best]):
        yield "in_time", f"{start}: they answered in time."
    else:
        yield "late", f"{start}; at their strongest, {homes[best]:,} gave {most}: they answered late."


def of_event_and_heard(e: Result, heard: Result) -> Said:
    about = Telemetry.read(heard.query_id)
    if about is not None and complete(heard):
        during = [homes for at, homes in heard.rows if e["opened_at_us"] - US < int(at) <= e["closed_at_us"]]
        who = "homes were" if about.scope == "grid" else f"homes of {about.scope} were"
        yield "heard", f"In every second of the event at least {min(during):,} {who} heard."


def complete(t: Result) -> bool:
    """Without gaps, second by second: the highest value of half an answer is not the highest."""
    question = Telemetry.read(t.query_id)
    return question is not None and question.step == 1 and len(t.rows) == (question.to_us - question.from_us) // US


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
    (("event", "homes_power_w", "reporting"), of_live_homes),
    (("event", "reporting"), of_event_and_heard),
    (("curve",), of_curve),
)

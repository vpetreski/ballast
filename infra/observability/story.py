"""Tells the story of one award or one grid event from what the services recorded. Usage: story.py [AWARD OR EVENT ID]

Arming, event and settlement are separate traces. Where a message carried one step on to the next, the later step has a span
link to the earlier one. So this starts at the steps that name the id and follows the links, back to the causes and on to
the effects.
"""

import json
import os
import re
import sys
import time
from base64 import b64decode
from collections import defaultdict
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen

PORT = os.environ.get("BALLAST_PORTS", "74") + "01"
STORES = f"http://127.0.0.1:{PORT}/api/datasources/proxy/uid"  # Grafana is the only door, and it only reads
ID = re.compile(r"[\w.:-]{1,100}")
EVENT, AWARD = "ballast.event_id", "ballast.award_id"
DAY_S = 86_400
MOST = 20_000  # answers to one question; ten thousand homes make as many steps of one kind
AT_ONCE = 40  # traces named in one question
CROWD = 100  # a step repeated more often than this is one step per home, and one of them speaks for all


@dataclass(frozen=True)
class Step:
    """One span, or one log line that names the id."""

    service: str
    name: str
    start_ns: int
    end_ns: int
    trace: str = ""
    span: str = ""
    about: dict[str, str] = field(default_factory=dict, compare=False)
    links: frozenset[str] = field(default=frozenset(), compare=False)  # traces of the steps that led to this one


def ask(path: str, **query: str | int) -> dict:
    try:
        with urlopen(f"{STORES}{path}?{urlencode(query)}", timeout=30) as answer:
            return json.load(answer)
    except HTTPError as e:
        sys.exit(f"{path} refused the question: {e.code} {e.read().decode(errors='replace')[:300]}")
    except (URLError, ConnectionError, TimeoutError):
        sys.exit(f"nobody answers on port {PORT}: start the stack with ./ballast up --observe")


def attributes(pairs: Iterable[dict]) -> dict[str, str]:
    return {p["key"]: str(next(iter(p["value"].values()), "")) for p in pairs}


def search(condition: str) -> set[Step]:
    """All spans that fit, without their links: the search shows only one of them."""
    now = int(time.time())
    found = ask("/tempo/api/search", q=f"{{ {condition} }} | select(resource.service.name, name, span.{EVENT}, span.{AWARD})",
                limit=MOST, spss=CROWD, start=now - DAY_S, end=now + 60)
    steps = set()
    for trace in found["traces"]:
        for s in (s for spans in trace.get("spanSets", []) for s in spans["spans"]):
            about, start = attributes(s.get("attributes", [])), int(s["startTimeUnixNano"])
            service = about.pop("service.name", trace.get("rootServiceName", "?"))
            steps.add(Step(service, s["name"], start, start + int(s.get("durationNanos", 0)), trace["traceID"].zfill(32), s["spanID"].zfill(16), about))
    return steps


def load(trace: str) -> set[Step]:
    """One trace with everything in it."""
    steps = set()
    for part in ask(f"/tempo/api/v2/traces/{trace}")["trace"].get("resourceSpans", []):
        service = attributes(part["resource"]["attributes"]).get("service.name", "?")
        for s in (s for scope in part["scopeSpans"] for s in scope["spans"]):
            about = {k: v for k, v in attributes(s.get("attributes", [])).items() if k in (EVENT, AWARD)}
            links = frozenset(b64decode(link["traceId"]).hex() for link in s.get("links", []))
            steps.add(Step(service, s["name"], int(s["startTimeUnixNano"]), int(s["endTimeUnixNano"]), trace, b64decode(s["spanId"]).hex(), about, links))
    return steps


def named(key: str, value: str) -> set[Step]:
    return search(f'span.{key} = "{value}"')


def with_links(steps: set[Step]) -> set[Step]:
    """The same steps, read whole. Of a crowd only the first is read."""
    kinds = defaultdict(list)
    for step in steps:
        kinds[step.service, step.name].append(step)
    read = {s.trace for kind in kinds.values() for s in (kind if len(kind) <= CROWD else [min(kind, key=lambda s: s.start_ns)])}
    with ThreadPoolExecutor(8) as pool:
        whole = set().union(*pool.map(load, sorted(read)))
    return whole | {s for s in steps if s.trace not in read}


def causes(steps: set[Step]) -> set[Step]:
    """Whatever led to these steps, back to where nothing is known any more."""
    found, wanted = set(), {link for s in steps for link in s.links} - {s.trace for s in steps}
    while wanted:
        new = set().union(*map(load, sorted(wanted)))
        found |= new
        wanted = {link for s in new for link in s.links} - {s.trace for s in found | steps}
    return found


def effects(steps: set[Step], event: str = "") -> set[Step]:
    """Whatever these steps led to. If an event is given, not what belongs to another one."""
    found, ends = set(), {s.trace for s in steps}
    while ends:
        some = sorted(ends)
        new = set()
        for i in range(0, len(some), AT_ONCE):
            # Tempo writes the id of a link without its leading zeros.
            new |= search(" || ".join(f'link:traceID = "{t.lstrip("0")}"' for t in some[i : i + AT_ONCE]))
        new = {s for s in new - found - steps if not event or s.about.get(EVENT, event) == event}
        found |= new
        crowds = defaultdict(set)
        for s in new:
            crowds[s.service, s.name].add(s.trace)
        ends = set().union(*(traces for traces in crowds.values() if len(traces) <= CROWD))
    return found


def award_story(award: str) -> set[Step]:
    """How the promise was made: forecast, auction, orders. Not what happened under it later."""
    own = {s for s in named(AWARD, award) if EVENT not in s.about}
    own = with_links(own)
    before = causes(own)
    auctions = {s for s in before if s.service == "market"}
    after = {s for s in effects(own | auctions) - own if EVENT not in s.about}
    return own | before | with_links(after)


def event_story(event: str) -> set[Step]:
    """What happened in one event, from the fall of the frequency to the money."""
    own = with_links(named(EVENT, event))
    return own | with_links(effects(own, event))


def lines(value: str) -> list[Step]:
    """Log lines that name the id. They know things a span does not, such as how much was confirmed."""
    fields = " or ".join(f'{name}="{value}"' for name in ("event", "event_id", "award", "award_id"))
    now = time.time_ns()
    found = ask("/loki/loki/api/v1/query_range", query=f'{{service_name=~".+"}} | {fields}', start=now - DAY_S * 10**9, end=now, limit=1000)
    noise = re.compile(r"^(service_|telemetry_|process_|otel_|severity_|scope_|detected_|observed_|trace_id|span_id|flags|event|award|level)")
    return [Step(stream["stream"]["service_name"], f'"{message}"', int(at), int(at),
                 about={k: v for k, v in stream["stream"].items() if not noise.match(k) and re.fullmatch(r"-?[\w.]+", v)})
            for stream in found["data"]["result"] for at, message, *_ in stream["values"]]


def newest(key: str) -> str | None:
    steps = search(f"span.{key} != nil")
    return max(steps, key=lambda s: s.start_ns).about[key] if steps else None


def tell(value: str | None) -> str:
    value = value or newest(EVENT) or newest(AWARD)
    if value is None:
        return "no award and no event has been recorded yet: ./ballast test makes one"
    if not ID.fullmatch(value):
        sys.exit("an id has letters, digits and . : _ - only")
    event = event_story(value)
    awards = {s.about[AWARD] for s in event if AWARD in s.about} or ({value} if not event else set())
    steps = event.union(*map(award_story, awards))
    if not steps:
        sys.exit(f"no step names {value}. Spans are kept for this run of the stack only, and arrive a few seconds after the step")
    said = [line for name in {value, *awards} for line in lines(name) if event or line.about]
    if event:  # an award lives for hours: what it says about other events is not this story
        first, last = min(s.start_ns for s in steps), max(s.end_ns for s in steps)
        said = [line for line in said if first <= line.start_ns <= last + 5 * 10**9]
    return page(value, awards, steps, said, bool(event))


def page(value: str, awards: set[str], steps: set[Step], said: list[Step], is_event: bool) -> str:
    kinds = defaultdict(list)
    for step in [*steps, *said]:
        kinds[step.service, step.name].append(step)
    rows = []
    for (service, name), kind in kinds.items():
        if len(kind) > 5:  # one per home: tell them as one step
            rows.append((min(s.start_ns for s in kind), max(s.end_ns for s in kind), service, f"{name} x {len(kind)}", {}, ""))
        else:
            rows += [(s.start_ns, s.end_ns, service, name, {k: v for k, v in s.about.items() if k not in (EVENT, AWARD)}, s.trace[:8]) for s in kind]
    rows.sort(key=lambda r: r[:2])
    zero = rows[0][0]
    what = f"event {value}, under {', '.join(sorted(awards)) or 'no award'}" if is_event else f"award {value}"
    out = [f"{what}   {datetime.fromtimestamp(zero / 1e9, UTC):%Y-%m-%d %H:%M:%S} UTC", "",
           f"{'after':>10}  {'took':>9}  {'service':<9}  {'trace':<8}  step"]
    for start, end, service, name, about, trace in rows:
        took = f"{(end - start) / 1e6:.1f} ms" if not name.startswith('"') else ""
        out.append(f"{(start - zero) / 1e9:>8.3f} s  {took:>9}  {service:<9}  {trace:<8}  {name}{''.join(f'  {k}={v}' for k, v in sorted(about.items()))}")
    traces = len({s.trace for s in steps})
    out += ["", f"{len(steps)} steps in {traces} traces of {len({s.service for s in steps})} services, joined by span links; quoted lines are from the logs.",
            f"The same with charts: http://127.0.0.1:{PORT}/d/one-event"]
    return "\n".join(out)


if __name__ == "__main__":
    print(tell(sys.argv[1] if len(sys.argv) > 1 else None))

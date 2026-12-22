"""Tells the story of one award or one grid event from what the services recorded about it. Usage: story.py [ID]

The steps are separate traces. Where one step caused another across Kafka, the later one carries a span link to the earlier
one. So this starts at the steps that name the id and follows the links both ways.
"""

import json
import os
import re
import sys
import time
from base64 import b64decode
from collections.abc import Iterable
from dataclasses import dataclass, field
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen

PORTS = os.environ.get("BALLAST_PORTS", "74")
STORES = f"http://127.0.0.1:{PORTS}01/api/datasources/proxy/uid"  # Grafana is the only door, and it is read-only
DAY_S = 86_400
MOST = 20_000  # traces per question; ten thousand homes make as many
AT_ONCE = 50  # trace ids in one question
ID = re.compile(r"[\w.:-]{1,100}")


@dataclass(frozen=True)
class Step:
    """One span, or one log line that names the id."""

    service: str
    name: str
    start_ns: int
    end_ns: int
    trace: str = ""
    span: str = ""
    links: tuple[str, ...] = ()  # the traces of the steps that caused this one
    about: dict[str, str] = field(default_factory=dict, compare=False)


def ask(path: str, **query: str | int) -> dict:
    try:
        with urlopen(f"{STORES}{path}?{urlencode(query)}", timeout=30) as answer:
            return json.load(answer)
    except HTTPError as e:
        sys.exit(f"{path} refused the question: {e.code} {e.read().decode(errors='replace')[:300]}")
    except (URLError, ConnectionError, TimeoutError):
        sys.exit(f"nobody answers on port {PORTS}01: start the stack with ./ballast up --observe")


def text(value: dict) -> str:
    return str(next(iter(value.values()), ""))


def search(traceql: str) -> list[Step]:
    """The matching spans. Links are not part of the answer; whoever asked by link knows them."""
    now = int(time.time())
    found = ask("/tempo/api/search", q=f"{traceql} | select(resource.service.name, name, span.ballast.event_id, span.ballast.award_id)",
                limit=MOST, spss=100, start=now - DAY_S, end=now + 60)
    steps = []
    for trace in found["traces"]:
        for spans in trace.get("spanSets", []):
            for s in spans["spans"]:
                about = {a["key"]: text(a["value"]) for a in s.get("attributes", [])}
                start = int(s["startTimeUnixNano"])
                steps.append(Step(about.pop("service.name", trace.get("rootServiceName", "?")), s.get("name", "?"), start,
                                  start + int(s.get("durationNanos", 0)), trace["traceID"].rjust(32, "0"), s["spanID"].rjust(16, "0"), about=about))
    return steps

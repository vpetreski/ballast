"""The real process against real Kafka and PostgreSQL: ./check integration."""

import contextlib
import json
import os
import random
import socket
import subprocess
import sys
import time
import tomllib
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import psycopg
import pytest
from ballast.copilot.v1.copilot_pb2 import DECISION_OUTCOME_APPROVED, OperatorDecision, Proposal
from ballast.dispatch.v1.dispatch_pb2 import DeliveryManifest, DeliveryVerified
from ballast.grid.v1.grid_pb2 import GRID_EVENT_KIND_UNDERFREQUENCY, GRID_EVENT_PHASE_CLOSED, GridEvent
from ballast.sim.v1.clock_pb2 import ClockAnchor
from confluent_kafka import Consumer, KafkaException, Producer, TopicPartition
from confluent_kafka.admin import AdminClient
from confluent_kafka.cimpl import NewTopic
from fastapi import FastAPI
from fastapi import Request as Received
from opentelemetry.proto.collector.metrics.v1.metrics_service_pb2 import ExportMetricsServiceRequest

from copilot.clock import stopwatch_s, wall_us
from copilot.decisions import DECISIONS
from copilot.evidence import METRICS, US, Result, Telemetry, Verdict
from copilot.inbox import CLOCK, EVENTS, MANIFESTS, VERIFIED
from copilot.store import PROPOSALS
from tests.servers import FakeApi, fake_api, served
from tests.worlds import forged_citation, good, manifest, notebook

pytestmark = pytest.mark.stack

BROKERS = os.environ.get("KAFKA_BROKERS", "")
DSN = (
    f"host=127.0.0.1 port={os.environ.get('POSTGRES_PORT')} dbname=copilot user=copilot"
    f" password={os.environ.get('COPILOT_DB_PASSWORD')}"
)
ROOT = Path(__file__).parents[3]
PASSWORD = "of the operator"  # noqa: S105
PATIENCE_S = 90.0

type Sent = tuple[str, str, bytes]


def eventually[T](what: str, ask: Callable[[], T | None]) -> T:
    deadline = stopwatch_s() + PATIENCE_S
    while stopwatch_s() < deadline:
        if (found := ask()) is not None:
            return found
        time.sleep(0.1)
    pytest.fail(f"waited {PATIENCE_S:.0f} s for {what}")


def delete(topics: list[str]) -> None:
    admin = AdminClient({"bootstrap.servers": BROKERS})
    for f in admin.delete_topics(topics).values():
        with contextlib.suppress(KafkaException):
            f.result(30)


def create(topic: str) -> None:
    admin = AdminClient({"bootstrap.servers": BROKERS})
    contract = tomllib.loads((ROOT / "contracts/topics.toml").read_text())
    config = {"compression.type": contract["defaults"]["compression"]}
    wanted = NewTopic(topic, contract["topics"][topic].get("partitions", 6), 1, config=config)

    def created() -> bool | None:
        with contextlib.suppress(KafkaException):  # the old one is still being deleted
            admin.create_topics([wanted])[topic].result(30)
            return True
        return None

    eventually(f"topic {topic}", created)


def empty_the_database() -> None:
    with psycopg.connect(DSN, autocommit=True) as db:
        db.execute("drop schema public cascade")
        db.execute("create schema public")


@pytest.fixture(autouse=True)
def _new_world() -> None:
    """Every test starts with empty topics and an empty database."""
    empty_the_database()
    names = [CLOCK, EVENTS, VERIFIED, MANIFESTS, PROPOSALS, DECISIONS]
    delete(names)
    for name in names:
        create(name)


def send(messages: list[Sent]) -> None:
    producer = Producer({"bootstrap.servers": BROKERS, "acks": "all"})
    for topic, key, value in messages:
        producer.produce(topic, value, key.encode())
    assert producer.flush(30) == 0


def clock() -> Sent:
    anchor = ClockAnchor(anchor_scenario_us=0, speed_milli=1000, revision=1)
    anchor.anchor_wall.FromMicroseconds(wall_us())
    return CLOCK, "clock", anchor.SerializeToString()


@dataclass
class Story:
    """One event as pulse and dispatch would tell it."""

    event_id: str
    verdicts: list[Verdict]
    opened_at_us: int = 5_400_000

    def event(self) -> Sent:
        at = self.opened_at_us
        e = GridEvent(
            event_id=self.event_id, kind=GRID_EVENT_KIND_UNDERFREQUENCY, phase=GRID_EVENT_PHASE_CLOSED, opened_at_us=at,
            nadir_at_us=at + 2 * US, closed_at_us=at + 80 * US, nadir_uhz=49_195_178, rocof_uhz_per_s=-800_000,
        )  # fmt: skip
        return EVENTS, "grid", e.SerializeToString()

    def deliveries(self) -> list[Sent]:
        return [
            (
                VERIFIED,
                v.device_id,
                DeliveryVerified(
                    event_id=self.event_id, device_id=v.device_id, owed_j=v.owed_j, evidence_j=v.evidence_j,
                    metered_j=v.metered_j, accepted_j=v.accepted_j,
                    verdict=f"DELIVERY_VERDICT_{v.verdict}",
                ).SerializeToString(),
            )
            for v in self.verdicts
        ]  # fmt: skip

    def manifest(self) -> Sent:
        m = manifest(self.verdicts)
        message = DeliveryManifest(
            event_id=self.event_id,
            deliveries=m.deliveries,
            accepted_j=m.accepted_j,
            deliveries_sha256=m.deliveries_sha256,
        )
        return MANIFESTS, self.event_id, message.SerializeToString()

    def told(self) -> list[Sent]:
        return [self.event(), *self.deliveries(), self.manifest()]


@pytest.fixture(scope="module")
def pulse() -> Iterator[str]:
    app = FastAPI()

    @app.get("/v1/telemetry/query")
    def query(scope: str, metric: str, from_us: int, to_us: int, step: int) -> dict[str, Any]:
        assert metric in METRICS
        question = Telemetry(scope, metric, from_us, to_us, step).query_id
        rows = tuple((at, 40_000_000 if at == from_us + 6 * US else 1) for at in range(from_us, to_us, step * US))
        return {"query_id": question, "rows": rows, "result_sha256": Result.of(question, rows).result_sha256}

    with served(app) as url:
        yield url


class Process:
    """The service, as the container starts it."""

    def __init__(
        self, brokers: str = BROKERS, pulse: str = "http://127.0.0.1:1", claude: str = "", collector: str = ""
    ) -> None:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        env = os.environ | {
            "KAFKA_BROKERS": brokers,
            "PULSE_URL": pulse,
            "COPILOT_CLAUDE_URL": claude,
            "SCENARIO": str(ROOT / "scenario/island.toml"),
            "COPILOT_OPERATOR_PASSWORD": PASSWORD,
            "PORT": str(self.port),
            "OTEL_EXPORTER_OTLP_ENDPOINT": collector,
            "OTEL_METRIC_EXPORT_INTERVAL": "500",
        }
        self.process = subprocess.Popen([sys.executable, "-m", "copilot"], cwd=ROOT / "services/copilot", env=env)

    def ask(self, path: str, body: object = None, cookie: str = "") -> tuple[int, Any]:
        data = None if body is None else json.dumps(body).encode()
        headers = {"content-type": "application/json", "cookie": cookie}
        try:
            with urlopen(Request(f"http://127.0.0.1:{self.port}{path}", data, headers), timeout=10) as r:
                return r.status, json.load(r)
        except HTTPError as e:
            return e.code, json.load(e)
        except URLError, ConnectionError, TimeoutError:
            return 0, None

    def answers(self) -> bool | None:
        return True if self.ask("/healthz")[0] else None

    def healthy(self) -> bool | None:
        return True if self.ask("/healthz")[0] == 200 else None

    def proposals(self, count: int = 1) -> Any:
        def there() -> Any:
            status, body = self.ask("/v1/proposals")
            return body if status == 200 and len(body) >= count else None

        return eventually(f"{count} proposals", there)

    def sign_in(self) -> str:
        body = json.dumps({"password": PASSWORD}).encode()
        request = Request(f"http://127.0.0.1:{self.port}/v1/session", body, {"content-type": "application/json"})
        with urlopen(request, timeout=10) as r:  # noqa: S310
            return str(r.headers["set-cookie"]).split(";")[0]

    def kill(self) -> None:
        self.process.kill()
        self.process.wait()

    def stop(self) -> None:
        """Politely, so that it leaves its group and the next test need not wait until Kafka misses it."""
        self.process.terminate()
        try:
            self.process.wait(20)
        except subprocess.TimeoutExpired:
            self.kill()


@pytest.fixture
def reported() -> Iterator[tuple[str, dict[str, float]]]:
    """A collector, and the last value of every gauge that it was told."""
    app, last = FastAPI(), dict[str, float]()

    @app.post("/v1/metrics")
    async def _(request: Received) -> None:
        told = ExportMetricsServiceRequest.FromString(await request.body())
        metrics = [m for r in told.resource_metrics for s in r.scope_metrics for m in s.metrics]
        last.update({m.name: p.as_int or p.as_double for m in metrics for p in m.gauge.data_points})

    with served(app) as url:
        yield url, last


@pytest.fixture
def run() -> Iterator[Callable[..., Process]]:
    started: list[Process] = []

    def start(**kwargs: Any) -> Process:
        started.append(Process(**kwargs))
        return started[-1]

    yield start
    for p in started:
        p.stop()


def published(topic: str) -> list[bytes]:
    c = Consumer({"bootstrap.servers": BROKERS, "group.id": "test", "enable.partition.eof": True})
    c.assign([TopicPartition(topic, 0, 0)])
    out: list[bytes] = []
    while True:
        m = c.poll(10)
        assert m is not None, "Kafka went silent"
        if m.error() is not None:
            c.close()
            return out
        out.append(m.value() or b"")


def nothing_left() -> bool | None:
    with psycopg.connect(DSN) as db:
        row = db.execute("select count(*) from outbox").fetchone()
        return True if row == (0,) else None


def test_killed_at_any_moment_it_explains_each_event_once(run: Callable[..., Process], pulse: str) -> None:
    rng = random.Random(7)  # noqa: S311
    stories = [Story(f"event-{n}", [good(h) for h in range(1, 41)], 5_400_000 + n * 200 * US) for n in range(12)]
    messages = [clock()] + 2 * [m for s in stories for m in s.told()]  # everything twice, in any order
    rng.shuffle(messages)
    parts = [messages[i::12] for i in range(12)]
    for part in parts:  # most of these die while they read, write or publish
        p = run(pulse=pulse)
        eventually("an answer", p.answers)
        send(part)
        time.sleep(rng.uniform(0, 1.5))
        p.kill()
    last = run(pulse=pulse)
    listed = last.proposals(12)
    eventually("an empty outbox", nothing_left)

    assert [p["event_id"] for p in listed] == [f"event-{n}" for n in reversed(range(12))]
    sent = published(PROPOSALS)
    # A crash between Kafka's confirmation and the commit sends a message again. Then it is the same one, byte by byte.
    assert len(set(sent)) == 12
    by_event = {m.event_id: m for m in map(Proposal.FromString, sent)}
    for p in listed:
        m = by_event[p["event_id"]]
        assert m.proposal_id == m.meta.message_id == p["proposal_id"] == f"proposal-{p['event_id']}"
        assert [f.text for f in m.findings] == [f["text"] for f in p["findings"]]
        assert (m.change.full_at_uhz, m.rationale.text) == (400_000, p["rationale"]["text"])
        assert (p["writer"], p["dropped"], p["decision"]) == ("rules", 0, None)


def test_two_instances_explain_each_event_once(run: Callable[..., Process], pulse: str) -> None:
    both = [run(pulse=pulse), run(pulse=pulse)]
    for p in both:
        eventually("health", p.healthy)
    stories = [Story(f"event-{n}", [good(h) for h in range(1, 41)], 5_400_000 + n * 200 * US) for n in range(20)]
    send([clock(), *(m for s in stories for m in s.told())])
    assert both[0].proposals(20) == both[1].proposals(20)
    eventually("an empty outbox", nothing_left)
    assert len(published(PROPOSALS)) == 20


def test_it_waits_for_the_whole_story_and_survives_nonsense(
    run: Callable[..., Process], reported: tuple[str, dict[str, float]]
) -> None:
    collector, gauges = reported
    p = run(collector=collector)
    story = Story("event-1", [good(n) for n in range(1, 11)])
    *most, last = story.deliveries()
    wrong = Story("event-1", [*story.verdicts[:-1], Verdict("home-00010", "SHORT", 100_000, 5, 5, 5)])
    send([(topic, "x", b"\xff\xff not protobuf") for topic in (CLOCK, EVENTS, VERIFIED, MANIFESTS)])
    send([clock(), story.event(), story.manifest(), *most])
    eventually("health", p.healthy)
    time.sleep(2)
    assert p.ask("/v1/proposals") == (200, [])  # one home is missing
    send([wrong.deliveries()[-1]])
    time.sleep(2)
    assert p.ask("/v1/proposals") == (200, [])  # the count is right and the hash is not
    assert p.ask("/v1/events/event-1/evidence")[0] == 404
    send([last])
    proposal = p.proposals()[0]
    assert proposal["findings"][0]["text"] == "The frequency fell to 49.195 Hz, 2.0 s after the event began."
    assert proposal["change"] is None  # this pulse cannot be asked, so nobody knows whether the homes were in time
    with psycopg.connect(DSN) as db:
        assert db.execute("select count(*) from rejected").fetchone() == (4,)
    # The alert MessageRefused reads this one.
    eventually("four refusals", lambda: True if gauges.get("copilot.messages.rejected") == 4 else None)

    # What was cited stays as it was, whatever arrives now, and leads to the same answer when it is asked again.
    send([*wrong.deliveries(), wrong.manifest()])
    time.sleep(2)
    for citation in (c for f in proposal["findings"] for c in f["citations"]):
        status, answer = p.ask(citation["query_id"])
        assert (status, answer["result_sha256"]) == (200, citation["result_sha256"])


def test_only_an_operator_decides_and_only_once(run: Callable[..., Process], pulse: str) -> None:
    p = run(pulse=pulse)
    send([clock(), *Story("event-1", [good(n) for n in range(1, 11)]).told()])
    path = f"/v1/proposals/{p.proposals()[0]['proposal_id']}/decision"
    yes, no = {"outcome": "APPROVED", "reason": "tested in B"}, {"outcome": "REJECTED", "reason": "not today"}
    assert p.ask(path, yes)[0] == 401
    assert p.ask(path, yes, "ballast_operator=99999999999.00")[0] == 401
    cookie = p.sign_in()
    assert p.ask(path, {"outcome": "PERHAPS"}, cookie)[0] == 422
    assert p.ask("/v1/proposals/proposal-none/decision", yes, cookie)[0] == 404

    with ThreadPoolExecutor(8) as pool:  # eight hands on the button at the same moment
        answers = list(pool.map(lambda n: p.ask(path, yes if n % 2 else no, cookie), range(8)))
    decision = p.proposals()[0]["decision"]
    mine, other = (yes, no) if decision["outcome"] == "APPROVED" else (no, yes)
    assert sorted(status for status, _ in answers) == [200] * 4 + [409] * 4
    assert decision == mine | {"operator_id": "operator"}

    p.kill()
    again = run(pulse=pulse)
    assert again.proposals()[0]["decision"] == decision
    assert again.ask(path, mine | {"reason": "another reason"}, cookie) == (200, decision)
    status, body = again.ask(path, other, cookie)
    assert (status, body["error"].endswith("a decision is final")) == (409, True)
    eventually("an empty outbox", nothing_left)
    sent = [OperatorDecision.FromString(raw) for raw in set(published(DECISIONS))]
    assert len(sent) == 1
    assert (sent[0].outcome == DECISION_OUTCOME_APPROVED) == (mine is yes)
    assert (sent[0].operator_id, sent[0].reason) == ("operator", mine["reason"])
    assert (sent[0].change.deadband_uhz, sent[0].change.full_at_uhz) == (15_000, 400_000)
    assert sent[0].meta.event_time_us > 0
    with psycopg.connect(DSN) as db, pytest.raises(psycopg.errors.RaiseException, match="is final"):
        db.execute("update decisions set outcome = 'APPROVED'")
    with psycopg.connect(DSN) as db, pytest.raises(psycopg.errors.RaiseException, match="is final"):
        db.execute("truncate proposals, decisions")


def test_a_taken_over_writer_cannot_stop_the_explanations(run: Callable[..., Process]) -> None:
    story = Story("event-1", [good(n) for n in range(1, 11)])
    book = notebook(story.verdicts, opened_at_us=story.opened_at_us, nadir_at_us=story.opened_at_us + 2 * US,
                    closed_at_us=story.opened_at_us + 80 * US, rocof_uhz_per_s=-800_000)  # fmt: skip
    claim = {"text": "x", "citations": [forged_citation(book, "event", "event").model_dump()]}
    with fake_api(FakeApi((200, {}, {"findings": [claim]}))) as writer:
        p = run(claude=writer)
        send([clock(), *story.told(), *Story("event-2", story.verdicts, story.opened_at_us + 200 * US).told()])
        assert [(x["event_id"], x["writer"]) for x in p.proposals(2)] == [("event-2", "rules"), ("event-1", "rules")]


def test_after_losing_its_database_it_says_and_decides_nothing_twice(run: Callable[..., Process], pulse: str) -> None:
    homes = [good(n) for n in range(1, 11)]
    p = run(pulse=pulse)
    send([clock(), *Story("event-1", homes).told()])
    path = f"/v1/proposals/{p.proposals()[0]['proposal_id']}/decision"
    assert p.ask(path, {"outcome": "REJECTED"}, p.sign_in())[0] == 200
    eventually("an empty outbox", nothing_left)
    p.kill()
    empty_the_database()

    again = run(pulse=pulse)
    send([clock(), *Story("event-2", homes, 5_400_000 + 200 * US).told()])
    assert [x["event_id"] for x in again.proposals()] == ["event-2"]
    assert again.ask(path, {"outcome": "APPROVED"}, again.sign_in())[0] == 404
    eventually("an empty outbox", nothing_left)
    assert [Proposal.FromString(raw).event_id for raw in published(PROPOSALS)] == ["event-1", "event-2"]
    assert len(published(DECISIONS)) == 1


def test_a_topic_that_comes_later_is_read_too(run: Callable[..., Process]) -> None:
    delete([MANIFESTS])
    p = run()
    eventually("an answer", p.answers)
    story = Story("event-1", [good(1)])
    send([clock(), story.event(), *story.deliveries()])
    with psycopg.connect(DSN, autocommit=True) as db:
        eventually("a verdict", lambda: db.execute("select 1 from verdicts").fetchone())  # so it has subscribed
    create(MANIFESTS)
    send([story.manifest()])
    assert p.proposals()[0]["event_id"] == "event-1"


def test_there_is_nothing_to_decide_without_a_change(run: Callable[..., Process]) -> None:
    p = run()
    send([clock(), *Story("event-1", [good(1)]).told()])
    path = f"/v1/proposals/{p.proposals()[0]['proposal_id']}/decision"
    assert p.ask(path, {"outcome": "APPROVED"}, p.sign_in())[0] == 409


def test_without_kafka_it_says_so_and_still_stops(run: Callable[..., Process]) -> None:
    p = run(brokers="127.0.0.1:1")
    eventually("an answer", p.answers)
    assert p.ask("/healthz")[0] == 503
    assert p.ask("/v1/proposals") == (200, [])
    began = stopwatch_s()
    p.process.terminate()
    p.process.wait(10)
    assert stopwatch_s() - began < 10

"""The real process against a real Kafka: ./check integration."""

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
from functools import partial
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

import pytest
from ballast.device.v1.device_pb2 import DEVICE_HEALTH_FAULT, DEVICE_HEALTH_OK, DeviceState
from ballast.market.v1.market_pb2 import AvailabilityForecast
from ballast.sim.v1.clock_pb2 import ClockAnchor
from confluent_kafka import Consumer, KafkaException, Producer, TopicPartition
from confluent_kafka.admin import AdminClient
from confluent_kafka.cimpl import NewTopic

from forecast.clock import stopwatch_s, wall_us
from forecast.desk import LEAD_US, PERIOD_US, US
from forecast.fleet import KWH
from forecast.service import CLOCK, EVENTS, OUT, STATE

pytestmark = pytest.mark.stack

BROKERS = os.environ.get("KAFKA_BROKERS", "")
ROOT = Path(__file__).parents[3]
HOMES = 50
PATIENCE_S = 60.0


def eventually[T](what: str, ask: Callable[[], T | None]) -> T:
    deadline = stopwatch_s() + PATIENCE_S
    while stopwatch_s() < deadline:
        if (found := ask()) is not None:
            return found
        time.sleep(0.1)
    pytest.fail(f"waited {PATIENCE_S:.0f} s for {what}")


@pytest.fixture(autouse=True)
def _empty_topics() -> None:
    """Every test starts its own world. Settings come from the file that creates the topics everywhere else."""
    admin = AdminClient({"bootstrap.servers": BROKERS})
    names = (CLOCK, STATE, EVENTS, OUT)
    for f in admin.delete_topics(list(names)).values():
        with contextlib.suppress(KafkaException):
            f.result(30)
    contract = tomllib.loads((ROOT / "contracts/topics.toml").read_text())
    compression = {"compression.type": contract["defaults"]["compression"]}

    def create(name: str) -> bool | None:
        t = contract["topics"][name]
        config = compression | ({"cleanup.policy": "compact"} if t.get("compacted") else {})
        with contextlib.suppress(KafkaException):  # the old one is still being deleted
            admin.create_topics([NewTopic(name, t.get("partitions", 6), 1, config=config)])[name].result(30)
            return True
        return None

    for name in names:
        eventually(f"topic {name}", partial(create, name))


class World:
    """Plays edge and gateway."""

    def __init__(self) -> None:
        self.producer = Producer({"bootstrap.servers": BROKERS, "acks": "all"})

    def clock(self, scenario_us: int, revision: int = 1) -> None:
        anchor = ClockAnchor(anchor_scenario_us=scenario_us, speed_milli=1000, revision=revision)
        anchor.anchor_wall.FromMicroseconds(wall_us())
        self.send(CLOCK, "clock", anchor.SerializeToString())

    def homes(self, numbers: range, at_us: int = 0, health: int = DEVICE_HEALTH_OK) -> None:
        for n in numbers:
            m = DeviceState(
                device_id=f"home-{n:05d}",
                district_id=f"district-{n % 20:02d}",
                rated_power_w=5000,
                capacity_j=10 * KWH,
                stored_j=8 * KWH,
                household_floor_j=2 * KWH,
            )
            m.health = health  # type: ignore[assignment]
            m.meta.event_time_us = at_us
            self.send(STATE, m.device_id, m.SerializeToString())

    def send(self, topic: str, key: str, value: bytes) -> None:
        self.producer.produce(topic, value, key.encode())
        assert self.producer.flush(30) == 0


class Process:
    """The service, as the container starts it."""

    def __init__(self, homes: int = HOMES, brokers: str = BROKERS) -> None:
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        env = os.environ | {"KAFKA_BROKERS": brokers, "BALLAST_HOMES": str(homes), "PORT": str(self.port)}
        self.process = subprocess.Popen([sys.executable, "-m", "forecast"], cwd=ROOT / "services/forecast", env=env)

    def get(self, path: str) -> tuple[int, Any]:
        try:
            with urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=5) as r:
                return r.status, json.load(r)
        except HTTPError as e:
            return e.code, None
        except URLError, ConnectionError, TimeoutError:
            return 0, None

    def healthy(self) -> bool | None:
        return True if self.get("/healthz")[0] == 200 else None

    def when(self, what: str, holds: Callable[[Any], bool]) -> Any:
        def ask() -> Any:
            code, body = self.get("/v1/forecast")
            return body if code == 200 and holds(body) else None

        return eventually(what, ask)

    def kill(self) -> None:
        self.process.kill()
        self.process.wait()


@pytest.fixture
def run() -> Iterator[Callable[..., Process]]:
    started: list[Process] = []

    def start(**kwargs: Any) -> Process:
        started.append(Process(**kwargs))
        return started[-1]

    yield start
    for p in started:
        p.kill()


def published() -> list[AvailabilityForecast]:
    """Everything a consumer of committed messages can see."""
    c = Consumer({"bootstrap.servers": BROKERS, "group.id": "test", "enable.partition.eof": True})
    parts = [TopicPartition(OUT, n, 0) for n in range(6)]
    c.assign(parts)
    out, open_parts = [], len(parts)
    while open_parts:
        m = c.poll(10)
        assert m is not None, "Kafka went silent"
        if m.error() is not None:
            open_parts -= 1
        else:
            out.append(AvailabilityForecast.FromString(m.value() or b""))
    c.close()
    return out


def test_killed_at_any_moment_it_publishes_each_forecast_once(run: Callable[..., Process]) -> None:
    world, rng = World(), random.Random(7)  # noqa: S311
    world.clock(0)
    world.homes(range(1, HOMES + 1))
    for _ in range(12):  # most of these die before, while or just after they publish
        p = run()
        time.sleep(rng.uniform(0.4, 2.5))
        p.kill()
    last = run()
    body = last.when("the first forecast", lambda b: b["published"] is not None)
    eventually("health", last.healthy)
    seen = published()
    assert sorted(f.scope for f in seen) == sorted(["fleet", *(f"district-{d:02d}" for d in range(20))])
    assert len({f.meta.message_id for f in seen}) == 21
    fleet = next(f for f in seen if f.scope == "fleet")
    assert (fleet.period_start_us, fleet.period_end_us) == (0, PERIOD_US)
    assert body["published"]["message_id"] == fleet.meta.message_id == "forecast-0-fleet-r1"
    assert body["published"]["quantiles"] == body["fleet"]["quantiles"]


def test_two_instances_publish_once(run: Callable[..., Process]) -> None:
    both = [run(), run()]
    world = World()
    world.clock(0)
    world.homes(range(1, HOMES + 1))
    for p in both:
        p.when("the first forecast", lambda b: b["published"] is not None)
        eventually("health", p.healthy)
    assert len(published()) == 21


def test_revises_before_the_period_and_survives_nonsense(run: Callable[..., Process]) -> None:
    p, world = run(), World()
    world.clock(PERIOD_US - LEAD_US + US)  # the next period is due
    world.homes(range(1, HOMES + 1))
    first = p.when("revision 1", lambda b: b["published"] is not None)
    assert first["period_start_us"] == PERIOD_US
    assert "more_eligible_than_in_training" in first["flags"]

    world.send(STATE, "home-00001", b"\xff\xff not protobuf")
    world.homes(range(1, 2), at_us=1)  # one more report of the same home: nothing new
    world.homes(range(1, 26), at_us=2, health=DEVICE_HEALTH_FAULT)
    second = p.when("revision 2", lambda b: b["published"]["message_id"].endswith("r2"))
    assert second["inputs"]["messages_rejected"] == 1
    assert second["inputs"]["homes_eligible"] == HOMES - 25
    assert second["published"]["quantiles"][0]["power_w"] < first["published"]["quantiles"][0]["power_w"]
    assert "fewer_eligible_than_in_training" in second["flags"]

    p.kill()
    again = run()
    same = again.when("what was published", lambda b: b["published"] is not None)
    eventually("health", again.healthy)
    assert same["published"] == second["published"]
    assert len(published()) == 42


def test_without_kafka_it_says_so_and_still_stops(run: Callable[..., Process]) -> None:
    p = run(brokers="127.0.0.1:1")
    eventually("an answer", lambda: p.get("/healthz")[0] or None)
    assert p.get("/healthz")[0] == 503
    assert p.get("/v1/forecast")[0] == 503
    began = stopwatch_s()
    p.process.terminate()
    p.process.wait(10)
    assert stopwatch_s() - began < 10

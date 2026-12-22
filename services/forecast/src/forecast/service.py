"""Reads the topics, keeps the current view, publishes. One thread; everything it knows it can read again from Kafka."""

import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any, cast

from ballast.device.v1.device_pb2 import DeviceState
from ballast.grid.v1.grid_pb2 import GRID_EVENT_PHASE_CLOSED, GRID_EVENT_PHASE_OPENED, GridEvent
from ballast.market.v1.market_pb2 import AvailabilityForecast, PowerQuantile
from ballast.sim.v1.clock_pb2 import ClockAnchor
from confluent_kafka import OFFSET_BEGINNING, Consumer, KafkaError, KafkaException, Message, Producer, TopicPartition

from forecast import desk, telemetry
from forecast.clock import Anchor, stopwatch_s, wall_us
from forecast.desk import FLEET, Published
from forecast.fleet import Home, Homes
from forecast.model import Fleet, Model, Quantiles, careful, quantiles, scenarios

CLOCK, STATE, EVENTS, OUT = "sim.clock.v1", "device.state.v1", "grid.events.v1", "forecast.availability.v1"
SILENCE_S = 15.0  # without an answer from Kafka for this long, the service calls itself unhealthy
PING_S = 5.0


@dataclass(frozen=True, slots=True)
class View:
    """What the fleet can promise for one period, given everything read so far. Replaced as a whole, never changed."""

    start_us: int
    scopes: dict[str, Quantiles]
    known: int
    eligible: int
    known_w: int
    eligible_w: int
    eligible_share: float
    trained_share: tuple[float, float]
    event_open: bool
    published: Published | None


class Kafka:
    """One connection's worth of clients. Thrown away after any failure."""

    def __init__(self, brokers: str) -> None:
        quiet: dict[str, Any] = {"bootstrap.servers": brokers, "log_level": 2}
        # A transaction publishes the fleet and its districts together or not at all, and its id shuts out an older
        # instance of this service that is still running.
        self.producer = Producer(quiet | {"transactional.id": "forecast", "compression.type": "gzip"})
        self.consumer = Consumer(
            quiet
            | {
                "group.id": "forecast",
                "enable.auto.commit": False,
                "enable.partition.eof": True,
                "isolation.level": "read_committed",
            }
        )

    def open(self) -> set[tuple[str, int]]:
        """Settles what an earlier run left unfinished, then starts at the beginning of every topic."""
        self.producer.init_transactions(20)
        parts = []
        for topic in (CLOCK, STATE, EVENTS, OUT):
            found = self.consumer.list_topics(topic, timeout=10).topics[topic]
            if found.error is not None or not found.partitions:
                raise RuntimeError(f"topic {topic} is not there yet")
            parts += [TopicPartition(topic, n, OFFSET_BEGINNING) for n in found.partitions]
        self.consumer.assign(parts)
        return {(p.topic, p.partition) for p in parts}

    def ping(self) -> None:
        self.consumer.get_watermark_offsets(TopicPartition(CLOCK, 0), timeout=3)

    def close(self) -> None:
        self.consumer.close()


class Service:
    def __init__(self, model: Model, expected: int, brokers: str, *, publish_districts: bool) -> None:
        self.model, self.expected, self.brokers, self.publish_districts = model, expected, brokers, publish_districts
        self.view: View | None = None
        self.rejected = 0
        self._answered_s: float | None = None
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="forecast", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        """Lets a publication finish. A thread still waiting for an absent Kafka has nothing to finish."""
        self._stop.set()
        self._thread.join(8)

    @property
    def healthy(self) -> bool:
        """It has read everything there was, and Kafka has answered lately."""
        answered = self._answered_s
        return answered is not None and stopwatch_s() - answered < SILENCE_S

    def _run(self) -> None:
        """Any failure ends in a new beginning. There is nothing to lose: what matters is in Kafka."""
        while not self._stop.is_set():
            kafka = Kafka(self.brokers)
            try:
                Reading(self, kafka).go(self._stop)
            except Exception as e:  # noqa: BLE001 - whatever it was, the answer is the same
                telemetry.log("error", "starting again from the topics", reason=telemetry.reason(e))
                self._stop.wait(1)
            finally:
                kafka.close()

    def answered(self) -> None:
        self._answered_s = stopwatch_s()


class Reading:
    """One pass over the topics from the beginning, and then along with them."""

    def __init__(self, service: Service, kafka: Kafka) -> None:
        self.service, self.kafka = service, kafka
        self.homes, self.events = Homes(), desk.Events()
        self.anchor: Anchor | None = None
        self.published: dict[tuple[int, str], Published] = {}
        self.changed = True
        self.newcomer_s = stopwatch_s()
        self.cause: str | None = None
        self.take: dict[str, Callable[[bytes], None]] = {
            CLOCK: self._clock, STATE: self._state, EVENTS: self._event, OUT: self._own,
        }  # fmt: skip

    def go(self, stop: threading.Event) -> None:
        behind = self.kafka.open()
        pinged_s = 0.0
        while not stop.is_set():
            for m in self.kafka.consumer.consume(1000, timeout=0.25):
                self._read(m, behind)
            if stopwatch_s() - pinged_s > PING_S:
                pinged_s = stopwatch_s()
                try:
                    self.kafka.ping()
                except KafkaException:
                    continue
                if not behind:
                    self.service.answered()
            if not behind and self.anchor is not None and len(self.homes):
                self._look(self.anchor.at(wall_us()))

    def _read(self, m: Message, behind: set[tuple[str, int]]) -> None:
        topic, partition, value = m.topic() or "", m.partition() or 0, m.value()
        if (error := m.error()) is not None:
            if error.code() == KafkaError._PARTITION_EOF:
                if (topic, partition) in behind:
                    behind.discard((topic, partition))
                    if not behind:
                        self.service.answered()
            elif error.fatal():
                raise KafkaException(error)
            return
        if value is None:  # a deleted key: nobody writes these today, and a home that left says nothing we could use
            return
        try:
            self.take[topic](value)
        except Exception as e:  # noqa: BLE001 - a message that cannot be read must not stop those behind it
            self.service.rejected += 1
            telemetry.log(
                "warn",
                "message rejected",
                topic=topic,
                partition=partition,
                offset=m.offset(),
                reason=telemetry.reason(e),
            )
            return
        if topic == STATE and self.changed:
            sent_with = dict(cast("list[tuple[str, bytes | None]]", m.headers() or []))
            self.cause = (sent_with.get("traceparent") or b"").decode()

    def _clock(self, raw: bytes) -> None:
        anchor = Anchor.read(ClockAnchor.FromString(raw))
        if self.anchor is None or anchor > self.anchor:
            self.anchor = anchor

    def _state(self, raw: bytes) -> None:
        before = len(self.homes)
        self.changed |= self.homes.take(Home.read(DeviceState.FromString(raw)))
        if len(self.homes) > before:
            self.newcomer_s = stopwatch_s()

    def _event(self, raw: bytes) -> None:
        e = GridEvent.FromString(raw)
        if e.phase == GRID_EVENT_PHASE_OPENED:
            self.events.opened(e.event_id, e.opened_at_us)
        elif e.phase == GRID_EVENT_PHASE_CLOSED:
            self.events.closed(e.event_id)
        else:
            raise ValueError("an event that neither opened nor closed")

    def _own(self, raw: bytes) -> None:
        """What was published before, by this run or an earlier one, is the only memory this service has."""
        f = AvailabilityForecast.FromString(raw)
        revision = desk.revision_of(f.meta.message_id)
        if revision is None:
            return  # from a stand-in
        self._remember(f, revision)

    def _remember(self, f: AvailabilityForecast, revision: int) -> None:
        held = self.published.get((f.period_start_us, f.scope))
        if held is None or revision > held.revision:
            pairs = tuple((q.probability_milli, q.power_w) for q in f.quantiles)
            self.published[f.period_start_us, f.scope] = Published(
                revision, f.meta.message_id, f.meta.event_time_us, f.model_version, pairs
            )

    def _look(self, now_us: int) -> None:
        """Looks at the fleet again if it or the period changed, and publishes if that is due."""
        start_us = desk.period_start(now_us)
        old, last, event_open = self.service.view, self.published.get((start_us, FLEET)), self.events.open_at(now_us)
        if self.changed or old is None or old.start_us != start_us:
            view = self._view(self.homes.fleet(self.service.model), start_us, last, event_open=event_open)
            self.changed = False
        else:
            view = replace(old, event_open=event_open, published=last)
        self.service.view = view

        if not desk.enough(len(self.homes), self.service.expected, stopwatch_s() - self.newcomer_s):
            return
        revision = desk.next_revision(now_us, start_us, last, view.scopes[FLEET].p10_w, event_open=event_open)
        if revision is not None:
            self._publish(view, revision, now_us)
            self.service.view = replace(view, published=self.published[start_us, FLEET])

    def _view(self, fleet: Fleet, start_us: int, last: Published | None, *, event_open: bool) -> View:
        model = self.service.model
        period = model.periods[start_us // desk.PERIOD_US % len(model.periods)]
        power = scenarios(period, model.step_kwh, fleet)
        scopes = {FLEET: careful(quantiles(power.sum(axis=1)), period, fleet)}
        scopes |= {d: quantiles(power[:, n]) for n, d in enumerate(fleet.districts)}
        return View(
            start_us=start_us,
            scopes=scopes,
            known=len(self.homes),
            eligible=len(fleet.key),
            known_w=fleet.known_w,
            eligible_w=int(fleet.rated_w.sum()),
            eligible_share=fleet.eligible_share,
            trained_share=period.eligible_share,
            event_open=event_open,
            published=last,
        )

    def _publish(self, view: View, revision: int, now_us: int) -> None:
        producer = self.kafka.producer
        forecasts = [
            self._forecast(view, scope, q, revision, now_us)
            for scope, q in view.scopes.items()
            if scope == FLEET or self.service.publish_districts
        ]
        with telemetry.publishing(self.cause, period_start_us=view.start_us, revision=revision) as headers:
            producer.begin_transaction()
            for f in forecasts:
                producer.produce(OUT, f.SerializeToString(), f.scope.encode(), headers=headers)
            producer.commit_transaction(10)
        for f in forecasts:
            self._remember(f, revision)
        about = {"period_start_us": view.start_us, "revision": revision, "p10_w": view.scopes[FLEET].p10_w}
        telemetry.log("info", "forecast published", **about, homes=view.known, eligible=view.eligible)

    def _forecast(self, view: View, scope: str, q: Quantiles, revision: int, now_us: int) -> AvailabilityForecast:
        f = AvailabilityForecast(
            scope=scope,
            period_start_us=view.start_us,
            period_end_us=view.start_us + desk.PERIOD_US,
            quantiles=[PowerQuantile(probability_milli=p, power_w=w) for p, w in q.pairs()],
            model_version=self.service.model.version,
        )
        f.meta.message_id = desk.message_id(view.start_us, scope, revision)
        f.meta.event_time_us = now_us
        f.meta.produced_at.FromMicroseconds(wall_us())
        f.meta.producer = "forecast"
        return f

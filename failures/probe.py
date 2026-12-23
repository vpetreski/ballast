"""The hands of the failure runner inside the network of a stack: reads any topic, and disturbs the live one.

Runs in the skeleton's image, which has a Kafka client. One JSON request per line on standard input, one answer per line.
"""

import json
import random
import sys
import time
import tomllib
from importlib import import_module
from pathlib import Path

GENERATED = Path("/ballast/contracts/gen/python")
sys.path.insert(0, str(GENERATED))

from confluent_kafka import OFFSET_BEGINNING, OFFSET_END, Consumer, KafkaException, Producer, TopicPartition  # noqa: E402
from confluent_kafka.admin import AdminClient  # noqa: E402

KAFKA = {"bootstrap.servers": "kafka:9092"}
TOPICS = tomllib.loads(Path("/ballast/contracts/topics.toml").read_text())["topics"]
LIVE = "telemetry.readings.v1"
PATIENCE_S = 60


def message_type(name: str):
    package, _, short = name.rpartition(".")
    [file] = (GENERATED / package.replace(".", "/")).glob("*_pb2.py")
    return getattr(import_module(f"{package}.{file.stem}"), short)


def plain(message) -> dict:
    """Whole numbers stay numbers, enums become the word that tells them apart, lists become their length."""
    out = {}
    for field in message.DESCRIPTOR.fields:
        value = getattr(message, field.name)
        if field.is_repeated:
            out[field.name] = len(value)
        elif field.message_type:
            out[field.name] = plain(value)
        elif field.enum_type:
            prefix = field.enum_type.values_by_number[0].name.removesuffix("UNSPECIFIED")
            out[field.name] = field.enum_type.values_by_number[value].name.removeprefix(prefix)
        elif not isinstance(value, bytes):
            out[field.name] = value
    return out


def patiently(ask):
    """A broker that was just killed answers again soon, and so does a group that still waits for a member that is gone."""
    deadline = time.monotonic() + PATIENCE_S
    while True:
        try:
            return ask()
        except KafkaException:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.2)


class Reader:
    """Follows one topic, from its beginning or from now; every call returns what is new up to the end of this moment."""

    def __init__(self, topic: str, from_now: bool = False):
        self.topic = topic
        settings = {"group.id": "failures", "enable.auto.commit": False, "auto.offset.reset": "earliest"}
        # Questions queue behind a fetch that waits for news, so no fetch may wait long.
        self.consumer = Consumer(KAFKA | settings | {"fetch.wait.max.ms": 10})
        found = self.consumer.list_topics(topic, timeout=PATIENCE_S).topics[topic]
        self.next = dict.fromkeys(found.partitions, OFFSET_BEGINNING)
        if from_now:
            self.next = {p: high for p, (_, high) in self.edges().items()}
        self.consumer.assign([TopicPartition(topic, p, offset) for p, offset in self.next.items()])

    def edges(self) -> dict[int, tuple[int, int]]:
        ask = self.consumer.get_watermark_offsets
        return {p: patiently(lambda p=p: ask(TopicPartition(self.topic, p), timeout=PATIENCE_S)) for p in self.next}

    def news(self) -> list:
        ends = {p: high for p, (low, high) in self.edges().items() if high > low}
        found, deadline = [], time.monotonic() + PATIENCE_S
        while any(self.next[p] < end for p, end in ends.items()):
            if time.monotonic() > deadline:
                raise TimeoutError(f"{self.topic}: read up to {self.next}, wanted {ends}")
            m = self.consumer.poll(0.1)
            if m and not m.error():  # an error is a broker that is away for now; the deadline decides
                found.append(m)
                self.next[m.partition()] = m.offset() + 1
                deadline = time.monotonic() + PATIENCE_S
        return found


readers: dict[str, Reader] = {}
live: list[tuple] = []  # every live reading since `listen`: when, partition, key, the message, and its two numbers
taken: list[tuple] = []


def raw(topic: str) -> list:
    if topic not in readers:
        readers[topic] = Reader(topic)
    return readers[topic].news()


def read(topic: str) -> list[dict]:
    """What is new in a topic, decoded. The inside of a signed message is under "inner"."""
    kind, inner = (TOPICS[topic].get(k) for k in ("message", "payload"))
    out = []
    for m in raw(topic):
        if m.value() is None:
            continue
        message = message_type(kind).FromString(m.value())
        row = plain(message) | {"key": m.key().decode()}
        if inner:
            row["inner"] = plain(message_type(inner).FromString(message.payload))
        out.append(row)
    return out


def listen() -> None:
    """The live topic is long, and only the run that begins now matters."""
    live.clear()
    readers[LIVE] = Reader(LIVE, from_now=True)


def hear() -> None:
    reading = message_type(TOPICS[LIVE]["message"])
    for m in raw(LIVE):
        r = reading.FromString(m.value())
        live.append((r.meta.event_time_us, m.partition(), m.key(), m.value(), r.sequence, r.frequency_uhz))


def readings(from_us: int, to_us: int) -> list[tuple]:
    """The live readings of a while as (device, sequence, microseconds, microhertz)."""
    hear()
    return [(key.decode(), sequence, at, uhz) for at, _, key, _, sequence, uhz in live if from_us <= at < to_us]


def take(from_us: int) -> int:
    """Remembers the live readings since a moment, exactly as the gateway wrote them."""
    hear()
    taken[:] = sorted(row[:4] for row in live if row[0] >= from_us)
    return len(taken)


def forget_readings() -> None:
    """Empties the live topic."""
    admin = AdminClient(KAFKA)
    partitions = admin.list_topics(LIVE, timeout=PATIENCE_S).topics[LIVE].partitions
    for done in admin.delete_records([TopicPartition(LIVE, p, OFFSET_END) for p in partitions]).values():
        done.result(PATIENCE_S)


def replay(delay_us: int, copy_delay_us: int, seed: int, speed: float) -> dict:
    """Writes the remembered readings again, each up to so much too late.

    They are told at the pace of a run, `speed` times faster than life. In one burst pulse would read them as one batch, and the
    order within a batch says nothing. With a `copy_delay_us` every reading comes a second time, up to that much later. Each
    stays in its partition.
    """
    luck = random.Random(seed)
    arrivals = [(at + luck.randint(0, delay_us), n) for n, (at, *_) in enumerate(taken)]
    if copy_delay_us:
        arrivals += [(at + luck.randint(0, copy_delay_us), n) for n, (at, *_) in enumerate(taken)]
    arrivals.sort()
    newest: dict[bytes, int] = {}
    overtaken = 0
    for _, n in arrivals:
        overtaken += n < newest.get(taken[n][2], -1)
        newest[taken[n][2]] = max(n, newest.get(taken[n][2], -1))

    producer = Producer(KAFKA | {"enable.idempotence": True})
    began = time.monotonic()
    for at, n in arrivals:
        _, partition, key, value = taken[n]
        time.sleep(max(0.0, (at - arrivals[0][0]) / 1e6 / speed - (time.monotonic() - began)))
        producer.produce(LIVE, key=key, value=value, partition=partition)
        producer.poll(0)
    if producer.flush(PATIENCE_S):
        raise TimeoutError("Kafka did not take the readings back")
    return {"written": len(arrivals), "overtaken": overtaken}


def lag(group: str, topic: str) -> int:
    """How many messages of a topic a consumer group has not confirmed, by Kafka's own account."""
    consumer = Consumer(KAFKA | {"group.id": group, "enable.auto.commit": False})
    try:
        partitions = [TopicPartition(topic, p) for p in consumer.list_topics(topic, timeout=PATIENCE_S).topics[topic].partitions]
        behind = 0
        for tp in consumer.committed(partitions, timeout=PATIENCE_S):
            low, high = consumer.get_watermark_offsets(tp, timeout=PATIENCE_S)
            behind += high - (tp.offset if tp.offset >= 0 else low)
        return behind
    finally:
        consumer.close()


def forget_group(group: str) -> None:
    """Its next member begins where the topics begin."""
    admin = AdminClient(KAFKA)  # must outlive the answer
    patiently(lambda: admin.delete_consumer_groups([group])[group].result(PATIENCE_S))


ORDERS = {f.__name__: f for f in (read, listen, readings, take, forget_readings, replay, lag, forget_group)}
for line in sys.stdin:
    name, arguments = json.loads(line)
    try:
        answer = {"ok": ORDERS[name](**arguments)}
    except (KafkaException, TimeoutError, LookupError) as e:
        answer = {"error": f"{type(e).__name__}: {e}"}
    print(json.dumps(answer), flush=True)

"""One small program that can stand in for any Ballast service.

It keeps the whole story running while the real services are built: a module replaces its stand-in, and the end-to-end
test must stay green. It is deliberately naive (one process per role, no retries, no outbox) and it never ships.
Usage: standin.py ROLE, with ROLE one of the functions at the bottom.
"""

import hashlib
import json
import os
import sys
import time
import tomllib
from functools import cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import psycopg
from confluent_kafka import Consumer, KafkaError, KafkaException, Producer
from confluent_kafka.admin import AdminClient, NewTopic
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

ROOT = Path(os.environ.get("BALLAST_ROOT", "/ballast"))
sys.path[:0] = [str(ROOT / "contracts/gen/python"), str(ROOT / "conformance/reference")]

import island  # noqa: E402
from ballast.common.v1 import meta_pb2 as common  # noqa: E402
from ballast.copilot.v1 import copilot_pb2 as copilot_v1  # noqa: E402
from ballast.device.v1 import device_pb2 as device_v1  # noqa: E402
from ballast.dispatch.v1 import dispatch_pb2 as dispatch_v1  # noqa: E402
from ballast.grid.v1 import grid_pb2 as grid_v1  # noqa: E402
from ballast.ledger.v1 import ledger_pb2 as ledger_v1  # noqa: E402
from ballast.market.v1 import market_pb2 as market_v1  # noqa: E402
from ballast.sim.v1 import clock_pb2 as sim_v1  # noqa: E402

SC = island.SCENARIO
TOPICS = tomllib.loads((ROOT / "contracts/topics.toml").read_text())
BROKERS = os.environ.get("KAFKA_BROKERS", "kafka:9092")
HOMES = int(os.environ.get("BALLAST_HOMES", "50"))
SOLD_W = int(SC["homes"]["awarded_mw"] * 1e6)
SHARE_W = SOLD_W // SC["homes"]["count"]  # one home's part of the award
US = 1_000_000
HOUR_US = 3600 * US
CURRENCY = "ISL"
ROLE = sys.argv[1] if len(sys.argv) > 1 else ""


KEYS = Path("/keys")


@cache
def private_key(key_id: str) -> Ed25519PrivateKey:
    """Dispatch mounts only its own key; edge mounts the fleet seed. Neither can sign for the other."""
    if key_id == "dispatch":
        return Ed25519PrivateKey.from_private_bytes(bytes.fromhex((KEYS / "dispatch/signing.key").read_text()))
    seed = (KEYS / "edge/fleet.seed").read_text()
    return Ed25519PrivateKey.from_private_bytes(hashlib.sha256(f"{seed}|{key_id}".encode()).digest())


@cache
def public_keys() -> dict[str, Ed25519PublicKey]:
    rows = (line.split(",") for line in (KEYS / "public/keys.csv").read_text().splitlines())
    return {key_id: Ed25519PublicKey.from_public_bytes(bytes.fromhex(raw)) for key_id, raw in rows}


def meta(message_id: str, at_us: int) -> common.Meta:
    m = common.Meta(message_id=message_id, event_time_us=at_us, producer=ROLE)
    m.produced_at.GetCurrentTime()
    return m


def signed(key_id: str, device: str, inner) -> common.Signed:
    payload = inner.SerializeToString()
    return common.Signed(
        meta=inner.meta, device_id=device, key_id=key_id, payload=payload, signature=private_key(key_id).sign(payload)
    )


def opened(envelope: common.Signed, key_id: str, kind):
    if envelope.key_id != key_id:
        raise InvalidSignature(f"signed by {envelope.key_id}, expected {key_id}")
    public_keys()[key_id].verify(envelope.signature, envelope.payload)
    return kind.FromString(envelope.payload)


class Bus:
    def __init__(self, *topics: str):
        self.producer = Producer({"bootstrap.servers": BROKERS, "enable.idempotence": True, "linger.ms": 5})
        self.consumer = None
        if topics:
            self.consumer = Consumer({"bootstrap.servers": BROKERS, "group.id": ROLE, "auto.offset.reset": "earliest", "enable.auto.commit": False})
            self.consumer.subscribe(list(topics))

    def send(self, topic: str, key: str, message) -> None:
        self.producer.produce(topic, key=key.encode(), value=message.SerializeToString())
        self.producer.poll(0)

    def flush(self) -> None:
        if self.producer.flush(30):
            raise RuntimeError("Kafka did not confirm every message")

    def read(self):
        while True:
            m = self.consumer.poll(1.0)
            if m is None:
                continue
            if m.error():
                if m.error().code() == KafkaError.UNKNOWN_TOPIC_OR_PART:
                    continue
                raise KafkaException(m.error())
            yield m.topic(), m.value()


def database(name: str) -> psycopg.Connection:
    password = os.environ[f"{name.upper()}_DB_PASSWORD"]
    return psycopg.connect(host="postgres", dbname=name, user=name, password=password, autocommit=True)


def serve(port: int, answer) -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            code, body = (200, {"status": "ok", "service": ROLE, "standin": True}) if self.path == "/healthz" else answer(self.path)
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_):
            pass

    Thread(target=ThreadingHTTPServer(("", port), Handler).serve_forever, daemon=True).start()


def topics() -> None:
    """Creates every topic of contracts/topics.toml and exits."""
    default = TOPICS["defaults"]["partitions"]
    wanted = []
    for name, t in TOPICS["topics"].items():
        config = {"cleanup.policy": "compact"} if t.get("compacted") else {"retention.ms": str(t["retention_hours"] * 3_600_000)}
        config["compression.type"] = TOPICS["defaults"]["compression"]
        wanted.append(NewTopic(name, num_partitions=t.get("partitions", default), replication_factor=1, config=config))
    admin = AdminClient({"bootstrap.servers": BROKERS})  # must outlive the replies
    for name, future in admin.create_topics(wanted).items():
        try:
            future.result(30)
        except KafkaException as e:
            if e.args[0].code() != KafkaError.TOPIC_ALREADY_EXISTS:
                raise
        print("topic", name, flush=True)


def edge() -> None:
    """Stands in for edge and gateway: owns the clock, the homes and the physics."""
    bus = Bus("dispatch.commands.v1")
    devices = {f"home-{n:05d}": f"district-{n % SC['homes']['districts']:02d}" for n in range(1, HOMES + 1)}
    anchor = sim_v1.ClockAnchor(meta=meta("clock-1", 0), anchor_scenario_us=0, speed_milli=1000, revision=1)
    anchor.anchor_wall.GetCurrentTime()
    bus.send("sim.clock.v1", "clock", anchor)
    full = int(SC["homes"]["capacity_kwh"] * 3_600_000)
    for d, district in devices.items():
        bus.send("device.state.v1", d, device_v1.DeviceState(
            meta=meta(f"state-{d}-1", 0), device_id=d, district_id=district, rated_power_w=SC["homes"]["rated_power_w"], capacity_j=full,
            stored_j=full * 8 // 10, household_floor_j=int(full * SC["homes"]["household_floor"]), health=device_v1.DEVICE_HEALTH_OK))
    bus.flush()
    armed: dict[str, dispatch_v1.Command] = {}
    for _, raw in bus.read():
        envelope = common.Signed.FromString(raw)
        order = opened(envelope, "dispatch", dispatch_v1.Command)
        held = armed.get(order.device_id)
        fresh = held is None or (order.epoch, order.version) > (held.epoch, held.version)
        if fresh:
            armed[order.device_id] = order
        outcome = device_v1.ACK_OUTCOME_ACCEPTED if fresh else device_v1.ACK_OUTCOME_REJECTED_STALE
        bus.send("device.acks.v1", order.device_id, device_v1.CommandAck(
            meta=meta(f"ack-{order.device_id}-{order.epoch}-{order.version}", order.valid_from_us), device_id=order.device_id,
            award_id=order.award_id, epoch=order.epoch, version=order.version, outcome=outcome))
        if len(armed) == HOMES:
            break
    trace = island.simulate(SC["homes"]["awarded_mw"])["trace"]
    print(f"{HOMES} homes armed, the unit trips", flush=True)
    delivered = dict.fromkeys(devices, 0)
    samples: dict[str, list] = {d: [] for d in devices}
    for n, (at_s, hz, _, _) in enumerate(trace, start=1):
        at, f = round(at_s * US), round(hz * US)
        for d in devices:
            c = armed[d].curve
            w = island.droop_w(f, c.nominal_uhz, c.deadband_uhz, c.full_at_uhz, c.power_limit_w)
            delivered[d] += w // 10  # one sample is a tenth of a second
            if n % 10 == 0:
                samples[d].append(device_v1.EvidenceSample(at_us=at, frequency_uhz=f, power_w=w))
                bus.send("telemetry.readings.v1", d, device_v1.Reading(
                    meta=meta(f"reading-{d}-{n}", at), device_id=d, district_id=devices[d], sequence=n, frequency_uhz=f, power_w=w))
    end = round(trace[-1][0] * US)
    for d, district in devices.items():
        c = armed[d]
        bus.send("device.evidence.v1", d, signed(f"device:{d}", d, device_v1.Evidence(
            meta=meta(f"evidence-{d}-1", end), device_id=d, district_id=district, award_id=c.award_id, epoch=c.epoch, version=c.version,
            from_us=0, to_us=end, delivered_j=delivered[d], samples=samples[d])))
        bus.send("meter.readings.v1", d, signed(f"meter:{d}", d, device_v1.MeterReading(
            meta=meta(f"meter-{d}-1", end), device_id=d, meter_id=f"meter-{d}", from_us=0, to_us=end, exported_j=delivered[d])))
    bus.flush()
    print("evidence sent", flush=True)
    wait()


def forecast() -> None:
    bus = Bus("device.state.v1")
    can: dict[str, int] = {}
    for _, raw in bus.read():
        s = device_v1.DeviceState.FromString(raw)
        can[s.device_id] = s.rated_power_w if s.stored_j > s.household_floor_j else 0
        if len(can) == HOMES:
            break
    fleet = sum(can.values())
    bus.send("forecast.availability.v1", "fleet", market_v1.AvailabilityForecast(
        meta=meta("forecast-1", 0), scope="fleet", period_start_us=0, period_end_us=4 * HOUR_US, model_version="standin",
        quantiles=[market_v1.PowerQuantile(probability_milli=p, power_w=fleet * share // 100) for p, share in ((100, 80), (500, 90), (900, 97))]))
    bus.flush()
    wait()


def market() -> None:
    bus = Bus("forecast.availability.v1")
    awards = []
    serve(7470, lambda path: (200, awards) if path == "/v1/awards" else (404, {}))
    for _, raw in bus.read():
        f = market_v1.AvailabilityForecast.FromString(raw)
        if f.scope != "fleet" or awards:  # one award: what was sold does not change with a later revision
            continue
        p10 = next(q.power_w for q in f.quantiles if q.probability_milli == 100)
        bus.send("market.awards.v1", "award-1", market_v1.Award(
            meta=meta("award-1", f.period_start_us), award_id="award-1", period_start_us=f.period_start_us, period_end_us=f.period_end_us,
            awarded_w=min(p10, SHARE_W * HOMES), availability_price_micros_per_mw_h=12_000_000, utilisation_price_micros_per_mwh=180_000_000, currency=CURRENCY))
        bus.flush()
        awards.append({"award_id": "award-1", "period_start_us": f.period_start_us, "period_end_us": f.period_end_us, "awarded_w": min(p10, SHARE_W * HOMES),
                       "availability_price_micros_per_mw_h": 12_000_000, "utilisation_price_micros_per_mwh": 180_000_000, "currency": CURRENCY})


def dispatch() -> None:
    bus = Bus("device.state.v1", "market.awards.v1", "grid.events.v1", "device.evidence.v1", "meter.readings.v1")
    districts, award, closed = {}, None, None
    evidence, meters, done = {}, {}, set()
    ordered = False
    nominal, dead, full = (round(x * US) for x in (SC["grid"]["nominal_hz"], SC["droop"]["deadband_hz"], SC["droop"]["full_at_hz"]))
    for topic, raw in bus.read():
        if topic == "device.state.v1":
            s = device_v1.DeviceState.FromString(raw)
            districts[s.device_id] = s.district_id
        elif topic == "market.awards.v1":
            award = market_v1.Award.FromString(raw)
        elif topic == "grid.events.v1":
            e = grid_v1.GridEvent.FromString(raw)
            closed = e if e.phase == grid_v1.GRID_EVENT_PHASE_CLOSED else closed
        elif topic == "device.evidence.v1":
            env = common.Signed.FromString(raw)
            evidence[env.device_id] = opened(env, f"device:{env.device_id}", device_v1.Evidence)
        else:
            env = common.Signed.FromString(raw)
            meters[env.device_id] = opened(env, f"meter:{env.device_id}", device_v1.MeterReading)
        if award and not ordered and len(districts) == HOMES:
            ordered = True
            limit = award.awarded_w // HOMES
            for d in sorted(districts):
                bus.send("dispatch.commands.v1", d, signed("dispatch", d, dispatch_v1.Command(
                    meta=meta(f"command-{d}-1-1", 0), device_id=d, award_id=award.award_id, kind=dispatch_v1.COMMAND_KIND_ARM, epoch=1, version=1,
                    valid_from_us=award.period_start_us, until_us=award.period_end_us,
                    curve=dispatch_v1.DroopCurve(nominal_uhz=nominal, deadband_uhz=dead, full_at_uhz=full, power_limit_w=limit))))
            bus.flush()
        if closed and closed.event_id not in done and len(evidence) == len(meters) == HOMES:
            done.add(closed.event_id)
            accepted = {}
            for d, ev in sorted(evidence.items()):
                metered = meters[d].exported_j
                agree = abs(ev.delivered_j - metered) * 100 <= 2 * max(metered, 1)
                accepted[d] = min(ev.delivered_j, metered) if agree else 0
                bus.send("delivery.verified.v1", d, dispatch_v1.DeliveryVerified(
                    meta=meta(f"verified-{closed.event_id}-{d}", closed.closed_at_us), event_id=closed.event_id, award_id=ev.award_id, device_id=d,
                    district_id=districts[d], from_us=closed.opened_at_us, to_us=closed.closed_at_us, owed_j=ev.delivered_j, evidence_j=ev.delivered_j,
                    metered_j=metered, accepted_j=accepted[d], verdict=dispatch_v1.DELIVERY_VERDICT_DELIVERED if agree else dispatch_v1.DELIVERY_VERDICT_DISPUTED))
            bus.send("delivery.manifest.v1", closed.event_id, dispatch_v1.DeliveryManifest(
                meta=meta(f"manifest-{closed.event_id}", closed.closed_at_us), event_id=closed.event_id, award_id=award.award_id,
                deliveries=len(accepted), accepted_j=sum(accepted.values()), deliveries_sha256=island.manifest_sha256(accepted), armed_w=limit * HOMES))
            bus.flush()


def pulse() -> None:
    bus = Bus("telemetry.readings.v1")
    det = SC["detector"]
    low, high, calm = round(det["open_below_hz"] * US), round(det["close_above_hz"] * US), round(det["close_after_s"] * US)
    latest = {"at_us": 0, "frequency_uhz": 0}
    event, above, newest = None, None, -1
    serve(7440, lambda path: (200, latest) if path == "/v1/grid" else (404, {}))
    for _, raw in bus.read():
        r = device_v1.Reading.FromString(raw)
        at = r.meta.event_time_us
        if at <= newest:
            continue  # another home's view of a moment already seen
        newest, f = at, r.frequency_uhz
        latest.update(at_us=at, frequency_uhz=f)
        if event is None and f < low:
            event = grid_v1.GridEvent(event_id=island.event_id("island", at), kind=grid_v1.GRID_EVENT_KIND_UNDERFREQUENCY,
                                      phase=grid_v1.GRID_EVENT_PHASE_OPENED, opened_at_us=at, nadir_uhz=f, nadir_at_us=at)
            event.meta.CopyFrom(meta(f"event-{event.event_id}-opened", at))
            bus.send("grid.events.v1", "grid", event)
        elif event is not None:
            if f < event.nadir_uhz:
                event.nadir_uhz, event.nadir_at_us = f, at
            above = (above if above is not None else at) if f > high else None
            if above is not None and at - above >= calm:
                event.phase, event.closed_at_us = grid_v1.GRID_EVENT_PHASE_CLOSED, at
                event.meta.CopyFrom(meta(f"event-{event.event_id}-closed", at))
                bus.send("grid.events.v1", "grid", event)
                event, above = None, None
        bus.producer.flush(5)


def ledger() -> None:
    bus = Bus("market.awards.v1", "delivery.verified.v1", "delivery.manifest.v1")
    db = database("ledger")
    db.execute("create table if not exists postings (posting_id text primary key, entry_id text not null, account_id text not null, kind text not null, amount_micros bigint not null)")
    awards, deliveries, manifests = {}, {}, {}
    serve(7480, lambda path: (200, dict(zip(("postings", "sum_micros", "unbalanced_entries"), db.execute(
        "select count(*), coalesce(sum(amount_micros), 0)::bigint, (select count(*) from (select entry_id from postings group by 1 having sum(amount_micros) <> 0) x) from postings").fetchone()))) if path == "/v1/books" else (404, {}))
    for topic, raw in bus.read():
        if topic == "market.awards.v1":
            a = market_v1.Award.FromString(raw)
            awards[a.award_id] = a
        elif topic == "delivery.verified.v1":
            v = dispatch_v1.DeliveryVerified.FromString(raw)
            deliveries.setdefault(v.event_id, {})[v.device_id] = v
        else:
            m = dispatch_v1.DeliveryManifest.FromString(raw)
            manifests[m.event_id] = m
        for event, m in list(manifests.items()):
            got = deliveries.get(event, {})
            if m.award_id not in awards or len(got) < m.deliveries:
                continue
            if island.manifest_sha256({d: v.accepted_j for d, v in got.items()}) != m.deliveries_sha256:
                raise RuntimeError(f"manifest of {event} does not match what arrived")
            a = awards[m.award_id]
            hours = (a.period_end_us - a.period_start_us) // 3_600_000_000
            ready = min(a.awarded_w, m.armed_w) * hours * a.availability_price_micros_per_mw_h // 1_000_000 // len(got)
            for d, v in sorted(got.items()):
                energy = v.accepted_j * a.utilisation_price_micros_per_mwh // 3_600_000_000  # joules in a megawatt hour
                for what, owner, amount in (("AVAILABILITY", "", ready), ("UTILISATION", event, energy)):
                    for kind, other, value in ((what, "operator", amount), ("FEE", "platform", -(amount // 10))):
                        entry = f"{owner or a.award_id}-{d}-{what}-{kind}".lower()
                        for account, part in ((f"member:{d}", value), (other, -value)):
                            posting = f"{entry}-{account}"
                            db.execute("insert into postings values (%s, %s, %s, %s, %s) on conflict do nothing", (posting, entry, account, kind, part))
                            bus.send("ledger.postings.v1", f"{account}/{posting}", ledger_v1.Posting(
                                meta=meta(posting, v.to_us), posting_id=posting, entry_id=entry, account_id=account,
                                kind=ledger_v1.PostingKind.Value(f"POSTING_KIND_{kind}"), amount_micros=part, currency=CURRENCY,
                                award_id=m.award_id, event_id=owner))
            bus.flush()
            del manifests[event]


def members() -> None:
    bus = Bus("ledger.postings.v1")
    db = database("members")
    db.execute("create table if not exists lines (posting_id text primary key, device_id text not null, event_id text not null, amount_micros bigint not null)")

    def statement(path: str):
        device = path.removeprefix("/v1/statements/")
        rows = db.execute("select event_id, amount_micros from lines where device_id = %s order by posting_id", (device,)).fetchall()
        if not rows:
            return 404, {"error": "no statement yet"}
        return 200, {"device_id": device, "currency": CURRENCY, "total_micros": sum(r[1] for r in rows), "lines": [{"event_id": e, "amount_micros": a} for e, a in rows]}

    serve(7490, statement)
    for _, raw in bus.read():
        p = ledger_v1.Posting.FromString(raw)
        if p.account_id.startswith("member:"):
            db.execute("insert into lines values (%s, %s, %s, %s) on conflict do nothing", (p.posting_id, p.account_id.removeprefix("member:"), p.event_id, p.amount_micros))


def copilot() -> None:
    bus = Bus("grid.events.v1", "delivery.manifest.v1")
    closed, manifests, proposals = {}, {}, []
    serve(7460, lambda path: (200, proposals) if path == "/v1/proposals" else (404, {}))
    for topic, raw in bus.read():
        if topic == "grid.events.v1":
            e = grid_v1.GridEvent.FromString(raw)
            if e.phase == grid_v1.GRID_EVENT_PHASE_CLOSED:
                closed[e.event_id] = e
        else:
            m = dispatch_v1.DeliveryManifest.FromString(raw)
            manifests[m.event_id] = m
        for event in closed.keys() & manifests.keys() - {p["event_id"] for p in proposals}:
            e, m = closed[event], manifests[event]
            text = f"Frequency fell to {e.nadir_uhz / US:.3f} Hz. {m.deliveries} homes delivered {m.accepted_j} J."
            cite = copilot_v1.Citation(query_id=f"manifest/{event}", result_sha256=m.deliveries_sha256)
            bus.send("copilot.proposals.v1", f"proposal-{event}", copilot_v1.Proposal(
                meta=meta(f"proposal-{event}", e.closed_at_us), proposal_id=f"proposal-{event}", event_id=event,
                findings=[copilot_v1.Claim(text=text, citations=[cite])], change=copilot_v1.ParameterChange(deadband_uhz=15_000, full_at_uhz=500_000)))
            bus.flush()
            proposals.append({"proposal_id": f"proposal-{event}", "event_id": event, "findings": [{"text": text}]})


def wait() -> None:
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    roles = {f.__name__: f for f in (topics, edge, forecast, market, dispatch, pulse, ledger, members, copilot)}
    roles[ROLE]()

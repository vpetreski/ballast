"""Three loops: messages into the database, settled events into proposals, the outbox into Kafka.

Each has its own connections. Whatever goes wrong, it throws them away and begins again from what is committed.
"""

import threading
from collections.abc import Callable
from typing import Any, cast

from confluent_kafka import Consumer, KafkaError, KafkaException, Message, Producer
from pydantic import ValidationError

from copilot import inbox, rules, store, telemetry, web
from copilot.check import MOST_FINDINGS, Checked, Draft, check
from copilot.clock import stopwatch_s
from copilot.evidence import AskPulse, Notebook
from copilot.scenario import Scenario

SILENCE_S = 15.0  # a loop that has done nothing useful for so long makes the service unhealthy
PING_S = 5.0
WRITER_S = 150.0  # longer than the Claude writer gives itself


class Service:
    def __init__(self, dsn: str, brokers: str, scenario: Scenario, ask_pulse: AskPulse, claude_url: str) -> None:
        """Without a claude_url the rules write everything."""
        self.dsn, self.scenario, self.ask_pulse, self.claude_url = dsn, scenario, ask_pulse, claude_url
        self.rejected = 0  # since the start; the table `rejected` keeps each one
        self.kafka: dict[str, Any] = {"bootstrap.servers": brokers, "log_level": 2}
        self._stop = threading.Event()
        self._well_s: dict[str, float] = {}
        self._not_before_s: dict[str, float] = {}
        self._threads = [
            threading.Thread(target=self._forever, args=(name, loop), name=name, daemon=True)
            for name, loop in (("inbox", self._inbox), ("desk", self._desk), ("outbox", self._outbox))
        ]

    def start(self) -> None:
        for thread in self._threads:
            thread.start()

    def stop(self) -> None:
        """What is not finished in time is finished by the next start."""
        self._stop.set()
        deadline = stopwatch_s() + 7
        for thread in self._threads:
            thread.join(max(deadline - stopwatch_s(), 0))

    @property
    def healthy(self) -> bool:
        now = stopwatch_s()
        return len(self._well_s) == len(self._threads) and all(now - s < SILENCE_S for s in self._well_s.values())

    def _well(self, name: str, busy_s: float = 0) -> None:
        self._well_s[name] = stopwatch_s() + busy_s

    def _forever(self, name: str, loop: Callable[[store.Db], None]) -> None:
        while not self._stop.is_set():
            try:
                with store.connect(self.dsn) as db:
                    loop(db)
            except Exception as e:  # noqa: BLE001 - whatever it was, the answer is the same
                telemetry.log("error", f"{name}: starting again", reason=telemetry.reason(e))
                self._stop.wait(1)

    # Messages into the database. The offsets are committed after the rows, so a crash repeats and never skips.

    def _inbox(self, db: store.Db) -> None:
        consumer = Consumer(
            self.kafka
            | {
                "group.id": "copilot",
                "enable.auto.commit": False,
                "auto.offset.reset": "earliest",
                # A topic that was not there yet is found at the next look. By default that is five minutes away.
                "topic.metadata.refresh.interval.ms": 10_000,
            }
        )
        try:
            consumer.subscribe(list(inbox.READ))
            pinged_s = 0.0
            while not self._stop.is_set():
                messages = [m for m in consumer.consume(500, timeout=0.25) if usable(m)]
                if messages:
                    with db.transaction():
                        self._keep(db, messages)
                    consumer.commit(asynchronous=False)
                if stopwatch_s() - pinged_s > PING_S:
                    pinged_s = stopwatch_s()
                    consumer.list_topics(inbox.CLOCK, timeout=5)
                    db.execute("select 1")
                    self._well("inbox")
        finally:
            consumer.close()

    def _keep(self, db: store.Db, messages: list[Message]) -> None:
        kept: dict[type, list[dict[str, Any]]] = {}
        for m in messages:
            topic, headers = m.topic() or "", dict(cast("list[tuple[str, bytes | None]]", m.headers() or []))
            try:
                found = inbox.READ[topic](m.value() or b"", (headers.get("traceparent") or b"").decode())
            except Exception as e:  # noqa: BLE001 - a message that cannot be read must not stop those behind it
                why, partition, offset = telemetry.reason(e), m.partition() or 0, m.offset() or 0
                store.reject(db, topic=topic, partition=partition, offset=offset, reason=why, value=m.value())
                self.rejected += 1
                telemetry.log("warn", "message rejected", topic=topic, offset=offset, reason=why)
                continue
            if found is not None:
                kept.setdefault(found[0], []).append(found[1])
        for kind, rows in kept.items():
            store.keep(db, kind, rows)

    # Settled events into proposals.

    def _desk(self, db: store.Db) -> None:
        while not self._stop.wait(0.25):
            for event_id in store.waiting(db):
                if stopwatch_s() >= self._not_before_s.get(event_id, 0) and not self._stop.is_set():
                    self._explain(db, event_id)
            self._well("desk")

    def _explain(self, db: store.Db, event_id: str) -> None:
        """One instance at a time, so that no model is paid twice. A dead one's lock goes with its connection."""
        lock = "hashtextextended(%s, 7460)"
        if not db.execute(f"select pg_try_advisory_lock({lock}) as mine", (event_id,)).fetchone()["mine"]:  # type: ignore[index]
            return
        try:
            notebook = store.notebook(db, event_id, self.scenario, self.ask_pulse)
            if notebook is None:
                telemetry.log("warn", "the verdicts do not match the manifest", event_id=event_id)
                self._not_before_s[event_id] = stopwatch_s() + 10
                return
            row = db.execute("select traceparent from manifests where event_id = %s", (event_id,)).fetchone()
            with telemetry.step("explain event", (row or {}).get("traceparent"), event_id=event_id) as traceparent:
                checked, writer, note = self.write(notebook)
                if store.publish(db, notebook.event, checked, writer=writer, note=note, traceparent=traceparent):
                    about = {"writer": writer, "findings": len(checked.findings), "change": checked.change is not None}
                    telemetry.log("info", "proposal written", event_id=event_id, **about, dropped=checked.dropped)
        finally:
            db.execute(f"select pg_advisory_unlock({lock})", (event_id,))

    def write(self, notebook: Notebook) -> tuple[Checked, str, str | None]:
        """What to publish, who wrote it, and why it was not Claude if it should have been."""
        if not self.claude_url:
            return self._by_the_rules(notebook, None)
        self._well("desk", busy_s=WRITER_S)
        order = {"event_id": notebook.event.event_id}
        try:
            draft = Draft.model_validate(web.ask(f"{self.claude_url}/v1/drafts", order, timeout_s=WRITER_S))
        except web.Refused as e:  # why, is in the log: a reader gets no words that came over the network
            telemetry.log("warn", "Claude gave no draft", reason=e.why)
            return self._by_the_rules(notebook, "Claude was asked and gave no draft")
        except ValidationError:
            return self._by_the_rules(notebook, "Claude was asked and its draft had the wrong form")
        except Exception as e:  # noqa: BLE001 - a stranger answers there, and the next event is waiting
            telemetry.log("warn", "the Claude writer did not answer", reason=telemetry.reason(e))
            return self._by_the_rules(notebook, "the Claude writer did not answer")
        try:
            return self.publishable(notebook, draft)
        except Exception as e:  # noqa: BLE001 - whatever is in this draft, the next one is waiting
            telemetry.log("error", "the draft could not be checked", reason=telemetry.reason(e))
            return self._by_the_rules(notebook, "Claude was asked and its draft could not be checked")

    def publishable(self, notebook: Notebook, draft: Draft) -> tuple[Checked, str, str | None]:
        """What is left of Claude's draft, and what it should not have left out."""
        checked = check(draft, notebook.ask, self.scenario.curve)
        if not checked.findings:
            telemetry.log("warn", "nothing in the draft was true", dropped=checked.dropped)
            return self._by_the_rules(notebook, "Claude was asked and none of its findings passed the checker")
        said = {f.text for f in checked.findings}
        left_out = [claim for claim in rules.essentials(notebook) if claim.text not in said]
        checked.findings = (left_out + checked.findings)[:MOST_FINDINGS]
        return checked, "claude", None

    def _by_the_rules(self, notebook: Notebook, note: str | None) -> tuple[Checked, str, str | None]:
        return check(rules.write(notebook), notebook.ask, self.scenario.curve), "rules", note

    # The outbox into Kafka. A row goes when Kafka has confirmed it; a crash in between sends the same bytes again.

    def _outbox(self, db: store.Db) -> None:
        producer = Producer(self.kafka | {"enable.idempotence": True, "compression.type": "gzip"})
        while not self._stop.wait(0.1):
            with db.transaction():
                rows = db.execute("select * from outbox order by id limit 100 for update skip locked").fetchall()
                failed: list[KafkaError] = []

                def confirm(error: KafkaError | None, _: Message, failed: list[KafkaError] = failed) -> None:
                    if error is not None:
                        failed.append(error)

                for row in rows:
                    headers = [("traceparent", row["traceparent"].encode())] if row["traceparent"] else []
                    producer.produce(
                        row["topic"], row["value"], row["key"].encode(), headers=headers, on_delivery=confirm
                    )
                if rows and (producer.flush(8) or failed):
                    raise RuntimeError(f"Kafka did not confirm: {failed[:1]}")
                db.execute("delete from outbox where id = any(%s)", ([row["id"] for row in rows],))
            self._well("outbox")


def usable(m: Message) -> bool:
    error = m.error()
    if error is None:
        return True
    if error.code() == KafkaError.UNKNOWN_TOPIC_OR_PART or not error.fatal():
        return False
    raise KafkaException(error)

"""PostgreSQL. Every function takes a connection; whoever calls decides what belongs to one transaction."""

from collections.abc import Iterable
from importlib.resources import files
from typing import Any, LiteralString

import psycopg
from ballast.copilot.v1.copilot_pb2 import Proposal
from psycopg.rows import DictRow, class_row, dict_row
from psycopg.types.json import Jsonb

from copilot.check import Checked, Claim
from copilot.clock import Anchor, wall_us
from copilot.evidence import AskPulse, Event, Manifest, Notebook, Verdict
from copilot.scenario import Scenario

type Db = psycopg.Connection[DictRow]
PROPOSALS = "copilot.proposals.v1"


def connect(dsn: str) -> Db:
    """One statement may take as long as a stuck database deserves, and no longer."""
    return psycopg.connect(
        dsn, autocommit=True, row_factory=dict_row, connect_timeout=5, options="-c statement_timeout=10000"
    )


def migrate(db: Db) -> None:
    """Applies the numbered files that this database has not seen. A second instance waits."""
    with db.transaction():
        db.execute("select pg_advisory_xact_lock(7460)")
        db.execute("create table if not exists migrations (name text primary key)")
        done = {row["name"] for row in db.execute("select name from migrations")}
        for file in sorted(files("copilot").joinpath("migrations").iterdir(), key=lambda f: f.name):
            if file.name.endswith(".sql") and file.name not in done:
                db.execute(file.read_text())
                db.execute("insert into migrations values (%s)", (file.name,))


OPEN = "not exists (select 1 from proposals p where p.event_id = %(event_id)s)"
KEEP: dict[type, LiteralString] = {
    Event: "insert into events select %(event_id)s, %(opened_at_us)s, %(closed_at_us)s, %(nadir_uhz)s, %(nadir_at_us)s,"
    " %(rocof_uhz_per_s)s where " + OPEN + " on conflict (event_id) do update set opened_at_us = excluded.opened_at_us,"
    " closed_at_us = excluded.closed_at_us, nadir_uhz = excluded.nadir_uhz, nadir_at_us = excluded.nadir_at_us,"
    " rocof_uhz_per_s = excluded.rocof_uhz_per_s",
    Verdict: "insert into verdicts select %(event_id)s, %(device_id)s, %(verdict)s, %(owed_j)s, %(evidence_j)s,"
    " %(metered_j)s, %(accepted_j)s where " + OPEN + " on conflict (event_id, device_id) do update set"
    " verdict = excluded.verdict, owed_j = excluded.owed_j, evidence_j = excluded.evidence_j,"
    " metered_j = excluded.metered_j, accepted_j = excluded.accepted_j",
    Manifest: "insert into manifests select %(event_id)s, %(deliveries)s, %(accepted_j)s, %(deliveries_sha256)s,"
    " %(traceparent)s where " + OPEN + " on conflict (event_id) do update set deliveries = excluded.deliveries,"
    " accepted_j = excluded.accepted_j, deliveries_sha256 = excluded.deliveries_sha256,"
    " traceparent = excluded.traceparent",
    Anchor: "insert into clock values (true, %(revision)s, %(wall_us)s, %(scenario_us)s, %(speed_milli)s)"
    " on conflict (only_one) do update set revision = excluded.revision, wall_us = excluded.wall_us,"
    " scenario_us = excluded.scenario_us, speed_milli = excluded.speed_milli where clock.revision < excluded.revision",
}


def keep(db: Db, kind: type, rows: Iterable[dict[str, Any]]) -> None:
    db.cursor().executemany(KEEP[kind], rows)


def reject(db: Db, *, topic: str, partition: int, offset: int, reason: str, value: bytes | None) -> None:
    db.execute(
        "insert into rejected values (%s, %s, %s, %s, %s) on conflict do nothing",
        (topic, partition, offset, reason[:500], value),
    )


def waiting(db: Db) -> list[str]:
    """Closed events with all their messages and no proposal. Whether the messages match is for the notebook to see."""
    rows = db.execute(
        "select event_id from manifests m join events using (event_id)"
        " where not exists (select 1 from proposals p where p.event_id = m.event_id)"
        " and deliveries <= (select count(*) from verdicts v where v.event_id = m.event_id) order by opened_at_us"
    )
    return [row["event_id"] for row in rows]


def settled(db: Db) -> list[dict[str, Any]]:
    """The newest events that a proposal exists for."""
    return db.execute(
        "select e.* from events e join proposals using (event_id) order by e.closed_at_us desc limit 100"
    ).fetchall()


def notebook(db: Db, event_id: str, scenario: Scenario, ask_pulse: AskPulse) -> Notebook | None:
    """None while the event, its manifest or one of its verdicts is missing, or while they contradict each other."""
    with db.transaction():
        db.execute("set transaction isolation level repeatable read")
        event = one(db, Event, "select * from events where event_id = %s", event_id)
        manifest = one(
            db,
            Manifest,
            "select deliveries, accepted_j, deliveries_sha256 from manifests where event_id = %s",
            event_id,
        )
        with db.cursor(row_factory=class_row(Verdict)) as cursor:
            verdicts = cursor.execute(
                "select device_id, verdict, owed_j, evidence_j, metered_j, accepted_j"
                " from verdicts where event_id = %s",
                (event_id,),
            ).fetchall()
    if event is None or manifest is None or not manifest.matches(verdicts):
        return None
    return Notebook(event, manifest, verdicts, scenario, ask_pulse)


def one[T](db: Db, kind: type[T], query: LiteralString, event_id: str) -> T | None:
    with db.cursor(row_factory=class_row(kind)) as cursor:
        return cursor.execute(query, (event_id,)).fetchone()


def publish(db: Db, event: Event, checked: Checked, *, writer: str, note: str | None, traceparent: str) -> bool:
    """The proposal and the message about it, together. False: another instance was first."""
    proposal_id = f"proposal-{event.event_id}"
    message = Proposal(proposal_id=proposal_id, event_id=event.event_id)
    message.meta.message_id = proposal_id
    message.meta.event_time_us = event.closed_at_us
    message.meta.produced_at.FromMicroseconds(wall_us())
    message.meta.producer = "copilot"
    for finding in checked.findings:
        fill(message.findings.add(), finding)
    if checked.change is not None and checked.rationale is not None:
        message.change.deadband_uhz = checked.change.deadband_uhz
        message.change.full_at_uhz = checked.change.full_at_uhz
        fill(message.rationale, checked.rationale)
    with db.transaction():
        first = db.execute(
            "insert into proposals values (%s, %s, %s, %s, %s, %s, %s, %s, %s) on conflict do nothing returning 1",
            (
                event.event_id,
                proposal_id,
                event.closed_at_us,
                Jsonb([f.model_dump() for f in checked.findings]),
                None if checked.change is None else Jsonb(checked.change.model_dump()),
                None if checked.rationale is None else Jsonb(checked.rationale.model_dump()),
                writer,
                note,
                len(checked.dropped),
            ),
        ).fetchone()
        if first is not None:
            send(db, PROPOSALS, proposal_id, message.SerializeToString(), traceparent)
    return first is not None


def fill(message: Any, claim: Claim) -> None:
    message.text = claim.text
    for c in claim.citations:
        message.citations.add(query_id=c.query_id, result_sha256=c.result_sha256)


def send(db: Db, topic: str, key: str, value: bytes, traceparent: str) -> None:
    db.execute(
        "insert into outbox (topic, key, value, traceparent) values (%s, %s, %s, %s)", (topic, key, value, traceparent)
    )


def proposals(db: Db) -> list[dict[str, Any]]:
    return db.execute(
        "select proposal_id, event_id, findings, change, rationale, writer, note, dropped,"
        " case when d.outcome is not null then"
        " jsonb_build_object('outcome', d.outcome, 'operator_id', d.operator_id, 'reason', d.reason) end as decision"
        " from proposals left join decisions d using (proposal_id) order by closed_at_us desc, event_id limit 100"
    ).fetchall()


def scenario_now_us(db: Db) -> int | None:
    row = db.execute("select revision, wall_us, scenario_us, speed_milli from clock").fetchone()
    return None if row is None else Anchor(**row).at(wall_us())

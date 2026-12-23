package io.vanja.ballast.dispatch

import com.google.protobuf.InvalidProtocolBufferException
import io.vanja.ballast.contracts.common.v1.Signed
import io.vanja.ballast.contracts.copilot.v1.OperatorDecision
import io.vanja.ballast.contracts.device.v1.CommandAck
import io.vanja.ballast.contracts.device.v1.DeviceState
import io.vanja.ballast.contracts.grid.v1.GridEvent
import io.vanja.ballast.contracts.market.v1.Award
import io.vanja.ballast.contracts.sim.v1.ClockAnchor
import java.sql.Connection

/**
 * What one instance does during one term. Its memory is only a copy of the database: after any failure at all the whole object
 * is thrown away, and the next term starts from what was committed.
 */
class Leader(
    private val term: Term,
    private val inputs: Inputs,
    private val relay: Relay,
    keys: Keys,
    standard: Curve,
    private val wall: WallClock,
) {
    private val arming =
        Arming(
            term.epoch,
            keys,
            standard,
            wall,
            statesCaughtUp = { inputs.caughtUp(Topic.STATES, Topic.DECISIONS) },
            acksCaughtUp = { inputs.caughtUp(Topic.ACKS) },
        )
    private val settlement =
        Settlement(keys, wall) { inputs.caughtUp(Topic.EVIDENCE, Topic.METERS, Topic.ACKS) }
    private var anchor: Anchor? = null

    fun load() =
        term.write { db ->
            inputs.resume(db)
            anchor =
                db
                    .query("select revision, wall_us, scenario_us, speed_milli from clock") {
                        Anchor(getLong(1), getLong(2), getLong(3), getLong(4))
                    }.firstOrNull()
            arming.load(db)
        }

    /** Read, decide, write, send. The first three are one transaction together with the offsets of what was read. */
    fun step() {
        val records = inputs.poll()
        term.write { db ->
            for (record in records) handle(db, record)
            inputs.save(db, records)
            anchor?.scenarioUs(wall.nowUs())?.let { now ->
                arming.tick(db, now)
                settlement.tick(db, now)
            }
        }
        if (records.isNotEmpty()) inputs.showProgress()
        relay.run()
    }

    private fun handle(
        db: Connection,
        record: Record,
    ) {
        val value = record.value() ?: return // a tombstone: compaction forgot a home, we need not
        val cause =
            record
                .headers()
                .lastHeader("traceparent")
                ?.value()
                ?.decodeToString()
                ?.takeIf(TRACEPARENT::matches) // it is stored
        try {
            when (record.topic()) {
                Topic.CLOCK -> clock(db, ClockAnchor.parseFrom(value))
                Topic.STATES -> arming.state(db, DeviceState.parseFrom(value))
                Topic.ACKS -> arming.ack(db, CommandAck.parseFrom(value)).also { settlement.news = true }
                Topic.AWARDS -> arming.award(db, Award.parseFrom(value), cause)
                Topic.DECISIONS -> arming.decision(db, OperatorDecision.parseFrom(value))
                Topic.EVENTS -> event(db, GridEvent.parseFrom(value), cause)
                Topic.EVIDENCE -> settlement.evidence(db, Signed.parseFrom(value))
                Topic.METERS -> settlement.meter(db, Signed.parseFrom(value))
            }
        } catch (_: InvalidProtocolBufferException) {
            setAside(db, record, value, "unreadable")
        } catch (e: Unusable) {
            setAside(db, record, value, e.reason)
        }
    }

    private fun event(
        db: Connection,
        event: GridEvent,
        traceparent: String?,
    ) {
        settlement.event(db, event, traceparent, anchor?.scenarioUs(wall.nowUs()) ?: event.closedAtUs)
        settlement.news = true
    }

    private fun setAside(
        db: Connection,
        record: Record,
        value: ByteArray,
        reason: String,
    ) {
        db.run(
            "insert into set_aside values (?, ?, ?, ?, ?, ?)",
            record.topic(),
            record.partition(),
            record.offset(),
            reason,
            record.key()?.filterNot(Char::isISOControl),
            value,
        )
        Telemetry.setAside(reason)
        log.say("message set aside", "topic" to record.topic(), "key" to record.key(), "reason" to reason)
    }

    private fun clock(
        db: Connection,
        news: ClockAnchor,
    ) {
        val revision = anchor?.revision
        if (revision != null && news.revision <= revision) return
        val wallUs = news.anchorWall.seconds * 1_000_000 + news.anchorWall.nanos / 1000
        anchor = Anchor(news.revision, wallUs, news.anchorScenarioUs, news.speedMilli)
        db.run("delete from clock")
        db.run(
            "insert into clock (revision, wall_us, scenario_us, speed_milli) values (?, ?, ?, ?)",
            news.revision,
            wallUs,
            news.anchorScenarioUs,
            news.speedMilli,
        )
    }

    private companion object {
        val TRACEPARENT = Regex("[0-9a-f-]{55}")
    }
}

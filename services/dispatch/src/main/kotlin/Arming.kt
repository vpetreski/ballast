package io.vanja.ballast.dispatch

import io.vanja.ballast.contracts.copilot.v1.DecisionOutcome
import io.vanja.ballast.contracts.copilot.v1.OperatorDecision
import io.vanja.ballast.contracts.device.v1.AckOutcome
import io.vanja.ballast.contracts.device.v1.CommandAck
import io.vanja.ballast.contracts.device.v1.DeviceHealth
import io.vanja.ballast.contracts.device.v1.DeviceState
import io.vanja.ballast.contracts.dispatch.v1.CommandKind
import io.vanja.ballast.contracts.dispatch.v1.command
import io.vanja.ballast.contracts.dispatch.v1.droopCurve
import io.vanja.ballast.contracts.market.v1.Award
import kotlinx.collections.immutable.toPersistentMap
import java.sql.Connection
import java.sql.ResultSet

/** From an award to armed homes and back: the [Saga], its tables, its clock and its orders. One award at a time. */
class Arming(
    private val epoch: Long,
    private val keys: Keys,
    private val standard: Curve,
    private val wall: WallClock,
    private val statesCaughtUp: () -> Boolean,
    private val acksCaughtUp: () -> Boolean,
) {
    private class Period(
        val awardId: String,
        val startUs: Long,
        val endUs: Long,
        val awardedW: Long,
        val traceparent: String?,
    )

    private class Live(
        val award: Period,
        val curve: Curve,
        /** As the database has it. */
        var saved: Saga,
    )

    private class Silence(
        val device: String,
        val rank: Rank,
        var sinceUs: Long,
        var repeats: Int = 0,
    )

    private var live: Live? = null
    private var saga: Saga? = null
    private val silent = HashMap<String, Silence>()
    private var poorSince: Pair<String, Long>? = null

    fun load(db: Connection) {
        val (award, curve, totals) =
            db
                .query(
                    "select $AWARD, nominal_uhz, deadband_uhz, full_at_uhz, target_w, ceiling_w from awards where status = 'ARMING'",
                ) {
                    Triple(period(), Curve(getLong(6), getLong(7), getLong(8)), getLong(9) to getLong(10))
                }.firstOrNull() ?: return
        val shares =
            db.query(
                "select device_id, capacity_w, epoch, version, asked_w, held_w, may_hold_w, failed from shares where award_id = ?",
                award.awardId,
            ) {
                getString(1) to
                    Share(getInt(2), Rank(getLong(3), getLong(4)), getInt(5), getInt(6), getInt(7), getBoolean(8))
            }
        val loaded = Saga(award.awardId, epoch, totals.first, totals.second, shares.toMap().toPersistentMap())
        live = Live(award, curve, loaded)
        saga = loaded
    }

    // What the topics say

    fun award(
        db: Connection,
        award: Award,
        traceparent: String?,
    ) {
        usable(award.awardedW > 0 && award.periodStartUs < award.periodEndUs, "malformed award")
        db.run(
            "insert into awards ($AWARD) values (?, ?, ?, ?, ?) on conflict do nothing",
            id(award.awardId),
            award.periodStartUs,
            award.periodEndUs,
            award.awardedW,
            traceparent,
        )
    }

    fun decision(
        db: Connection,
        decision: OperatorDecision,
    ) {
        if (decision.outcome != DecisionOutcome.DECISION_OUTCOME_APPROVED) return
        val change = decision.change
        usable(change.deadbandUhz in Curve.DEADBAND_UHZ && change.fullAtUhz in Curve.FULL_AT_UHZ, "curve out of bounds")
        db.run(
            "insert into curve_changes (proposal_id, deadband_uhz, full_at_uhz) values (?, ?, ?) on conflict do nothing",
            id(decision.proposalId),
            change.deadbandUhz,
            change.fullAtUhz,
        )
    }

    fun state(
        db: Connection,
        state: DeviceState,
    ) {
        val device = id(state.deviceId)
        val upsert =
            "insert into homes values (?, ?, ?, ?, ?, ?, ?) on conflict (device_id) do update set " +
                "district_id = excluded.district_id, rated_power_w = excluded.rated_power_w, stored_j = excluded.stored_j, " +
                "household_floor_j = excluded.household_floor_j, healthy = excluded.healthy, seen_at_us = excluded.seen_at_us " +
                "where homes.seen_at_us <= excluded.seen_at_us"
        val news =
            db.run(
                upsert,
                device,
                id(state.districtId),
                state.ratedPowerW,
                energy(state.storedJ),
                energy(state.householdFloorJ),
                state.health == DeviceHealth.DEVICE_HEALTH_OK,
                state.meta.eventTimeUs,
            )
        if (news == 0) return
        // The state also says which order the home holds: as good as an acknowledgement, should that one be lost.
        val rank = Rank(state.armedEpoch, state.armedVersion)
        val share = saga?.shares?.get(device)
        if (share?.newest == rank) {
            accepted(db, device, rank, state.meta.eventTimeUs)
        } else if (share != null && share.askedW <= share.heldW) {
            silent[device]?.repeats = 0 // it speaks again, so do not wait long before its withdrawal is repeated
        }
        if (state.health == DeviceHealth.DEVICE_HEALTH_FAULT) saga = saga?.fault(device)
    }

    fun ack(
        db: Connection,
        ack: CommandAck,
    ) {
        val device = id(ack.deviceId)
        val rank = Rank(ack.epoch, ack.version)
        val newest = saga?.shares?.get(device)?.newest == rank
        when (ack.outcome) {
            AckOutcome.ACK_OUTCOME_ACCEPTED -> {
                accepted(db, device, rank, ack.meta.eventTimeUs)
            }

            // "Stale" means the home holds this order or a newer one. No newer one exists, so it holds this one.
            AckOutcome.ACK_OUTCOME_REJECTED_STALE -> {
                if (newest) accepted(db, device, rank, ack.meta.eventTimeUs)
            }

            AckOutcome.ACK_OUTCOME_REJECTED_EXPIRED,
            AckOutcome.ACK_OUTCOME_REJECTED_SIGNATURE,
            AckOutcome.ACK_OUTCOME_REJECTED_CAPACITY,
            -> {
                if (newest) saga = saga?.fail(device)
            }

            else -> {
                throw Unusable("unknown outcome")
            }
        }
    }

    private fun accepted(
        db: Connection,
        device: String,
        rank: Rank,
        atUs: Long,
    ) {
        val sql =
            "update orders set accepted_at_us = least(accepted_at_us, ?) where device_id = ? and epoch = ? and version = ?"
        usable(db.run(sql, atUs, device, rank.epoch, rank.version) == 1, "unknown order")
        saga = saga?.answer(device, rank)
    }

    // What time says

    /** After every batch of messages, and at least a few times a second. */
    fun tick(
        db: Connection,
        scenarioUs: Long,
    ) {
        val award = live?.award
        if (award != null && scenarioUs >= award.endUs) {
            saga = saga?.end()
            save(db, scenarioUs)
            db.run("update awards set status = 'RELEASED' where award_id = ?", award.awardId)
            db.run("delete from outbox where sent_at < now() - interval '1 hour'")
            log.say("award released", "award" to award.awardId)
            live = null
            saga = null
            silent.clear()
        } else if (award != null) {
            chase(db)
            saga = saga?.balance()
            save(db, scenarioUs)
        }
        if (live == null) plan(db, scenarioUs)
        Telemetry.committedW = saga?.mayHoldW ?: 0
        Telemetry.confirmedW = saga?.heldW ?: 0
    }

    /**
     * Repeats an unanswered order after 5 and 15 seconds and withdraws it after 35. A withdrawal is repeated for as long as it takes.
     * While most homes are silent, the way to them is broken and not the homes: then nothing is withdrawn, and all are asked again.
     */
    private fun chase(db: Connection) {
        val now = wall.nowUs()
        val overdue = ArrayList<Silence>()
        for ((device, share) in saga?.shares.orEmpty()) {
            val silence = silent[device]
            if (share.answered) {
                silent.remove(device)
            } else if (silence?.rank != share.newest) {
                silent[device] = Silence(device, share.newest, now)
            } else if (now - silence.sinceUs >= PATIENCE_US shl silence.repeats) {
                overdue += silence
            }
        }
        // A home is silent only if we have read everything there is to read. Otherwise the slow one may be us.
        if (overdue.isEmpty() || !acksCaughtUp()) return
        val shares = saga?.shares.orEmpty()
        val withdrawn = shares.filterValues { it.askedW <= it.heldW }.keys
        val reachable = shares.values.count { it.answered } * 2 >= shares.size
        val (lost, waiting) = overdue.partition { reachable && it.repeats >= REPEATS && it.device !in withdrawn }
        for (silence in lost) saga = saga?.withdraw(silence.device)
        for (silence in waiting) {
            silence.sinceUs = now
            silence.repeats = minOf(silence.repeats + 1, if (silence.device in withdrawn) LONGEST_WAIT else REPEATS)
        }
        val again = waiting.map { messageId(it.device, it.rank) }.toTypedArray()
        db.run("update outbox set sent_at = null where message_id = any (?)", again)
    }

    private fun plan(
        db: Connection,
        scenarioUs: Long,
    ) {
        val waiting = "select $AWARD from awards where status = 'WAITING' order by period_start_us, award_id limit 1"
        val award = db.query(waiting) { period() }.firstOrNull() ?: return
        if (scenarioUs >= award.endUs) {
            db.run("update awards set status = 'RELEASED' where award_id = ?", award.awardId)
            log.say("award came after its period", "award" to award.awardId)
            return
        }
        if (!statesCaughtUp()) return
        val homes = candidates(db)
        if (homes.isEmpty() || (homes.values.sumOf { it.capacityW.toLong() } < award.awardedW && !waitedEnough(award))) return
        Telemetry.step("arm award", Telemetry.AWARD to award.awardId, award.traceparent) {
            val curve = curveFor(db, award)
            val planned = Saga.plan(award.awardId, award.awardedW, epoch, homes)
            db.run(
                "update awards set status = 'ARMING', nominal_uhz = ?, deadband_uhz = ?, full_at_uhz = ?, " +
                    "target_w = ?, ceiling_w = ? " +
                    "where award_id = ?",
                curve.nominalUhz,
                curve.deadbandUhz,
                curve.fullAtUhz,
                planned.targetW,
                planned.ceilingW,
                award.awardId,
            )
            live = Live(award, curve, planned.copy(shares = planned.shares.cleared()))
            saga = planned
            save(db, scenarioUs)
            log.say("award planned", "award" to award.awardId, "homes" to homes.size, "target_w" to planned.targetW)
        }
    }

    /** Healthy, and able to give full power for a quarter of an hour without touching what the household keeps. */
    private fun candidates(db: Connection): Map<String, Candidate> =
        db
            .query(
                "select device_id, rated_power_w, " +
                    "(select coalesce(max(version), 0) from orders o where o.device_id = h.device_id) " +
                    "from homes h where healthy and rated_power_w > 0 and stored_j - household_floor_j >= rated_power_w * ?",
                ENDURANCE_S,
            ) { getString(1) to Candidate(getInt(2), getLong(3)) }
            .toMap()

    /** The fleet cannot cover this award. Give late states a moment before settling for less than was sold. */
    private fun waitedEnough(award: Period): Boolean {
        val since = poorSince?.takeIf { it.first == award.awardId } ?: (award.awardId to wall.nowUs()).also { poorSince = it }
        return wall.nowUs() - since.second >= POOR_WAIT_US
    }

    /** An approved change is used once, by the next award that is planned. Of several, the newest counts and all are used up. */
    private fun curveFor(
        db: Connection,
        award: Period,
    ): Curve {
        val take = "update curve_changes set award_id = ? where award_id is null returning seq, deadband_uhz, full_at_uhz"
        val changes = db.query(take, award.awardId) { getLong(1) to Curve(standard.nominalUhz, getLong(2), getLong(3)) }
        return changes.maxByOrNull { it.first }?.second ?: standard
    }

    /** Writes the shares that changed and puts the new orders in the outbox: one transaction, both or neither. */
    private fun save(
        db: Connection,
        scenarioUs: Long,
    ) {
        val live = live ?: return
        val saga = saga ?: return
        db.batch(
            "insert into shares values (?, ?, ?, ?, ?, ?, ?, ?, ?) on conflict (award_id, device_id) do update set " +
                "epoch = excluded.epoch, version = excluded.version, asked_w = excluded.asked_w, held_w = excluded.held_w, " +
                "may_hold_w = excluded.may_hold_w, failed = excluded.failed",
            saga.shares.entries.filter { (device, share) -> live.saved.shares[device] !== share },
        ) { (device, share) ->
            arrayOf(
                live.award.awardId,
                device,
                share.capacityW,
                share.newest.epoch,
                share.newest.version,
                share.askedW,
                share.heldW,
                share.mayHoldW,
                share.failed,
            )
        }
        db.batch("insert into orders (device_id, epoch, version, award_id, watts) values (?, ?, ?, ?, ?)", saga.orders) {
            arrayOf(it.device, it.rank.epoch, it.rank.version, live.award.awardId, it.watts)
        }
        // Signing takes time, on a busy machine a lot of it. PostgreSQL ends a transaction from which it hears nothing for the
        // length of a lease, so it hears of every few orders.
        for (some in saga.orders.chunked(SIGNED_AT_ONCE)) db.outbox(some.map { sealed(it, live, scenarioUs) })
        if (saga.armed && !live.saved.armed) log.say("award armed", "award" to live.award.awardId, "confirmed_w" to saga.heldW)
        this.saga = saga.copy(orders = saga.orders.cleared())
        live.saved = saga
    }

    private fun sealed(
        order: Order,
        live: Live,
        scenarioUs: Long,
    ): Outgoing {
        val meta = metaOf(messageId(order.device, order.rank), scenarioUs, wall.nowUs())
        val command =
            command {
                this.meta = meta
                deviceId = order.device
                awardId = live.award.awardId
                kind = if (order.watts == 0) CommandKind.COMMAND_KIND_RELEASE else CommandKind.COMMAND_KIND_ARM
                epoch = order.rank.epoch
                version = order.rank.version
                validFromUs = live.award.startUs
                // A RELEASE must still be acceptable after the period: that is when most of them are sent.
                untilUs = if (order.watts == 0) live.award.endUs + RELEASE_VALID_US else live.award.endUs
                curve =
                    droopCurve {
                        nominalUhz = live.curve.nominalUhz
                        deadbandUhz = live.curve.deadbandUhz
                        fullAtUhz = live.curve.fullAtUhz
                        powerLimitW = order.watts
                    }
            }
        return outgoing(Topic.COMMANDS, order.device, meta, keys.seal(order.device, meta, command))
    }

    private fun messageId(
        device: String,
        rank: Rank,
    ) = "command-$device-${rank.epoch}-${rank.version}"

    private fun ResultSet.period() = Period(getString(1), getLong(2), getLong(3), getLong(4), getString(5))

    private companion object {
        const val AWARD = "award_id, period_start_us, period_end_us, awarded_w, traceparent"
        const val ENDURANCE_S = 900L
        const val SIGNED_AT_ONCE = 50
        const val PATIENCE_US = 5_000_000L
        const val REPEATS = 2
        const val LONGEST_WAIT = 6
        const val POOR_WAIT_US = 10_000_000L
        const val RELEASE_VALID_US = 3_600_000_000L
    }
}

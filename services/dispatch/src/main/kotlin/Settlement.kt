package io.vanja.ballast.dispatch

import io.vanja.ballast.contracts.common.v1.Signed
import io.vanja.ballast.contracts.device.v1.Evidence
import io.vanja.ballast.contracts.device.v1.MeterReading
import io.vanja.ballast.contracts.dispatch.v1.DeliveryVerdict
import io.vanja.ballast.contracts.dispatch.v1.deliveryManifest
import io.vanja.ballast.contracts.dispatch.v1.deliveryVerified
import io.vanja.ballast.contracts.grid.v1.GridEvent
import io.vanja.ballast.contracts.grid.v1.GridEventPhase
import java.sql.Connection

/** From a closed grid event to one verdict per home and one manifest. All of its state is in the database. */
class Settlement(
    private val keys: Keys,
    private val wall: WallClock,
    private val proofCaughtUp: () -> Boolean,
) {
    private class Event(
        val id: String,
        val openedUs: Long,
        val closedUs: Long,
        val heardUs: Long,
        val traceparent: String?,
    )

    /** What is known about one home that has no verdict yet. */
    private class Case(
        val device: String,
        val district: String,
        /** It had confirmed an ARM of this award when the event opened. */
        val armedW: Int?,
        /** Its newest order was never answered, or it was armed while the event ran: evidence may come, but need not. */
        val mayHaveActed: Boolean,
        /** Its meter ran through this event and another one, and that reading is already used: one proof, one verdict. */
        val provenElsewhere: Boolean,
        val evidence: Proof?,
        val meter: Proof?,
        val limitW: Int,
        val owedJ: Long,
    )

    private class Proof(
        val messageId: String,
        val joules: Long,
    )

    /** Something arrived that may complete a verdict. */
    var news = true

    /** [heardUs] is now. An event is told late when the homes were cut off, and then their proof is late too. */
    fun event(
        db: Connection,
        event: GridEvent,
        traceparent: String?,
        heardUs: Long = event.closedAtUs,
    ) {
        if (event.phase != GridEventPhase.GRID_EVENT_PHASE_CLOSED) return
        usable(event.openedAtUs in 0..<event.closedAtUs, "malformed event")
        db.run(
            "insert into events (event_id, opened_at_us, closed_at_us, heard_at_us, traceparent) values (?, ?, ?, ?, ?) " +
                "on conflict do nothing",
            id(event.eventId),
            event.openedAtUs,
            event.closedAtUs,
            maxOf(event.closedAtUs, heardUs),
            traceparent,
        )
    }

    fun evidence(
        db: Connection,
        envelope: Signed,
    ) {
        usable(keys.signed(envelope, "device:${envelope.deviceId}"), "bad signature")
        val evidence = Evidence.parseFrom(envelope.payload)
        val device = id(evidence.deviceId)
        usable(device == envelope.deviceId, "signed for another device")
        val award = id(evidence.awardId)
        val times = listOf(evidence.fromUs) + evidence.samplesList.map { it.atUs } + evidence.toUs
        usable(evidence.samplesCount > 0 && evidence.fromUs < evidence.toUs, "malformed evidence")
        usable(times.zipWithNext().all { (a, b) -> a <= b }, "malformed evidence")
        val (watts, curve) =
            db
                .query(
                    "select watts, nominal_uhz, deadband_uhz, full_at_uhz from orders join awards using (award_id) " +
                        "where device_id = ? and epoch = ? and version = ? and award_id = ? and watts > 0",
                    device,
                    evidence.epoch,
                    evidence.version,
                    award,
                ) { getInt(1) to Curve(getLong(2), getLong(3), getLong(4)) }
                .firstOrNull() ?: throw Unusable("unknown order")
        refuseLate(db, device, evidence.fromUs, evidence.toUs)
        val inserted =
            db.run(
                "insert into evidence (message_id, device_id, award_id, epoch, version, from_us, to_us, delivered_j, owed_j) " +
                    "values (?, ?, ?, ?, ?, ?, ?, ?, ?) on conflict do nothing",
                id(evidence.meta.messageId),
                device,
                award,
                evidence.epoch,
                evidence.version,
                evidence.fromUs,
                evidence.toUs,
                energy(evidence.deliveredJ),
                owedJ(curve, watts, evidence.fromUs, evidence.toUs, evidence.samplesList),
            )
        usable(inserted == 1, "duplicate")
        news = true
    }

    fun meter(
        db: Connection,
        envelope: Signed,
    ) {
        usable(keys.signed(envelope, "meter:${envelope.deviceId}"), "bad signature")
        val reading = MeterReading.parseFrom(envelope.payload)
        val device = id(reading.deviceId)
        usable(device == envelope.deviceId, "signed for another device")
        usable(reading.fromUs < reading.toUs, "malformed reading")
        refuseLate(db, device, reading.fromUs, reading.toUs)
        val inserted =
            db.run(
                "insert into meters (message_id, device_id, from_us, to_us, exported_j) values (?, ?, ?, ?, ?) on conflict do nothing",
                id(reading.meta.messageId),
                device,
                reading.fromUs,
                reading.toUs,
                energy(reading.exportedJ),
            )
        usable(inserted == 1, "duplicate")
        news = true
    }

    /** A verdict is final. Whatever comes after it is counted and changes nothing. */
    private fun refuseLate(
        db: Connection,
        device: String,
        fromUs: Long,
        toUs: Long,
    ) {
        val final =
            "select 1 from events e where opened_at_us < ? and closed_at_us > ? and " +
                "(settled or exists (select 1 from deliveries d where d.event_id = e.event_id and d.device_id = ?))"
        usable(db.query(final, toUs, fromUs, device) { true }.isEmpty(), "late")
    }

    fun tick(
        db: Connection,
        scenarioUs: Long,
    ) {
        val open =
            db
                .query(
                    "select event_id, opened_at_us, closed_at_us, heard_at_us, traceparent from events where not settled " +
                        "order by opened_at_us",
                ) {
                    Event(getString(1), getLong(2), getLong(3), getLong(4), getString(5))
                }
        val fresh = news
        news = false
        for (event in open) {
            val overdue = scenarioUs - event.heardUs >= GRACE_US && proofCaughtUp()
            if (fresh || overdue) {
                Telemetry.step("settle event", Telemetry.EVENT to event.id, event.traceparent) { settle(db, event, overdue) }
            }
        }
    }

    private fun settle(
        db: Connection,
        event: Event,
        overdue: Boolean,
    ) {
        val sold =
            "select award_id, traceparent from awards " +
                "where period_start_us <= ? and ? < period_end_us and nominal_uhz is not null"
        val (award, awarded) =
            db.query(sold, event.openedUs, event.openedUs) { getString(1) to getString(2) }.firstOrNull() ?: (null to null)
        if (award == null) {
            if (overdue) {
                db.run("update events set settled = true where event_id = ?", event.id)
                log.say("event outside any award", "event" to event.id)
            }
            return
        }
        Telemetry.alsoAbout(Telemetry.AWARD to award, awarded)
        val cases = cases(db, event, award)
        val complete = cases.filter { it.evidence != null && it.meter != null }
        val absent = (cases - complete.toSet()).filter { !it.provenElsewhere && (it.armedW != null || it.evidence != null) }
        record(db, event, award, if (overdue) complete + absent else complete)
        val nobodyLeft = cases.all { it in complete || (it.armedW == null && !it.mayHaveActed && it.evidence == null) }
        // A home whose acknowledgement or evidence we have not read yet can look as if it had nothing to do with the event.
        when {
            overdue || (nobodyLeft && proofCaughtUp()) -> close(db, event, award)
            nobodyLeft -> news = true
        }
    }

    /** Evidence counts if the home names an order at least as new as the one it had confirmed when the event opened. */
    private fun cases(
        db: Connection,
        event: Event,
        award: String,
    ): List<Case> =
        db.query(
            """
            select h.device_id, h.district_id,
                   case when held.award_id = a.award_id and held.watts > 0 then held.watts end,
                   newest.accepted_at_us is null or exists (
                       select 1 from orders o where o.award_id = a.award_id and o.device_id = a.device_id and o.watts > 0
                                                and o.accepted_at_us > ? and o.accepted_at_us < ?),
                   m.message_id is null and exists (
                       select 1 from meters used where used.device_id = a.device_id and used.event_id is not null
                                                   and used.from_us < ? and used.to_us > ?),
                   ev.message_id, ev.delivered_j, m.message_id, m.exported_j, coalesce(ev.watts, 0), coalesce(ev.owed_j, 0)
            from (select distinct award_id, device_id from orders where award_id = ?) a
            join homes h using (device_id)
            join lateral (select accepted_at_us from orders o where o.award_id = a.award_id and o.device_id = a.device_id
                          order by epoch desc, version desc limit 1) newest on true
            left join lateral (select award_id, epoch, version, watts from orders o
                               where o.device_id = a.device_id and accepted_at_us <= ?
                               order by epoch desc, version desc limit 1) held on true
            left join lateral (select e.message_id, e.delivered_j, e.owed_j, o.watts
                               from evidence e join orders o using (device_id, epoch, version)
                               where e.device_id = a.device_id and e.award_id = a.award_id and e.event_id is null
                                 and e.from_us < ? and e.to_us > ?
                                 and (held.epoch is null or (e.epoch, e.version) >= (held.epoch, held.version))
                               order by e.seq limit 1) ev on true
            left join lateral (select message_id, exported_j from meters m
                               where m.device_id = a.device_id and m.event_id is null and m.from_us < ? and m.to_us > ?
                               order by m.seq limit 1) m on true
            where not exists (select 1 from deliveries d where d.event_id = ? and d.device_id = a.device_id)
            order by h.device_id
            """,
            event.openedUs,
            event.closedUs,
            event.closedUs,
            event.openedUs,
            award,
            event.openedUs,
            event.closedUs,
            event.openedUs,
            event.closedUs,
            event.openedUs,
            event.id,
        ) {
            Case(
                device = getString(1),
                district = getString(2),
                armedW = getObject(3) as Int?,
                mayHaveActed = getBoolean(4),
                provenElsewhere = getBoolean(5),
                evidence = getString(6)?.let { Proof(it, getLong(7)) },
                meter = getString(8)?.let { Proof(it, getLong(9)) },
                limitW = getInt(10),
                owedJ = getLong(11),
            )
        }

    private fun record(
        db: Connection,
        event: Event,
        award: String,
        cases: List<Case>,
    ) {
        val judged = cases.map { it to judge(it.owedJ, it.evidence?.joules, it.meter?.joules, it.limitW) }
        db.batch("insert into deliveries values (?, ?, ?, ?, ?, ?, ?, ?)", judged) { (case, judgement) ->
            arrayOf(
                event.id,
                case.device,
                award,
                case.owedJ,
                case.evidence?.joules ?: 0L,
                case.meter?.joules ?: 0L,
                judgement.acceptedJ,
                judgement.verdict.name.removePrefix("DELIVERY_VERDICT_"),
            )
        }
        for ((table, used) in mapOf(
            "evidence" to cases.mapNotNull { it.evidence to it },
            "meters" to cases.map { it.meter to it },
        )) {
            db.batch("update $table set event_id = ? where device_id = ? and message_id = ?", used.filter { it.first != null }) {
                arrayOf(event.id, it.second.device, it.first?.messageId)
            }
        }
        db.outbox(
            judged.map { (case, judgement) ->
                val meta = metaOf("verified-${event.id}-${case.device}", event.closedUs, wall.nowUs())
                val verified =
                    deliveryVerified {
                        this.meta = meta
                        eventId = event.id
                        awardId = award
                        deviceId = case.device
                        districtId = case.district
                        fromUs = event.openedUs
                        toUs = event.closedUs
                        owedJ = case.owedJ
                        evidenceJ = case.evidence?.joules ?: 0
                        meteredJ = case.meter?.joules ?: 0
                        acceptedJ = judgement.acceptedJ
                        verdict = judgement.verdict
                    }
                outgoing(Topic.VERIFIED, case.device, meta, verified)
            },
        )
        for ((case, judgement) in judged.filter { it.second.verdict == DeliveryVerdict.DELIVERY_VERDICT_DISPUTED }) {
            log.say(
                "evidence and meter disagree",
                "event" to event.id,
                "device" to case.device,
                "evidence_j" to case.evidence?.joules,
                "metered_j" to case.meter?.joules,
                "accepted_j" to judgement.acceptedJ,
            )
        }
    }

    private fun close(
        db: Connection,
        event: Event,
        award: String,
    ) {
        val accepted =
            db
                .query("select device_id, accepted_j from deliveries where event_id = ?", event.id) { getString(1) to getLong(2) }
                .toMap()
        val held =
            "select distinct on (device_id) award_id, watts from orders where accepted_at_us <= ? and device_id in " +
                "(select device_id from orders where award_id = ?) order by device_id, epoch desc, version desc"
        val armed =
            db
                .query("select coalesce(sum(watts), 0) from ($held) held where award_id = ?", event.openedUs, award, award) {
                    getLong(1)
                }.single()
        val meta = metaOf("manifest-${event.id}", event.closedUs, wall.nowUs())
        val manifest =
            deliveryManifest {
                this.meta = meta
                eventId = event.id
                awardId = award
                deliveries = accepted.size
                acceptedJ = accepted.values.sum()
                deliveriesSha256 = manifestSha256(accepted)
                armedW = armed
            }
        db.run(
            "insert into manifests values (?, ?, ?, ?, ?)",
            event.id,
            award,
            manifest.deliveries,
            manifest.acceptedJ,
            manifest.deliveriesSha256,
        )
        db.outbox(listOf(outgoing(Topic.MANIFEST, event.id, meta, manifest)))
        db.run("update events set settled = true where event_id = ?", event.id)
        log.say(
            "event settled",
            "event" to event.id,
            "deliveries" to accepted.size,
            "accepted_j" to manifest.acceptedJ,
            "armed_w" to armed,
        )
    }

    private companion object {
        /**
         * How long after we heard of the event, in scenario time, a home may still prove what it did [chosen]. A home closes
         * its evidence only after 30 s of calm, so this must be well above that; the rest is for homes that lost their connection.
         */
        const val GRACE_US = 900_000_000L
    }
}

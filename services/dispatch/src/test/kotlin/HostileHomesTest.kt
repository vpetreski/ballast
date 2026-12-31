package io.vanja.ballast.dispatch

import com.google.protobuf.ByteString
import com.google.protobuf.MessageLite
import com.google.protobuf.kotlin.toByteString
import io.kotest.assertions.withClue
import io.kotest.core.spec.style.StringSpec
import io.kotest.matchers.collections.shouldContain
import io.kotest.matchers.collections.shouldContainAll
import io.kotest.matchers.ints.shouldBeGreaterThan
import io.kotest.matchers.longs.shouldBeGreaterThanOrEqual
import io.kotest.matchers.shouldBe
import io.vanja.ballast.contracts.common.v1.Signed
import io.vanja.ballast.contracts.device.v1.AckOutcome
import io.vanja.ballast.contracts.device.v1.DeviceHealth
import io.vanja.ballast.contracts.device.v1.commandAck
import io.vanja.ballast.contracts.device.v1.deviceState
import io.vanja.ballast.contracts.device.v1.evidence
import io.vanja.ballast.contracts.device.v1.evidenceSample
import io.vanja.ballast.contracts.device.v1.meterReading
import io.vanja.ballast.contracts.dispatch.v1.Command
import io.vanja.ballast.contracts.dispatch.v1.DeliveryManifest
import io.vanja.ballast.contracts.dispatch.v1.DeliveryVerdict
import io.vanja.ballast.contracts.dispatch.v1.DeliveryVerified
import io.vanja.ballast.contracts.grid.v1.GridEventPhase
import io.vanja.ballast.contracts.grid.v1.gridEvent
import io.vanja.ballast.contracts.market.v1.award
import io.vanja.ballast.contracts.sim.v1.clockAnchor
import io.vanja.ballast.ledger.domain.Award
import io.vanja.ballast.ledger.domain.Delivery
import io.vanja.ballast.ledger.domain.Manifest
import io.vanja.ballast.ledger.domain.Outcome
import io.vanja.ballast.ledger.domain.Payer
import io.vanja.ballast.ledger.domain.Verdict
import org.apache.kafka.clients.producer.ProducerRecord
import kotlin.random.Random

private const val ROUNDS = 30

/** Chance decides what the hostile homes send. If a verdict was still missing after this many rounds, something is wrong. */
private const val MOST_ROUNDS = 300
private const val SECOND = 1_000_000L
private const val HOUR = 3600 * SECOND
private val HONEST = listOf("honest-1", "honest-2")
private val HOSTILE = List(8) { "hostile-$it" }
private val WANTED = DeliveryVerdict.entries.filter { it.name.matches(Regex(".*(DELIVERED|SHORT|DISPUTED|ABSENT)")) }

/** Values that a field of a message can have although no sane home would send them. */
private val NUMBERS =
    listOf(
        Long.MIN_VALUE,
        Long.MIN_VALUE + 1,
        Int.MIN_VALUE.toLong(),
        -1L,
        0L,
        1L,
        Int.MAX_VALUE.toLong(),
        1L shl 50,
        Long.MAX_VALUE,
    )
private val TEXTS = listOf("", "a\u0000", "\n", "a:b", "é", "x".repeat(5000))

/** One leader in this process, on real topics and tables, among homes that sign whatever they like. */
private class Siege(
    private val dice: Random,
) : AutoCloseable {
    private val raw =
        (listOf("dispatch") + (HONEST + HOSTILE).flatMap { listOf("device:$it", "meter:$it") }).associateWith { RawKey() }
    private val keyOf = raw.mapValues { (_, key) -> Keys(raw.mapValues { it.value.publicHex }, key.seedHex) }
    private val connection = Platform.database("siege").connect()
    private val bus = Publisher(Platform.brokers)
    private val inputs = Inputs(Platform.brokers)
    private val published = ArrayList<ProducerRecord<String, ByteArray>>()
    private val leader: Leader
    private val payer = Payer()
    private val orders = HashMap<String, Command>()
    private var nowUs = 0L
    val verdicts = HashMap<String, DeliveryVerdict>()

    init {
        val term = checkNotNull(Term.begin(connection))
        val relay = Relay(connection, term, published::addAll)
        leader = Leader(term, inputs, relay, keyOf.getValue("dispatch"), STANDARD) { nowUs }
        leader.load()
        send(
            Topic.CLOCK,
            "clock" to
                clockAnchor {
                    speedMilli = 1000
                    revision = 1
                },
        )
    }

    private fun send(
        topic: String,
        vararg messages: Pair<String, MessageLite>,
    ) = bus.publish(messages.map { (key, message) -> ProducerRecord(topic, key, message.toByteArray()) })

    /** Lets the leader work until it has read everything, and hears what it says. */
    private fun work() {
        do {
            leader.step()
        } while (!inputs.caughtUp(*Topic.INPUTS.toTypedArray()))
        leader.step()
    }

    /** Usually the sane value, so that a message gets past the first check. */
    private fun odd(sane: Long) = if (dice.nextInt(8) == 0) NUMBERS.random(dice) else sane

    private fun odd(sane: String) = if (dice.nextInt(12) == 0) TEXTS.random(dice) else sane

    private fun state(
        home: String,
        hostile: Boolean,
    ) = home to
        deviceState {
            meta = metaOf("state", if (hostile) odd(nowUs) else nowUs, 0)
            deviceId = if (hostile) odd(home) else home
            districtId = if (hostile) odd("d") else "d"
            ratedPowerW = if (hostile) odd(5000).toInt() else 5000
            storedJ = if (hostile) odd(28_800_000) else 28_800_000
            householdFloorJ = if (hostile) odd(7_200_000) else 7_200_000
            health = if (hostile && dice.nextInt(10) == 0) DeviceHealth.DEVICE_HEALTH_FAULT else DeviceHealth.DEVICE_HEALTH_OK
            armedEpoch = if (hostile) odd(1) else 0
            armedVersion = if (hostile) odd(orders[home]?.version ?: 1) else 0
        }

    private fun ack(
        order: Command,
        hostile: Boolean,
    ) = order.deviceId to
        commandAck {
            meta = metaOf("ack", if (hostile) odd(nowUs) else nowUs, 0)
            deviceId = if (hostile) odd(order.deviceId) else order.deviceId
            awardId = if (hostile) odd(order.awardId) else order.awardId
            epoch = if (hostile) odd(order.epoch) else order.epoch
            version = if (hostile) odd(order.version) else order.version
            outcome =
                if (hostile && dice.nextInt(6) == 0) AckOutcome.entries.minus(AckOutcome.UNRECOGNIZED).random(dice) else ACCEPTED
        }

    private fun proof(
        home: String,
        fromUs: Long,
        hostile: Boolean,
    ): Pair<Signed, Signed> {
        val order = orders.getValue(home)
        val joules = STANDARD.watts(DIP_UHZ, order.curve.powerLimitW) * 30
        // Evidence and meter often agree, however absurd both are.
        val counted = if (hostile) odd(joules) else joules
        val window =
            if (hostile) {
                listOf(odd(fromUs), odd(fromUs + 30 * SECOND)).sorted()
            } else {
                listOf(
                    fromUs,
                    fromUs + 30 * SECOND,
                )
            }
        val evidence =
            evidence {
                meta = metaOf(if (hostile) odd("e$fromUs") else "e$fromUs", 0, 0)
                deviceId = if (hostile) odd(home) else home
                awardId = if (hostile) odd(order.awardId) else order.awardId
                epoch = if (hostile) odd(order.epoch) else order.epoch
                version = if (hostile) odd(order.version) else order.version
                this.fromUs = window[0]
                toUs = window[1]
                deliveredJ = if (hostile) odd(counted) else counted
                for (at in window) {
                    samples +=
                        evidenceSample {
                            atUs = at
                            frequencyUhz = if (hostile) odd(DIP_UHZ) else DIP_UHZ
                        }
                }
            }
        val reading =
            meterReading {
                meta = metaOf(if (hostile) odd("m$fromUs") else "m$fromUs", 0, 0)
                deviceId = if (hostile) odd(home) else home
                this.fromUs = window[0]
                toUs = window[1]
                exportedJ = if (hostile) odd(counted) else counted
            }
        return signed("device:$home", home, evidence, hostile) to signed("meter:$home", home, reading, hostile)
    }

    private fun signed(
        key: String,
        home: String,
        message: MessageLite,
        hostile: Boolean,
    ): Signed {
        val envelope =
            keyOf
                .getValue(key)
                .seal(home, metaOf("s", 0, 0), message)
                .toBuilder()
                .setKeyId(key)
        if (hostile && dice.nextInt(12) == 0) envelope.setSignature(noise(64))
        if (hostile && dice.nextInt(12) == 0) noise(40).let { envelope.setPayload(it).setSignature(keyOf.getValue(key).sign(it)) }
        return envelope.build()
    }

    private fun noise(size: Int): ByteString =
        ByteArray(size) { if (dice.nextBoolean()) -1 else dice.nextInt().toByte() }.toByteString()

    /** An award, its homes, one event and all that is said about it. */
    fun round(number: Int) {
        val awardId = "award-$number"
        val eventId = "event-$number"
        val startUs = number * HOUR
        nowUs = startUs
        send(Topic.STATES, *(HONEST.map { state(it, false) } + HOSTILE.map { state(it, true) }).toTypedArray())
        val sold =
            award {
                meta = metaOf(awardId, 0, 0)
                this.awardId = awardId
                periodStartUs = startUs
                periodEndUs = startUs + HOUR
                awardedW = 20_000
                availabilityPriceMicrosPerMwH = 12_000_000
                utilisationPriceMicrosPerMwh = 180_000_000
                currency = "ISL"
            }
        send(Topic.AWARDS, awardId to sold)
        repeat(4) {
            work()
            nowUs += 10 * SECOND
            obey()
        }
        work()

        val openedUs = nowUs + SECOND
        nowUs += 60 * SECOND
        for (home in (HONEST + HOSTILE).filter { orders[it]?.awardId == awardId }.shuffled(dice)) {
            val (evidence, meter) = proof(home, openedUs, home in HOSTILE)
            send(Topic.EVIDENCE, home to evidence)
            send(Topic.METERS, home to meter)
        }
        val closed =
            gridEvent {
                this.eventId = eventId
                phase = GridEventPhase.GRID_EVENT_PHASE_CLOSED
                openedAtUs = openedUs
                closedAtUs = openedUs + 20 * SECOND
            }
        send(Topic.EVENTS, "grid" to closed)
        work()
        nowUs += 1000 * SECOND
        work()
        pay(sold, eventId)
    }

    /** The honest homes answer every order. The others answer something. */
    private fun obey() {
        val news =
            published.filter { it.topic() == Topic.COMMANDS }.map { Command.parseFrom(Signed.parseFrom(it.value()).payload) }
        published.removeAll { it.topic() == Topic.COMMANDS }
        for (order in news) if (order.curve.powerLimitW > 0) orders[order.deviceId] = order
        send(Topic.ACKS, *news.map { ack(it, it.deviceId in HOSTILE) }.toTypedArray())
    }

    /** The real ledger reads what was published, and it must be able to pay. */
    private fun pay(
        sold: io.vanja.ballast.contracts.market.v1.Award,
        eventId: String,
    ) {
        val deliveries = published.filter { it.topic() == Topic.VERIFIED }.map { DeliveryVerified.parseFrom(it.value()) }
        val manifest = DeliveryManifest.parseFrom(published.single { it.topic() == Topic.MANIFEST }.value())
        published.removeAll { it.topic() != Topic.COMMANDS }
        payer.accept(
            deliveries.map {
                // Not read by the ledger, but by members, who refuses a negative one.
                withClue(it) { minOf(it.fromUs, it.toUs, it.evidenceJ) shouldBeGreaterThanOrEqual 0 }
                val verdict = Verdict.valueOf(it.verdict.name.removePrefix("DELIVERY_VERDICT_"))
                Delivery(it.meta.messageId, it.eventId, it.awardId, it.deviceId, it.owedJ, it.meteredJ, it.acceptedJ, verdict)
            } +
                manifest.run {
                    Manifest(
                        meta.messageId,
                        this.eventId,
                        awardId,
                        meta.eventTimeUs,
                        this.deliveries,
                        acceptedJ,
                        deliveriesSha256,
                        armedW,
                    )
                } +
                sold.run {
                    Award(
                        meta.messageId,
                        awardId,
                        periodStartUs,
                        periodEndUs,
                        awardedW,
                        availabilityPriceMicrosPerMwH,
                        utilisationPriceMicrosPerMwh,
                        currency,
                    )
                },
        )
        payer.outcome(eventId) shouldBe Outcome.Settled()
        verdicts.clear()
        deliveries.associateTo(verdicts) { it.deviceId to it.verdict }
    }

    fun setAside() = connection.query("select distinct reason from set_aside") { getString(1) }

    override fun close() {
        inputs.close()
        bus.close()
        connection.close()
    }

    private companion object {
        const val DIP_UHZ = 49_700_000L
        val ACCEPTED = AckOutcome.ACK_OUTCOME_ACCEPTED
    }
}

class HostileHomesTest :
    StringSpec({
        "whatever a home signs, dispatch goes on, and the ledger can pay the others" {
            val seed = System.nanoTime()
            Platform.freshTopics()
            Siege(Random(seed)).use { siege ->
                val seen = HashSet<DeliveryVerdict>()
                var judged = 0
                var number = 0
                while (number < ROUNDS || (number < MOST_ROUNDS && !seen.containsAll(WANTED))) {
                    number++
                    withClue("seed $seed, round $number") {
                        siege.round(number)
                        for (home in HONEST) siege.verdicts[home] shouldBe DeliveryVerdict.DELIVERY_VERDICT_DELIVERED
                    }
                    seen += siege.verdicts.filterKeys { it in HOSTILE }.values
                    judged += siege.verdicts.keys.count { it in HOSTILE }
                }
                // Not everything they sent was refused at the door.
                withClue("seed $seed, $number rounds") { seen shouldContainAll WANTED }
                judged shouldBeGreaterThan ROUNDS
                val expected =
                    listOf(
                        "malformed id",
                        "impossible energy",
                        "bad signature",
                        "unreadable",
                        "unknown order",
                    )
                for (reason in expected) siege.setAside() shouldContain reason
            }
        }
    })

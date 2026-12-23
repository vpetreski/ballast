package io.vanja.ballast.dispatch

import com.google.protobuf.MessageLite
import com.google.protobuf.timestamp
import io.kotest.core.spec.style.StringSpec
import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.longs.shouldBeLessThanOrEqual
import io.kotest.matchers.shouldBe
import io.vanja.ballast.contracts.common.v1.Signed
import io.vanja.ballast.contracts.device.v1.AckOutcome
import io.vanja.ballast.contracts.device.v1.DeviceHealth
import io.vanja.ballast.contracts.device.v1.commandAck
import io.vanja.ballast.contracts.device.v1.deviceState
import io.vanja.ballast.contracts.dispatch.v1.Command
import io.vanja.ballast.contracts.market.v1.award
import io.vanja.ballast.contracts.sim.v1.clockAnchor
import org.apache.kafka.clients.producer.ProducerRecord

private const val SOLD = 45_000L
private const val END_US = 14_400_000_000L
private val FLEET = List(10) { "home-$it" }

/** One leader in this process whose wall clock is moved by hand, and homes that answer only when the test says so. */
private class Quiet(
    database: String,
    fleet: List<String> = FLEET,
    readClock: () -> Unit = {},
) : AutoCloseable {
    private val key = RawKey()
    private val keys = Keys(mapOf("dispatch" to key.publicHex), key.seedHex)
    private val connection = Platform.database(database).connect()
    private val bus = Publisher(Platform.brokers)
    private val inputs = Inputs(Platform.brokers)
    private val leader: Leader
    private var wallUs = 0L
    private var anchors = 0L

    /** The newest order of each home. */
    val orders = HashMap<String, Command>()

    init {
        val term = checkNotNull(Term.begin(connection))
        val relay =
            Relay(connection, term) { sent ->
                for (record in sent.filter { it.topic() == Topic.COMMANDS }) {
                    val order = Command.parseFrom(Signed.parseFrom(record.value()).payload)
                    orders.merge(order.deviceId, order) { a, b -> if (rank(a) > rank(b)) a else b }
                }
            }
        leader = Leader(term, inputs, relay, keys, STANDARD) { wallUs.also { readClock() } }
        leader.load()
        anchor(0, 1000)
        send(Topic.STATES, fleet.map { it to state(it) })
        val sold =
            award {
                meta = metaOf("award", 0, 0)
                awardId = "award"
                periodEndUs = END_US
                awardedW = SOLD
            }
        send(Topic.AWARDS, listOf("award" to sold))
        after(0)
    }

    private fun rank(order: Command) = Rank(order.epoch, order.version)

    private fun send(
        topic: String,
        messages: List<Pair<String, MessageLite>>,
    ) = bus.publish(messages.map { (key, message) -> ProducerRecord(topic, key, message.toByteArray()) })

    /** From now on it is this moment on the island, and time runs at this speed. */
    fun anchor(
        atUs: Long,
        speed: Long,
    ) {
        val news =
            clockAnchor {
                anchorWall =
                    timestamp {
                        seconds = wallUs / 1_000_000
                        nanos = (wallUs % 1_000_000).toInt() * 1000
                    }
                anchorScenarioUs = atUs
                speedMilli = speed
                revision = ++anchors
            }
        send(Topic.CLOCK, listOf("clock" to news))
    }

    private fun state(home: String) =
        deviceState {
            meta = metaOf("state", wallUs, 0)
            deviceId = home
            districtId = "d"
            ratedPowerW = 5000
            storedJ = 28_800_000
            householdFloorJ = 7_200_000
            health = DeviceHealth.DEVICE_HEALTH_OK
        }

    /** Lets a second pass at a time, and the leader read all there is in each. */
    fun after(seconds: Int) {
        repeat(seconds + 1) { second ->
            if (second > 0) wallUs += 1_000_000
            do leader.step() while (!inputs.caughtUp(*Topic.INPUTS.toTypedArray()))
            leader.step()
            committed() shouldBeLessThanOrEqual SOLD + SOLD / 20
        }
    }

    fun answer(
        homes: Collection<String>,
        outcome: AckOutcome = AckOutcome.ACK_OUTCOME_ACCEPTED,
    ) {
        val acks =
            homes.map { home ->
                val order = orders.getValue(home)
                home to
                    commandAck {
                        meta = metaOf("ack", 0, 0)
                        deviceId = home
                        awardId = order.awardId
                        epoch = order.epoch
                        version = order.version
                        this.outcome = outcome
                    }
            }
        send(Topic.ACKS, acks)
        after(1)
    }

    private fun sum(column: String) = connection.query("select sum($column) from shares") { getLong(1) }.single()

    fun confirmed() = sum("held_w")

    private fun committed() = sum("may_hold_w")

    fun asked(home: String) = orders.getValue(home).curve.powerLimitW

    override fun close() {
        inputs.close()
        bus.close()
        connection.close()
    }
}

class SilenceTest :
    StringSpec({
        beforeEach { Platform.freshTopics() }

        "while nobody answers, the way to the homes is broken: nobody is given up, and all are armed when it is back" {
            Quiet("cut").use { island ->
                island.after(120)
                FLEET.filter { island.asked(it) == 0 }.shouldBeEmpty()
                island.answer(FLEET)
                island.confirmed() shouldBe SOLD
            }
        }

        "a home that was silent is asked again in the same award once it answers, and one that refused is not" {
            Quiet("late").use { island ->
                val (refuses, silent) = FLEET
                island.answer(FLEET - refuses - silent)
                island.answer(listOf(refuses), AckOutcome.ACK_OUTCOME_REJECTED_CAPACITY)
                repeat(40) { island.answer(FLEET - silent) }
                island.asked(silent) shouldBe 0
                val without = island.confirmed()
                without shouldBe 8 * 5000

                repeat(3) { island.answer(FLEET) }
                island.confirmed() shouldBe SOLD
                island.asked(silent) shouldBe SOLD - without
                island.asked(refuses) shouldBe 0
            }
        }

        "an award is not released before its period is over, however far ahead the clock seems to be" {
            Quiet("ahead").use { island ->
                island.answer(FLEET)
                island.confirmed() shouldBe SOLD

                // A fast run has ended, but the anchor that says so is late.
                island.anchor(END_US - 5_000_000, 10_000)
                island.after(2)
                island.confirmed() shouldBe SOLD
                island.anchor(END_US - 4_000_000, 1000)
                island.after(2)
                island.confirmed() shouldBe SOLD

                island.after(2)
                FLEET.filter { island.asked(it) != 0 }.shouldBeEmpty()
            }
        }

        "a machine that needs longer for the orders than PostgreSQL lets a transaction sleep arms the award all the same" {
            val fleet = List(300) { "home-$it" }
            // Every order carries the time, so reading the clock slowly makes every order slow.
            Quiet("slow", fleet, readClock = { Thread.sleep(LEASE_SECONDS * 1000L / 250) }).use { island ->
                island.orders.keys shouldBe fleet.toSet()
            }
        }
    })

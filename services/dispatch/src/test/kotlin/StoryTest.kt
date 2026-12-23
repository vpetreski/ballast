package io.vanja.ballast.dispatch

import com.google.protobuf.MessageLite
import io.kotest.assertions.withClue
import io.kotest.core.spec.style.StringSpec
import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.longs.shouldBeLessThanOrEqual
import io.kotest.matchers.maps.shouldContainExactly
import io.kotest.matchers.shouldBe
import io.vanja.ballast.contracts.common.v1.Signed
import io.vanja.ballast.contracts.copilot.v1.DecisionOutcome
import io.vanja.ballast.contracts.copilot.v1.operatorDecision
import io.vanja.ballast.contracts.copilot.v1.parameterChange
import io.vanja.ballast.contracts.device.v1.AckOutcome
import io.vanja.ballast.contracts.device.v1.CommandAck
import io.vanja.ballast.contracts.device.v1.DeviceHealth
import io.vanja.ballast.contracts.device.v1.commandAck
import io.vanja.ballast.contracts.device.v1.deviceState
import io.vanja.ballast.contracts.device.v1.evidence
import io.vanja.ballast.contracts.device.v1.evidenceSample
import io.vanja.ballast.contracts.device.v1.meterReading
import io.vanja.ballast.contracts.dispatch.v1.Command
import io.vanja.ballast.contracts.dispatch.v1.CommandKind
import io.vanja.ballast.contracts.dispatch.v1.DeliveryManifest
import io.vanja.ballast.contracts.dispatch.v1.DeliveryVerdict
import io.vanja.ballast.contracts.dispatch.v1.DeliveryVerified
import io.vanja.ballast.contracts.grid.v1.GridEventPhase
import io.vanja.ballast.contracts.grid.v1.gridEvent
import io.vanja.ballast.contracts.market.v1.award
import io.vanja.ballast.contracts.sim.v1.clockAnchor
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import java.io.File
import java.net.ServerSocket
import java.net.URI
import java.nio.file.Files
import java.nio.file.Path
import kotlin.io.path.createDirectories
import kotlin.io.path.writeText
import kotlin.random.Random

private const val HOMES = 40
private const val SOLD_W = 160_000L
private const val CEILING_W = 168_000L
private const val HOUR_US = 3_600_000_000L
private const val DIP_UHZ = 49_700_000L

private val HOME = List(HOMES) { "home-%05d".format(it + 1) }
private val SILENT = HOME[0]
private val REFUSES = HOME[1]
private val BREAKS = HOME[2]
private val LIES = HOME[3]
private val WEAK = HOME[4]
private val OFFLINE = HOME[5]
private val FORGED = HOME[6]

/** The service itself, as its own process, so that it can be killed the way a machine kills it: without a word. */
private class Service(
    private val keys: Path,
    database: String,
) : AutoCloseable {
    private val port = ServerSocket(0).use { it.localPort }
    private val environment =
        mapOf(
            "KAFKA_BROKERS" to Platform.brokers,
            "DISPATCH_DB_URL" to Platform.url(database),
            "DISPATCH_DB_PASSWORD" to "test",
            "DISPATCH_KEYS" to keys.toString(),
            "DISPATCH_SCENARIO" to REPOSITORY.resolve("scenario/island.toml").toString(),
            "DISPATCH_PORT" to "$port",
        )
    private var process = start()

    private fun start(): Process =
        ProcessBuilder(
            "${System.getProperty("java.home")}/bin/java",
            "-Xmx160m",
            "-cp",
            System.getProperty("java.class.path"),
            "$PACKAGE.MainKt",
        ).apply { environment().putAll(environment) }
            .redirectErrorStream(true)
            .redirectOutput(ProcessBuilder.Redirect.appendTo(File("build/story.log")))
            .start()

    fun killAndRestart() {
        process.destroyForcibly().waitFor()
        process = start()
    }

    /** What a long garbage collection or a frozen virtual machine does: it stops in the middle, and later goes on. */
    fun freeze() = signal("STOP")

    fun thaw() = signal("CONT")

    private fun signal(name: String) = ProcessBuilder("kill", "-$name", "${process.pid()}").start().waitFor()

    fun get(path: String): JsonObject = Json.parseToJsonElement(URI("http://localhost:$port$path").toURL().readText()).jsonObject

    /** SIGTERM. True if it was gone within the ten seconds that the platform allows. */
    fun stop(): Boolean = process.also { it.destroy() }.waitFor(10, java.util.concurrent.TimeUnit.SECONDS)

    override fun close() {
        process.destroyForcibly().waitFor()
    }
}

/** Forty homes that obey signed orders, each with the character its name says. */
private class Island(
    private val bus: Bus,
    private val dispatchKey: Keys,
    private val keyOf: Map<String, Keys>,
    private val ceilingW: Long,
) {
    private var heldW = 0L
    private val started = WallClock.System.nowUs()
    private var jumpedUs = 0L
    private var revision = 0L
    val holds = HashMap<String, Command>()
    val commands = LinkedHashMap<Triple<String, Long, Long>, Command>()
    val verified = HashMap<String, DeliveryVerified>()
    val manifests = HashMap<String, DeliveryManifest>()

    val nowUs get() = WallClock.System.nowUs() - started + jumpedUs

    fun jumpTo(scenarioUs: Long) {
        jumpedUs += maxOf(0, scenarioUs - nowUs)
        revision += 1
        val wallUs = WallClock.System.nowUs()
        val anchor =
            clockAnchor {
                anchorWall = metaOf("", 0, wallUs).producedAt
                anchorScenarioUs = nowUs
                speedMilli = 1000
                revision = this@Island.revision
            }
        bus.send(Topic.CLOCK, "clock" to anchor)
    }

    fun report(
        devices: List<String>,
        health: DeviceHealth = DeviceHealth.DEVICE_HEALTH_OK,
    ) = bus.send(Topic.STATES, *devices.map { it to state(it, health) }.toTypedArray())

    private fun state(
        device: String,
        health: DeviceHealth,
    ) = deviceState {
        meta = metaOf("state-$device-$nowUs", nowUs, 0)
        deviceId = device
        districtId = "district-1"
        ratedPowerW = 5000
        capacityJ = 36_000_000
        storedJ = 28_800_000
        householdFloorJ = 7_200_000
        this.health = health
    }

    /** Whatever arrives is handled twice, because the network may do that too. */
    fun live() {
        val acks = ArrayList<Pair<String, CommandAck>>()
        for ((topic, bytes) in bus.poll()) {
            when (topic) {
                Topic.COMMANDS -> repeat(2) { obey(Signed.parseFrom(bytes))?.let { acks += it.deviceId to it } }
                Topic.VERIFIED -> DeliveryVerified.parseFrom(bytes).let { verified.put(it.meta.messageId, it)?.shouldBe(it) }
                Topic.MANIFEST -> DeliveryManifest.parseFrom(bytes).let { manifests.put(it.meta.messageId, it)?.shouldBe(it) }
            }
        }
        if (acks.isNotEmpty()) {
            bus.send(Topic.ACKS, *acks.toTypedArray())
        }
    }

    private fun obey(envelope: Signed): CommandAck? {
        dispatchKey.signed(envelope, "dispatch") shouldBe true
        val order = Command.parseFrom(envelope.payload)
        val rank = Rank(order.epoch, order.version)
        // An order that is repeated is the same order, to the byte.
        commands.put(Triple(order.deviceId, order.epoch, order.version), order)?.shouldBe(order)
        val held = holds[order.deviceId]?.let { Rank(it.epoch, it.version) } ?: Rank(0, 0)
        val outcome =
            when {
                rank <= held -> AckOutcome.ACK_OUTCOME_REJECTED_STALE
                order.untilUs <= nowUs -> AckOutcome.ACK_OUTCOME_REJECTED_EXPIRED
                order.deviceId == REFUSES && order.curve.powerLimitW > 0 -> AckOutcome.ACK_OUTCOME_REJECTED_CAPACITY
                else -> AckOutcome.ACK_OUTCOME_ACCEPTED
            }
        if (outcome == AckOutcome.ACK_OUTCOME_ACCEPTED) {
            heldW += order.curve.powerLimitW - (holds.put(order.deviceId, order)?.curve?.powerLimitW ?: 0)
            heldW shouldBeLessThanOrEqual ceilingW
        }
        if (order.deviceId == SILENT) return null
        return commandAck {
            meta = metaOf("ack-${order.deviceId}-${rank.epoch}-${rank.version}", nowUs, 0)
            deviceId = order.deviceId
            awardId = order.awardId
            epoch = rank.epoch
            version = rank.version
            this.outcome = outcome
        }
    }

    fun evidence(
        device: String,
        fromUs: Long,
        toUs: Long,
        percent: Int = 100,
    ): Signed {
        val order = holds.getValue(device)
        val evidence =
            evidence {
                meta = metaOf("evidence-$device-$fromUs", toUs, 0)
                deviceId = device
                awardId = order.awardId
                epoch = order.epoch
                version = order.version
                this.fromUs = fromUs
                this.toUs = toUs
                deliveredJ = joules(device, toUs - fromUs, percent)
                samples +=
                    (fromUs..toUs step 1_000_000).map { at ->
                        evidenceSample {
                            atUs = at
                            frequencyUhz = DIP_UHZ
                        }
                    }
            }
        return signedBy("device:$device", device, evidence)
    }

    fun meter(
        device: String,
        fromUs: Long,
        toUs: Long,
        percent: Int = 100,
    ): Signed {
        val reading =
            meterReading {
                meta = metaOf("meter-$device-$fromUs", toUs, 0)
                deviceId = device
                this.fromUs = fromUs
                this.toUs = toUs
                exportedJ = joules(device, toUs - fromUs, percent)
            }
        return signedBy("meter:$device", device, reading)
    }

    private fun signedBy(
        keyId: String,
        device: String,
        message: MessageLite,
    ): Signed {
        val sealed = keyOf.getValue(keyId).seal(device, metaOf("envelope", 0, 0), message)
        return sealed.toBuilder().setKeyId(keyId).build()
    }

    private fun joules(
        device: String,
        durationUs: Long,
        percent: Int,
    ) = STANDARD.watts(DIP_UHZ, holds.getValue(device).curve.powerLimitW) * durationUs / 1_000_000 * percent / 100
}

private const val PACKAGE = "io.vanja.ballast.dispatch"

/** Fresh topics, an empty database, new keys for these homes, and nobody running yet. */
private class Stage(
    val database: String,
    homes: List<String>,
    ceilingW: Long,
) : AutoCloseable {
    private val folder = Files.createTempDirectory("keys")
    private val bus: Bus
    private val services = ArrayList<Service>()
    val db: Database
    val island: Island

    init {
        Platform.freshTopics()
        db = Platform.database(database)
        val raw = (listOf("dispatch") + homes.flatMap { listOf("device:$it", "meter:$it") }).associateWith { RawKey() }
        val public = raw.mapValues { it.value.publicHex }
        val lines = public.map { (id, key) -> "$id,$key\n" }.joinToString("")
        folder
            .resolve("public")
            .createDirectories()
            .resolve("keys.csv")
            .writeText(lines)
        folder
            .resolve("dispatch")
            .createDirectories()
            .resolve("signing.key")
            .writeText(raw.getValue("dispatch").seedHex)
        bus = Bus()
        val keyOf = raw.mapValues { Keys(public, it.value.seedHex) }
        island = Island(bus, keyOf.getValue("dispatch"), keyOf, ceilingW)
    }

    fun service() = Service(folder, database).also { services += it }

    fun send(
        topic: String,
        vararg messages: Pair<String, MessageLite>,
    ) = bus.send(topic, *messages)

    fun sendRaw(
        topic: String,
        value: String,
    ) = bus.sendRaw(topic, value)

    fun until(
        what: String,
        seconds: Int = 120,
        done: () -> Boolean,
    ) {
        val end = System.nanoTime() + seconds * 1_000_000_000L
        while (!done()) {
            withClue("waited $seconds s for: $what") { (System.nanoTime() < end) shouldBe true }
            island.live()
        }
    }

    fun pass(millis: Long) {
        val end = System.nanoTime() + millis * 1_000_000
        until("time to pass") { System.nanoTime() >= end }
    }

    override fun close() {
        services.forEach(Service::close)
        bus.close()
    }
}

private fun awardOf(
    id: String,
    watts: Long,
    startUs: Long = 0,
) = id to
    award {
        meta = metaOf(id, startUs, 0)
        awardId = id
        periodStartUs = startUs
        periodEndUs = startUs + HOUR_US
        awardedW = watts
    }

private fun approved(
    id: String,
    deadband: Long,
) = id to
    operatorDecision {
        proposalId = id
        outcome = DecisionOutcome.DECISION_OUTCOME_APPROVED
        change =
            parameterChange {
                deadbandUhz = deadband
                fullAtUhz = 400_000
            }
    }

private fun Service.status(award: String) = runCatching { get("/v1/awards/$award")["status"]?.jsonPrimitive?.content }.getOrNull()

class StoryTest :
    StringSpec({
        "killed and frozen again and again, two instances lose nothing, double nothing, and pay who proved the work" {
            val dice = Random(System.nanoTime().also { println("dice: $it") })
            Stage("story", HOME, CEILING_W).use { stage ->
                val island = stage.island
                val pair = listOf(stage.service(), stage.service())

                // Arming. Whoever leads is hit once in the middle of its first orders.
                island.jumpTo(0)
                island.report(HOME)
                repeat(2) { stage.send(Topic.AWARDS, awardOf("award-1", SOLD_W)) }
                stage.sendRaw(Topic.AWARDS, "this is not an award")
                stage.until("the first order") { island.commands.isNotEmpty() }
                pair.random(dice).killAndRestart()
                stage.until("an order for everybody") { island.commands.size >= HOMES }
                island.report(listOf(BREAKS), DeviceHealth.DEVICE_HEALTH_FAULT)
                stage.send(Topic.DECISIONS, approved("p1", 20_000), approved("p2", 9_999))
                for (instance in pair.shuffled(dice)) {
                    instance.freeze() // one of the two leads, and wakes up in the belief that it still does
                    stage.pass(LEASE_SECONDS * 1000 + 3000L)
                    instance.thaw()
                }
                stage.until("the award armed, without the silent, the refusing and the broken home") {
                    pair.any { it.status("award-1") == "ARMED" }
                }
                val atWork = island.holds.filterValues { it.kind == CommandKind.COMMAND_KIND_ARM } - SILENT
                atWork.keys shouldBe HOME.toSet() - SILENT - REFUSES - BREAKS
                atWork.values.sumOf { it.curve.powerLimitW.toLong() } shouldBe SOLD_W
                island.holds.getValue(BREAKS).kind shouldBe CommandKind.COMMAND_KIND_RELEASE

                // The event, and what the homes and their meters say about it.
                val from = island.nowUs
                val to = from + 30_000_000
                val closed =
                    gridEvent {
                        eventId = "event-1"
                        phase = GridEventPhase.GRID_EVENT_PHASE_CLOSED
                        openedAtUs = from + 1_000_000
                        closedAtUs = to
                    }
                repeat(2) { stage.send(Topic.EVENTS, "grid" to closed) }
                val forged =
                    island.evidence(FORGED, from, to).toBuilder().setPayload(island.evidence(FORGED, from, to, 101).payload)
                stage.send(Topic.EVIDENCE, FORGED to forged.build())
                for (group in (atWork.keys - OFFLINE).shuffled(dice).chunked(12)) {
                    for (device in group) {
                        val percent = if (device == WEAK) 70 else 100
                        stage.send(Topic.EVIDENCE, device to island.evidence(device, from, to, percent))
                        stage.send(Topic.METERS, device to island.meter(device, from, to, if (device == LIES) 60 else percent))
                    }
                    stage.pass(dice.nextLong(0, 1500))
                    pair.random(dice).killAndRestart()
                }
                stage.until("a verdict for all who sent something") { island.verified.size == atWork.size - 1 }
                stage.pass(1000)
                island.manifests.values.shouldBeEmpty() // the silent and the offline home may still speak

                island.jumpTo(to + 900_000_000)
                stage.until("the manifest") { island.manifests.isNotEmpty() }
                for (late in listOf(OFFLINE, HOME.last())) stage.send(Topic.EVIDENCE, late to island.evidence(late, from, to))

                // The period ends. The next awards follow, and the approved change shapes exactly one of them.
                fun ordered(award: String) = island.commands.values.count { it.awardId == award } >= HOMES - 1
                stage.send(Topic.AWARDS, awardOf("award-2", SOLD_W, HOUR_US), awardOf("award-3", SOLD_W, 2 * HOUR_US))
                island.jumpTo(HOUR_US)
                stage.until("the second award") { ordered("award-2") }
                island.jumpTo(2 * HOUR_US)
                stage.until("the third award") { ordered("award-3") }
                pair.map { it.stop() } shouldBe listOf(true, true)
                stage.pass(1000)

                val arms = island.commands.values.filter { it.kind == CommandKind.COMMAND_KIND_ARM }
                arms.groupBy { it.awardId }.mapValues { (_, orders) ->
                    orders.map { it.curve.deadbandUhz }.distinct()
                } shouldContainExactly
                    mapOf("award-1" to listOf(15_000L), "award-2" to listOf(20_000L), "award-3" to listOf(15_000L))

                val verdicts = island.verified.values.associateBy { it.deviceId }
                island.verified.size shouldBe atWork.size
                verdicts.keys shouldBe atWork.keys
                val special = verdicts.filterValues { it.verdict != DeliveryVerdict.DELIVERY_VERDICT_DELIVERED }
                special.mapValues { it.value.verdict } shouldContainExactly
                    mapOf(
                        LIES to DeliveryVerdict.DELIVERY_VERDICT_DISPUTED,
                        WEAK to DeliveryVerdict.DELIVERY_VERDICT_SHORT,
                        OFFLINE to DeliveryVerdict.DELIVERY_VERDICT_ABSENT,
                    )
                for ((device, verdict) in verdicts - special.keys) withClue(device) { verdict.acceptedJ shouldBe verdict.owedJ }
                verdicts.getValue(LIES).acceptedJ shouldBe 0

                val manifest = island.manifests.values.single()
                manifest.deliveries shouldBe atWork.size
                manifest.armedW shouldBe SOLD_W
                manifest.acceptedJ shouldBe verdicts.values.sumOf { it.acceptedJ }
                manifest.deliveriesSha256 shouldBe manifestSha256(verdicts.mapValues { it.value.acceptedJ })

                stage.db.connect().use { db ->
                    val ordered =
                        db.query("select device_id, epoch, version from orders") { Triple(getString(1), getLong(2), getLong(3)) }
                    ordered.toSet() shouldBe island.commands.keys
                    val aside = db.query("select reason, count(*) from set_aside group by 1") { getString(1) to getInt(2) }
                    aside.toMap() shouldContainExactly
                        mapOf("unreadable" to 1, "bad signature" to 1, "curve out of bounds" to 1, "late" to 2)
                }
            }
        }

        "ten thousand homes" {
            val homes = List(10_000) { "calm-%05d".format(it + 1) } // none of the characters above
            Stage("ten_thousand", homes, 42_000_000).use { stage ->
                val island = stage.island
                val service = stage.service()

                fun timed(
                    what: String,
                    done: () -> Boolean,
                ) {
                    val start = System.nanoTime()
                    stage.until(what, seconds = 400, done)
                    println("ten thousand homes, $what: ${(System.nanoTime() - start) / 1_000_000} ms")
                }
                island.jumpTo(0)
                island.report(homes)
                stage.db.connect().use { db ->
                    db.autoCommit = true
                    timed("first state sent to last state stored") {
                        db.query("select count(*) from homes") { getInt(1) } == listOf(homes.size)
                    }
                }
                stage.send(Topic.AWARDS, awardOf("award-1", 40_000_000))
                timed("award to every home ordered") { island.commands.size == homes.size }
                timed("last order to award armed") { service.status("award-1") == "ARMED" }

                val from = island.nowUs
                val to = from + 60_000_000
                stage.send(Topic.EVIDENCE, *homes.map { it to island.evidence(it, from, to) }.toTypedArray())
                stage.send(Topic.METERS, *homes.map { it to island.meter(it, from, to) }.toTypedArray())
                val closed =
                    gridEvent {
                        eventId = "event-1"
                        phase = GridEventPhase.GRID_EVENT_PHASE_CLOSED
                        openedAtUs = from
                        closedAtUs = to
                    }
                stage.send(Topic.EVENTS, "grid" to closed)
                timed("evidence of a minute to the manifest") { island.manifests.isNotEmpty() }
                island.manifests.values
                    .single()
                    .deliveries shouldBe homes.size
                stage.until("every verdict") { island.verified.size == homes.size }
            }
        }
    })

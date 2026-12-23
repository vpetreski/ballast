package io.vanja.ballast.dispatch

import com.google.protobuf.MessageLite
import io.kotest.assertions.throwables.shouldThrow
import io.kotest.core.spec.style.StringSpec
import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.collections.shouldContainExactly
import io.kotest.matchers.shouldBe
import io.vanja.ballast.contracts.common.v1.Signed
import io.vanja.ballast.contracts.device.v1.evidence
import io.vanja.ballast.contracts.device.v1.evidenceSample
import io.vanja.ballast.contracts.device.v1.meterReading
import io.vanja.ballast.contracts.dispatch.v1.DeliveryManifest
import io.vanja.ballast.contracts.grid.v1.GridEventPhase
import io.vanja.ballast.contracts.grid.v1.gridEvent
import java.sql.Connection

private const val SECOND = 1_000_000L

/** 4000 W at a frequency that asks for all of it. */
private const val JOULES_IN_30_S = 120_000L

/** The awkward cases of settlement, one by one, on real tables. */
private class Desk(
    name: String,
) : AutoCloseable {
    private val raw =
        listOf("dispatch", "device:h1", "meter:h1", "device:h2", "meter:h2", "device:h3", "meter:h3").associateWith { RawKey() }
    private val public = raw.mapValues { it.value.publicHex }
    private val signers = raw.mapValues { Keys(public, it.value.seedHex) }
    val db: Connection = Platform.database(name).connect()
    var proofCaughtUp = true
    val settlement = Settlement(signers.getValue("dispatch"), { 0 }) { proofCaughtUp }

    init {
        db.run("insert into awards values ('a', 0, ?, 12000, 'ARMING', 50000000, 15000, 500000, 12000, 12600)", 3600 * SECOND)
        for (home in listOf("h1", "h2", "h3")) db.run("insert into homes values (?, 'd', 5000, 1, 0, true, 0)", home)
    }

    fun order(
        home: String,
        version: Long,
        watts: Int,
        acceptedAtS: Long?,
    ) = db.run("insert into orders values (?, 1, ?, 'a', ?, ?)", home, version, watts, acceptedAtS?.times(SECOND))

    fun event(
        id: String,
        fromS: Long,
        heardAtS: Long = fromS + 30,
    ) = settlement.event(
        db,
        gridEvent {
            eventId = id
            phase = GridEventPhase.GRID_EVENT_PHASE_CLOSED
            openedAtUs = fromS * SECOND
            closedAtUs = (fromS + 30) * SECOND
        },
        null,
        heardAtS * SECOND,
    )

    fun evidence(
        home: String,
        version: Long,
        fromS: Long,
        toS: Long = fromS + 30,
    ) = settlement.evidence(
        db,
        signed(
            "device:$home",
            home,
            evidence {
                meta = metaOf("evidence-$home-$fromS", 0, 0)
                deviceId = home
                awardId = "a"
                epoch = 1
                this.version = version
                fromUs = fromS * SECOND
                toUs = toS * SECOND
                deliveredJ = JOULES_IN_30_S
                samples +=
                    evidenceSample {
                        atUs = fromS * SECOND
                        frequencyUhz = 49_000_000
                    }
            },
        ),
    )

    fun meter(
        home: String,
        fromS: Long,
    ) = settlement.meter(
        db,
        signed(
            "meter:$home",
            home,
            meterReading {
                meta = metaOf("meter-$home-$fromS", 0, 0)
                deviceId = home
                fromUs = fromS * SECOND
                toUs = (fromS + 30) * SECOND
                exportedJ = JOULES_IN_30_S
            },
        ),
    )

    private fun signed(
        keyId: String,
        home: String,
        message: MessageLite,
    ): Signed =
        signers
            .getValue(keyId)
            .seal(home, metaOf("e", 0, 0), message)
            .toBuilder()
            .setKeyId(keyId)
            .build()

    fun verdicts(event: String) =
        db.query("select device_id, verdict, accepted_j from deliveries where event_id = ? order by 1", event) {
            "${getString(1)} ${getString(2)} ${getLong(3)}"
        }

    fun manifests() = db.query("select event_id from manifests order by 1") { getString(1) }

    fun armedW() =
        db
            .query("select value from outbox where topic = '${Topic.MANIFEST}' order by id") {
                DeliveryManifest.parseFrom(getBytes(1))
            }.associate { it.eventId to it.armedW }

    override fun close() = db.close()
}

class SettlementTest :
    StringSpec({
        "a home armed while the event runs may still prove what it did, and owes nothing if it stays silent" {
            Desk("armed_late").use { desk ->
                desk.order("h1", 1, 4000, acceptedAtS = 0)
                desk.order("h2", 1, 4000, acceptedAtS = 110)
                desk.order("h3", 1, 4000, acceptedAtS = 110)
                desk.event("e", 100)
                desk.evidence("h1", 1, 100)
                desk.meter("h1", 100)
                desk.settlement.tick(desk.db, 131 * SECOND)
                desk.verdicts("e") shouldContainExactly listOf("h1 DELIVERED 120000")
                desk.manifests().shouldBeEmpty()

                desk.evidence("h2", 1, 100)
                desk.meter("h2", 100)
                desk.settlement.tick(desk.db, 1031 * SECOND)
                desk.verdicts("e") shouldContainExactly listOf("h1 DELIVERED 120000", "h2 DELIVERED 120000")
                desk.manifests() shouldContainExactly listOf("e")
            }
        }

        "a home that was released before the event, or armed after it, is not waited for" {
            Desk("not_armed").use { desk ->
                desk.order("h1", 1, 4000, acceptedAtS = 0)
                desk.order("h2", 1, 4000, acceptedAtS = 0)
                desk.order("h2", 2, 0, acceptedAtS = 50)
                desk.order("h3", 1, 4000, acceptedAtS = 200)
                desk.event("e", 100)
                desk.evidence("h1", 1, 100)
                desk.meter("h1", 100)
                desk.settlement.tick(desk.db, 300 * SECOND)
                desk.verdicts("e") shouldContainExactly listOf("h1 DELIVERED 120000")
                desk.manifests() shouldContainExactly listOf("e")
            }
        }

        "evidence that names an order the home had already replaced proves nothing" {
            Desk("older_order").use { desk ->
                desk.order("h1", 1, 1000, acceptedAtS = 0)
                desk.order("h1", 2, 4000, acceptedAtS = 50)
                desk.event("e", 100)
                desk.evidence("h1", 1, 100)
                desk.meter("h1", 100)
                desk.settlement.tick(desk.db, 1031 * SECOND)
                desk.verdicts("e") shouldContainExactly listOf("h1 ABSENT 0")
            }
        }

        "an event we hear of an hour later leaves the homes as much time to prove it as any other" {
            Desk("late_event").use { desk ->
                for (home in listOf("h1", "h2", "h3")) desk.order(home, 1, 4000, acceptedAtS = 0)
                desk.evidence("h1", 1, 100)
                desk.meter("h1", 100)
                desk.event("e", 100, heardAtS = 3700)
                desk.settlement.tick(desk.db, 3700 * SECOND)
                desk.verdicts("e") shouldContainExactly listOf("h1 DELIVERED 120000")

                desk.evidence("h2", 1, 100)
                desk.meter("h2", 100)
                desk.settlement.tick(desk.db, 4599 * SECOND)
                desk.manifests().shouldBeEmpty()
                desk.settlement.tick(desk.db, 4600 * SECOND)
                desk.verdicts("e") shouldContainExactly listOf("h1 DELIVERED 120000", "h2 DELIVERED 120000", "h3 ABSENT 0")
                desk.manifests() shouldContainExactly listOf("e")
            }
        }

        "the same proof is never paid for two events" {
            Desk("two_events").use { desk ->
                desk.order("h1", 1, 4000, acceptedAtS = 0)
                desk.event("e1", 100)
                desk.event("e2", 120)
                desk.evidence("h1", 1, 110)
                desk.meter("h1", 110)
                desk.settlement.tick(desk.db, 1200 * SECOND)
                // Its meter ran once through both, so there is no second proof to miss, and no verdict either.
                desk.verdicts("e1") + desk.verdicts("e2") shouldContainExactly listOf("h1 DELIVERED 120000")
                desk.manifests() shouldContainExactly listOf("e1", "e2")
            }
        }

        "evidence that claims to cover two events excuses nobody whose meter counted them apart" {
            Desk("claims_both").use { desk ->
                desk.order("h1", 1, 4000, acceptedAtS = 0)
                desk.event("e1", 100)
                desk.event("e2", 300)
                desk.evidence("h1", 1, 100, toS = 330)
                desk.meter("h1", 100)
                desk.meter("h1", 300)
                desk.settlement.tick(desk.db, 1300 * SECOND)
                desk.verdicts("e2") shouldContainExactly listOf("h1 ABSENT 0")
            }
        }

        "an event is not closed while a proof may still be unread" {
            Desk("unread").use { desk ->
                desk.order("h1", 1, 4000, acceptedAtS = 0)
                // Its state came first and says that it holds the order. Its acknowledgement and its evidence are not read yet.
                desk.order("h2", 1, 4000, acceptedAtS = 200)
                desk.proofCaughtUp = false
                desk.event("e", 100)
                desk.evidence("h1", 1, 100)
                desk.meter("h1", 100)
                desk.settlement.tick(desk.db, 210 * SECOND)
                desk.manifests().shouldBeEmpty()

                desk.evidence("h2", 1, 100)
                desk.meter("h2", 100)
                desk.settlement.tick(desk.db, 211 * SECOND)
                desk.proofCaughtUp = true
                desk.settlement.tick(desk.db, 212 * SECOND)
                desk.verdicts("e") shouldContainExactly listOf("h1 DELIVERED 120000", "h2 DELIVERED 120000")
                desk.manifests() shouldContainExactly listOf("e")
            }
        }

        "the manifest says what the homes had confirmed when the event opened" {
            Desk("armed").use { desk ->
                desk.order("h1", 1, 3000, acceptedAtS = 0)
                desk.order("h1", 2, 4000, acceptedAtS = 50)
                desk.order("h2", 1, 4000, acceptedAtS = 0)
                desk.order("h2", 2, 0, acceptedAtS = 250) // released between the two events
                desk.order("h3", 1, 4000, acceptedAtS = 150) // too late for the first one
                desk.event("e1", 100)
                desk.event("e2", 300)
                desk.settlement.tick(desk.db, 1300 * SECOND)
                desk.armedW() shouldBe mapOf("e1" to 8000L, "e2" to 8000L)
            }
        }

        "twice is counted once, and late is late" {
            Desk("twice").use { desk ->
                desk.order("h1", 1, 4000, acceptedAtS = 0)
                desk.evidence("h1", 1, 100)
                shouldThrow<Unusable> { desk.evidence("h1", 1, 100) }.reason shouldBe "duplicate"
                shouldThrow<Unusable> { desk.evidence("h1", 9, 100) }.reason shouldBe "unknown order"
                desk.meter("h1", 100)
                desk.event("e", 100)
                desk.settlement.tick(desk.db, 131 * SECOND)
                shouldThrow<Unusable> { desk.evidence("h1", 1, 100) }.reason shouldBe "late"
                shouldThrow<Unusable> { desk.meter("h1", 100) }.reason shouldBe "late"
                desk.verdicts("e") shouldContainExactly listOf("h1 DELIVERED 120000")
            }
        }
    })

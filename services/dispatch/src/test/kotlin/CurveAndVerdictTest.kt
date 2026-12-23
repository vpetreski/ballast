package io.vanja.ballast.dispatch

import io.kotest.assertions.throwables.shouldThrow
import io.kotest.core.spec.style.StringSpec
import io.kotest.matchers.longs.shouldBeInRange
import io.kotest.matchers.shouldBe
import io.kotest.property.Arb
import io.kotest.property.arbitrary.int
import io.kotest.property.arbitrary.list
import io.kotest.property.arbitrary.long
import io.kotest.property.checkAll
import io.vanja.ballast.contracts.device.v1.evidenceSample
import io.vanja.ballast.contracts.dispatch.v1.DeliveryVerdict
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.long
import java.nio.file.Path
import kotlin.io.path.readText

val REPOSITORY: Path = Path.of("../..")
val STANDARD = Curve(50_000_000, 15_000, 500_000)

private fun vector(name: String) =
    Json.parseToJsonElement(REPOSITORY.resolve("conformance/vectors/$name.json").readText()).jsonObject

private fun JsonObject.long(key: String) = getValue(key).jsonPrimitive.long

class CurveAndVerdictTest :
    StringSpec({
        "the scenario file gives the standard curve" {
            Curve.of(REPOSITORY.resolve("scenario/island.toml")) shouldBe STANDARD
        }

        "the curve agrees with the shared vectors" {
            val droop = vector("droop")
            val curve = Curve(droop.long("nominal_uhz"), droop.long("deadband_uhz"), droop.long("full_at_uhz"))
            for (case in droop.getValue("cases").jsonArray.map { it.jsonObject }) {
                curve.watts(case.long("frequency_uhz"), droop.long("power_limit_w").toInt()) shouldBe case.long("power_w")
            }
        }

        "the manifest hash agrees with the shared vector" {
            val manifest = vector("manifest")
            val accepted = manifest.getValue("accepted_j").jsonObject.mapValues { it.value.jsonPrimitive.long }
            manifestSha256(accepted) shouldBe manifest.getValue("sha256").jsonPrimitive.content
        }

        "one sample a second is enough to know what a real trip asked for" {
            val trace =
                vector("trip").getValue("B").jsonObject.getValue("trace").jsonArray.map { row ->
                    row.jsonArray.map {
                        it.jsonPrimitive.content
                            .toBigDecimal()
                            .movePointRight(6)
                            .toLong()
                    }
                }
            val every100ms = trace.sumOf { (_, uhz) -> STANDARD.watts(uhz, 4000) / 10 }
            val samples =
                trace.filterIndexed { n, _ -> n % 10 == 9 }.map { (at, uhz) ->
                    evidenceSample {
                        atUs = at
                        frequencyUhz = uhz
                    }
                }
            val owed = owedJ(STANDARD, 4000, 0, trace.last()[0], samples)
            owed shouldBeInRange every100ms * 99 / 100..every100ms * 101 / 100
        }

        "one to ten samples a second, at any moments, owe the same: time counts, not the number of samples" {
            // From 49.9 to 49.6 Hz and back in a minute: one straight fall, one straight rise, inside the curve's straight part.
            fun uhz(atUs: Long) = 49_900_000 - 300_000 * minOf(atUs, 60_000_000 - atUs) / 30_000_000
            val exact = (STANDARD.watts(49_900_000, 4000) + STANDARD.watts(49_600_000, 4000)) * 30
            checkAll(Arb.list(Arb.long(100_000L..1_000_000L), 600..600)) { gaps ->
                val moments = gaps.runningReduce(Long::plus).takeWhile { it < 60_000_000 }
                val samples =
                    moments.map { at ->
                        evidenceSample {
                            atUs = at
                            frequencyUhz = uhz(at)
                        }
                    }
                owedJ(STANDARD, 4000, 0, 60_000_000, samples) shouldBeInRange exact * 99 / 100..exact * 101 / 100
            }
        }

        "a home that sums whole watts agrees with a meter that counts exactly, and one that claims half as much again does not" {
            judge(114_346, 114_671, 114_712, 4000) shouldBe Judgement(DeliveryVerdict.DELIVERY_VERDICT_DELIVERED, 114_671)
            judge(114_346, 114_671 * 3 / 2, 114_712, 4000) shouldBe Judgement(DeliveryVerdict.DELIVERY_VERDICT_DISPUTED, 0)
        }

        "a constant frequency owes power times time" {
            checkAll(Arb.long(49_000_000L..50_000_000L), Arb.int(1..5000), Arb.long(1L..600L)) { uhz, limitW, seconds ->
                val sample =
                    evidenceSample {
                        atUs = 0
                        frequencyUhz = uhz
                    }
                owedJ(STANDARD, limitW, 0, seconds * 1_000_000, listOf(sample)) shouldBe STANDARD.watts(uhz, limitW) * seconds
            }
        }

        "a window too long to be true is refused, and the longest that fits is not" {
            val still = listOf(evidenceSample { frequencyUhz = 49_000_000 })
            shouldThrow<Unusable> { owedJ(STANDARD, 4000, Long.MIN_VALUE, Long.MAX_VALUE, still) }.reason shouldBe
                "impossible window"
            shouldThrow<Unusable> { owedJ(STANDARD, 4000, 0, Long.MAX_VALUE / 8000 + 1, still) }
            owedJ(STANDARD, 4000, 0, Long.MAX_VALUE / 8000, still) shouldBe Long.MAX_VALUE / 2_000_000
        }

        "verdicts" {
            fun verdict(
                evidenceJ: Long?,
                meteredJ: Long?,
            ) = judge(100_000, evidenceJ, meteredJ, 4000)
            verdict(100_000, 100_000) shouldBe Judgement(DeliveryVerdict.DELIVERY_VERDICT_DELIVERED, 100_000)
            verdict(99_000, 100_500) shouldBe Judgement(DeliveryVerdict.DELIVERY_VERDICT_DELIVERED, 99_000)
            verdict(95_000, 95_000) shouldBe Judgement(DeliveryVerdict.DELIVERY_VERDICT_DELIVERED, 95_000)
            verdict(94_999, 94_999) shouldBe Judgement(DeliveryVerdict.DELIVERY_VERDICT_SHORT, 94_999)
            verdict(100_000, 60_000) shouldBe Judgement(DeliveryVerdict.DELIVERY_VERDICT_DISPUTED, 0)
            verdict(null, null) shouldBe Judgement(DeliveryVerdict.DELIVERY_VERDICT_ABSENT, 0)
            verdict(100_000, null) shouldBe Judgement(DeliveryVerdict.DELIVERY_VERDICT_ABSENT, 0)
            verdict(200_000, 200_000) shouldBe Judgement(DeliveryVerdict.DELIVERY_VERDICT_DELIVERED, 105_000)
        }

        "nobody is ever paid more than either the evidence or the meter says, nor much more than was owed" {
            checkAll(Arb.long(0L..10_000_000L), Arb.long(-1000L..10_000_000L), Arb.long(0L..10_000_000L)) {
                owed,
                evidence,
                metered,
                ->
                val paid = judge(owed, evidence, metered, 4000).acceptedJ
                paid shouldBeInRange 0..maxOf(0, minOf(evidence, metered, owed + maxOf(owed / 20, 2000)))
            }
        }
    })

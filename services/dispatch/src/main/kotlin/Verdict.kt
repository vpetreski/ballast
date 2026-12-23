package io.vanja.ballast.dispatch

import io.vanja.ballast.contracts.device.v1.EvidenceSample
import io.vanja.ballast.contracts.dispatch.v1.DeliveryVerdict
import java.security.MessageDigest

data class Judgement(
    val verdict: DeliveryVerdict,
    /** The energy that is paid. */
    val acceptedJ: Long,
)

/** How far a home may fall short of its curve, and how far its evidence may stray from its meter, in percent [chosen]. */
private const val DELIVERY_PERCENT = 5
private const val AGREEMENT_PERCENT = 2

/** Never less than half a second at full power: evidence may have only one sample a second, and nobody can know better than that. */
private fun allowanceJ(
    joules: Long,
    percent: Int,
    limitW: Int,
) = maxOf(joules * percent / 100, limitW / 2L)

/**
 * The energy the curve asked for at the frequencies the home itself recorded. Samples come at irregular moments, so this
 * integrates over time: trapezoids between samples, and the first and last value held out to the ends of the window.
 * The samples lie inside the window and in order.
 */
fun owedJ(
    curve: Curve,
    limitW: Int,
    fromUs: Long,
    toUs: Long,
    samples: List<EvidenceSample>,
): Long {
    try {
        Math.multiplyExact(2L * limitW, Math.subtractExact(toUs, fromUs)) // the most it can add up to
    } catch (_: ArithmeticException) {
        throw Unusable("impossible window")
    }
    var wattMicros = 0L
    var at = fromUs
    var watts = curve.watts(samples.first().frequencyUhz, limitW)
    for (sample in samples) {
        val next = curve.watts(sample.frequencyUhz, limitW)
        wattMicros += (watts + next) * (sample.atUs - at)
        at = sample.atUs
        watts = next
    }
    wattMicros += 2 * watts * (toUs - at)
    return wattMicros / 2_000_000
}

/**
 * One home's evidence against its independent meter. Null means that nothing arrived in time. Without both there is no proof,
 * so nothing is paid, but a home whose meter is silent is not called a liar.
 */
fun judge(
    owedJ: Long,
    evidenceJ: Long?,
    meteredJ: Long?,
    limitW: Int,
): Judgement {
    if (evidenceJ == null || meteredJ == null) return Judgement(DeliveryVerdict.DELIVERY_VERDICT_ABSENT, 0)
    if (Math.abs(evidenceJ - meteredJ) > allowanceJ(meteredJ, AGREEMENT_PERCENT, limitW)) {
        return Judgement(DeliveryVerdict.DELIVERY_VERDICT_DISPUTED, 0)
    }
    val proven = minOf(evidenceJ, meteredJ).coerceAtLeast(0)
    val allowance = allowanceJ(owedJ, DELIVERY_PERCENT, limitW)
    if (proven + allowance < owedJ) return Judgement(DeliveryVerdict.DELIVERY_VERDICT_SHORT, proven)
    return Judgement(DeliveryVerdict.DELIVERY_VERDICT_DELIVERED, minOf(proven, owedJ + allowance))
}

/** SHA-256 over the sorted lines "device:joules", as in conformance/vectors/manifest.json. */
fun manifestSha256(acceptedJ: Map<String, Long>): String {
    val lines = acceptedJ.map { (device, joules) -> "$device:$joules\n" }.sorted().joinToString("")
    return MessageDigest.getInstance("SHA-256").digest(lines.toByteArray()).toHexString()
}

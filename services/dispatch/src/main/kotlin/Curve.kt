package io.vanja.ballast.dispatch

import java.math.BigDecimal
import java.nio.file.Path
import kotlin.io.path.readLines

/** What an armed battery owes at each frequency: nothing inside the deadband, then a straight line down to full power. */
data class Curve(
    val nominalUhz: Long,
    val deadbandUhz: Long,
    val fullAtUhz: Long,
) {
    init {
        require(deadbandUhz in 0..<fullAtUhz) { "deadband $deadbandUhz must be below full response at $fullAtUhz" }
    }

    /** Whole watts, rounded down, as in conformance/vectors/droop.json. */
    fun watts(
        frequencyUhz: Long,
        limitW: Int,
    ): Long {
        val below = (nominalUhz - deadbandUhz - frequencyUhz).coerceIn(0, fullAtUhz - deadbandUhz)
        return limitW * below / (fullAtUhz - deadbandUhz)
    }

    companion object {
        /** An operator may move the curve only inside these bounds, whatever was proposed and approved. */
        val DEADBAND_UHZ = 10_000L..50_000L
        val FULL_AT_UHZ = 200_000L..800_000L

        /** The curve of scenario/island.toml. The file is flat enough that a TOML library would be the larger half of this. */
        fun of(scenario: Path): Curve {
            var section = ""
            val uhz = HashMap<String, Long>()
            for (line in scenario.readLines().map { it.substringBefore('#').trim() }) {
                if (line.startsWith("[")) section = line.trim('[', ']')
                val (key, value) = line.split('=', limit = 2).map(String::trim).takeIf { it.size == 2 } ?: continue
                if (key.endsWith("_hz")) value.toBigDecimalOrNull()?.let { uhz["$section.$key"] = it.toMicros() }
            }
            return Curve(uhz.getValue("grid.nominal_hz"), uhz.getValue("droop.deadband_hz"), uhz.getValue("droop.full_at_hz"))
        }

        private fun BigDecimal.toMicros() = movePointRight(6).longValueExact()
    }
}

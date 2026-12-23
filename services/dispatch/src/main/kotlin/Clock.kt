package io.vanja.ballast.dispatch

import java.time.Instant
import java.time.temporal.ChronoUnit

/** The only place in this service that reads a clock. Leases are not here: they use the database's own clock. */
fun interface WallClock {
    fun nowUs(): Long

    companion object {
        val System = WallClock { ChronoUnit.MICROS.between(Instant.EPOCH, Instant.now()) }
    }
}

/** What sim.clock.v1 says: business rules use the scenario time that follows from it, and only that. */
data class Anchor(
    val revision: Long,
    val wallUs: Long,
    val scenarioUs: Long,
    val speedMilli: Long,
) {
    /**
     * The time that has certainly come. A fast run may have ended already, and the anchor that says so may be late. What is
     * released or ruled too early cannot be taken back, so until that anchor is here only real time counts.
     */
    fun scenarioUs(nowUs: Long): Long = scenarioUs + (nowUs - wallUs) * minOf(speedMilli, REAL_TIME) / 1000

    private companion object {
        const val REAL_TIME = 1000L
    }
}

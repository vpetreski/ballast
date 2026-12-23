package io.vanja.ballast.dispatch

import kotlinx.collections.immutable.PersistentList
import kotlinx.collections.immutable.PersistentMap
import kotlinx.collections.immutable.persistentListOf
import kotlinx.collections.immutable.toPersistentMap

/** Leadership term, then order within the term. A home obeys the highest rank it has ever accepted. */
data class Rank(
    val epoch: Long,
    val version: Long,
) : Comparable<Rank> {
    override fun compareTo(other: Rank) = compareValuesBy(this, other, Rank::epoch, Rank::version)
}

/** Zero watts is a RELEASE, anything else an ARM. */
data class Order(
    val device: String,
    val rank: Rank,
    val watts: Int,
)

/** A home that could take part, as the allocation snapshot saw it. */
data class Candidate(
    val capacityW: Int,
    val lastVersion: Long,
)

/** One home's part of the award. */
data class Share(
    val capacityW: Int,
    /** The newest order, and the watts it asks for. */
    val newest: Rank,
    val askedW: Int = 0,
    /** What the home has confirmed. */
    val heldW: Int = 0,
    /** The most the home could be holding, whatever was lost on the way. This is what counts as committed. */
    val mayHoldW: Int = 0,
    /** It refused or broke: it is never asked for more. */
    val failed: Boolean = false,
) {
    val answered get() = askedW == heldW && mayHoldW == heldW
    val headroomW get() = if (answered && !failed) capacityW - askedW else 0
}

/**
 * One award on its way to the homes: a pure state machine. It reads no clock and sends nothing; the orders it wants sent
 * wait in [orders]. [answer], [withdraw], [fail], [fault], [grant] and [end] are the actions of the same names in
 * spec/Dispatch.tla, and SagaTest walks this class along paths exported from that model.
 *
 * Two numbers rule it. [targetW] is what was sold. [ceilingW] is the most that may be out there if every order whose fate is
 * unknown was accepted after all. The room between them is what lets a silent home's share move at once; once it is used up,
 * a share moves only when the silent home's order is known to be dead.
 */
data class Saga(
    val awardId: String,
    val epoch: Long,
    val targetW: Long,
    val ceilingW: Long,
    val shares: PersistentMap<String, Share>,
    val askedW: Long = shares.values.sumOf { it.askedW.toLong() },
    val heldW: Long = shares.values.sumOf { it.heldW.toLong() },
    val mayHoldW: Long = shares.values.sumOf { it.mayHoldW.toLong() },
    val orders: PersistentList<Order> = persistentListOf(),
) {
    val armed get() = heldW == targetW

    /** The home holds its newest order. Nothing older can take effect there any more, so its commitment is exact again. */
    fun answer(
        device: String,
        rank: Rank,
    ): Saga {
        val share = shares[device]
        if (share == null || share.newest != rank || share.answered) return this
        return with(device, share.copy(heldW = share.askedW, mayHoldW = share.askedW))
    }

    /** It stayed silent past the deadline: order it back to what it last confirmed. Once it answers that, it may be asked again. */
    fun withdraw(device: String): Saga {
        val share = shares[device]
        if (share == null || share.askedW <= share.heldW) return this
        return ask(device, share, share.heldW)
    }

    /** It refused: order it back to what it last confirmed, which may be nothing. */
    fun fail(device: String): Saga {
        val share = shares[device]
        if (share == null || share.failed || share.answered) return this
        return ask(device, share.copy(failed = true), share.heldW)
    }

    /** It says itself that it is broken: take everything back. */
    fun fault(device: String): Saga {
        val share = shares[device]
        if (share == null || (share.failed && share.askedW == 0)) return this
        val broken = share.copy(failed = true)
        return if (share.askedW == 0) with(device, broken) else ask(device, broken, 0)
    }

    /** Asks one home for more, to make up for another. */
    fun grant(
        device: String,
        extraW: Int,
    ): Saga {
        val share = shares.getValue(device)
        require(extraW in 1..share.headroomW) { "$device has room for ${share.headroomW} W, not $extraW" }
        require(askedW + extraW <= targetW) { "more than was sold" }
        require(mayHoldW + extraW <= ceilingW) { "over the ceiling" }
        return ask(device, share, share.askedW + extraW)
    }

    /** Moves whatever is not covered to the homes with the most room, as far as the ceiling allows now. */
    fun balance(): Saga {
        var missing = minOf(targetW - askedW, ceilingW - mayHoldW)
        if (missing <= 0) return this
        var saga = this
        val roomiest = compareByDescending<Map.Entry<String, Share>> { it.value.headroomW }.thenBy { it.key }
        for ((device, share) in shares.entries.filter { it.value.headroomW > 0 }.sortedWith(roomiest)) {
            val extra = minOf(missing, share.headroomW.toLong()).toInt()
            saga = saga.grant(device, extra)
            missing -= extra
            if (missing == 0L) break
        }
        return saga
    }

    /** The period is over, so every ARM has expired by itself and nothing is committed. RELEASE tells whoever listens. */
    fun end(): Saga =
        shares.entries.filter { it.value.askedW > 0 || it.value.mayHoldW > 0 }.fold(this) { saga, (device, share) ->
            val released = saga.ask(device, share, 0)
            released.with(device, released.shares.getValue(device).copy(heldW = 0, mayHoldW = 0))
        }

    private fun ask(
        device: String,
        share: Share,
        watts: Int,
    ): Saga {
        val rank = Rank(epoch, share.newest.version + 1)
        val next = share.copy(newest = rank, askedW = watts, mayHoldW = maxOf(share.mayHoldW, watts))
        return with(device, next).copy(orders = orders.adding(Order(device, rank, watts)))
    }

    private fun with(
        device: String,
        next: Share,
    ): Saga {
        val old = shares.getValue(device)
        return copy(
            shares = shares.putting(device, next),
            askedW = askedW - old.askedW + next.askedW,
            heldW = heldW - old.heldW + next.heldW,
            mayHoldW = mayHoldW - old.mayHoldW + next.mayHoldW,
        )
    }

    companion object {
        /** Up to a twentieth of the award may be out twice while the fate of silent homes is unknown [chosen]. */
        private const val MARGIN = 20

        /** The allocation snapshot: these homes, with these capacities, and no others until the award ends. */
        fun plan(
            awardId: String,
            awardedW: Long,
            epoch: Long,
            homes: Map<String, Candidate>,
        ): Saga {
            val capacity = homes.values.sumOf { it.capacityW.toLong() }
            val target = minOf(awardedW, capacity)
            val ceiling = minOf(target + target / MARGIN, capacity)
            val none = homes.mapValues { (_, home) -> Share(home.capacityW, Rank(0, home.lastVersion)) }
            var saga = Saga(awardId, epoch, target, ceiling, none.toPersistentMap())
            // Equal shares, smallest homes first: what one cannot give is spread over those that follow.
            var left = target
            var others = homes.size
            for ((device, home) in homes.entries.sortedWith(compareBy({ it.value.capacityW }, { it.key }))) {
                val watts = minOf(home.capacityW.toLong(), left / others).toInt()
                if (watts > 0) saga = saga.ask(device, saga.shares.getValue(device), watts)
                left -= watts
                others -= 1
            }
            check(left == 0L) { "$left W of $target W were not shared out" }
            return saga
        }
    }
}

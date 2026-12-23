package io.vanja.ballast.dispatch

import io.kotest.assertions.withClue
import io.kotest.core.spec.style.StringSpec
import io.kotest.matchers.collections.shouldBeEmpty
import io.kotest.matchers.ints.shouldBeLessThanOrEqual
import io.kotest.matchers.longs.shouldBeLessThanOrEqual
import io.kotest.matchers.shouldBe
import io.kotest.property.Arb
import io.kotest.property.arbitrary.int
import io.kotest.property.arbitrary.list
import io.kotest.property.arbitrary.long
import io.kotest.property.checkAll
import kotlinx.collections.immutable.persistentListOf
import kotlin.io.path.readLines
import kotlin.random.Random

private fun fleet(capacities: List<Int>) = capacities.withIndex().associate { (n, w) -> "h${n + 1}" to Candidate(w, 0) }

class SagaTest :
    StringSpec({
        "equal homes get equal shares, and together exactly what was sold" {
            val saga = Saga.plan("a", 200_000, 1, fleet(List(50) { 5000 }))
            saga.shares.values
                .map { it.askedW }
                .distinct() shouldBe listOf(4000)
            saga.orders.size shouldBe 50
        }

        "any award is shared out to the last watt, and no home is asked for more than it can give" {
            checkAll(Arb.long(1L..200_000L), Arb.list(Arb.int(1..9000), 1..40)) { sold, capacities ->
                val saga = Saga.plan("a", sold, 1, fleet(capacities))
                saga.askedW shouldBe minOf(sold, capacities.sumOf(Int::toLong))
                saga.shares.values.forEach { it.askedW shouldBeLessThanOrEqual it.capacityW }
            }
        }

        "a silent home's share moves at once while there is room under the ceiling, and waits for its release after that" {
            var saga = Saga.plan("a", 200_000, 1, fleet(List(50) { 5000 }))
            for (n in 5..50) saga = saga.answer("h$n", Rank(1, 1))
            for (n in 1..4) saga = saga.withdraw("h$n") // 16 kW lost, and only 10 kW of room
            saga = saga.balance()
            saga.mayHoldW shouldBe saga.ceilingW
            saga.askedW shouldBe 194_000
            saga = saga.answer("h1", Rank(1, 2)).answer("h2", Rank(1, 2)).balance()
            saga.askedW shouldBe 200_000
        }

        "homes that were all silent are asked again once they answer, and those that refused or broke are not" {
            val homes = (1..50).map { "h$it" }
            var saga = homes.fold(Saga.plan("a", 180_000, 1, fleet(List(50) { 5000 }))) { s, h -> s.withdraw(h) }.balance()
            saga.askedW shouldBe 0
            saga = saga.fault("h1").fail("h2") // the second refuses even its release
            saga = homes.fold(saga) { s, h -> s.answer(h, s.shares.getValue(h).newest) }.balance()
            saga.askedW shouldBe 180_000
            listOf("h1", "h2").map { saga.shares.getValue(it).askedW } shouldBe listOf(0, 0)
        }

        "a home that refuses more keeps what it had" {
            val saga =
                Saga.plan("a", 10_000, 1, fleet(List(5) { 3000 })).run {
                    shares.keys.fold(this) { s, h -> s.answer(h, Rank(1, 1)) }
                }
            val asked = saga.fault("h1").answer("h1", Rank(1, 2)).balance()
            val (device, share) = asked.shares.entries.first { !it.value.answered }
            val back = asked.fail(device).shares.getValue(device)
            back.askedW shouldBe 2000
            back.mayHoldW shouldBe share.askedW
        }

        /*
         * The paths come from TLC (spec/check.sh traces): the model took each step, wrote down its name and the books after it,
         * and the Kotlin saga has to end up with the same books, step by step.
         */
        "the saga walks every path exported from the TLA+ model" {
            var steps = 0
            var saga: Saga? = null
            var epoch = 0L
            val lines = REPOSITORY.resolve("spec/traces.txt").readLines()
            for ((number, line) in lines.withIndex()) {
                val fields = line.split(",")
                val (name, home) = fields
                val watts = fields[2].toInt()
                val lastOrder = saga?.shares?.get(home)?.newest ?: Rank(0, 0)
                when (name) {
                    "Init" -> saga = null

                    "TakeOver" -> epoch = watts.toLong().also { saga = saga?.copy(epoch = it) }

                    // The model's watts are too few for a margin of a twentieth, so its ceiling is set by hand.
                    "Plan" -> saga = Saga.plan("a", 3, epoch, fleet(listOf(2, 2, 2))).copy(ceilingW = 4)

                    "Answer" -> saga = saga?.answer(home, lastOrder)

                    "Withdraw" -> saga = saga?.withdraw(home)

                    "Fail" -> saga = saga?.fail(home)

                    "Fault" -> saga = saga?.fault(home)

                    "Grant" -> saga = saga?.grant(home, watts)

                    "End" -> saga = saga?.end()

                    "Accept", "StepDown", "PeriodEnds" -> Unit // the homes, a crash and the clock are not the saga's

                    else -> error("unknown step $name")
                }
                val books = saga?.shares ?: continue
                val model = fields.drop(3).map(String::toInt).chunked(6)
                val ours =
                    listOf("h1", "h2", "h3").map { h ->
                        books.getValue(h).run {
                            listOf(newest.epoch.toInt(), newest.version.toInt(), askedW, heldW, mayHoldW, if (failed) 1 else 0)
                        }
                    }
                withClue("line ${number + 1}: $line") { ours shouldBe model }
                steps++
            }
            steps shouldBe lines.dropWhile { !it.startsWith("Plan") }.count { it.split(",").drop(3).any { f -> f != "0" } }
        }

        /*
         * And the other way round: here the saga decides for itself, with balance(), against homes and a network that lose,
         * repeat, reorder and refuse, through several terms.
         */
        "whatever is lost, repeated, reordered or refused, the homes never hold more than the ceiling" {
            checkAll(Arb.long(), Arb.list(Arb.int(500..6000), 2..12), Arb.int(20..100)) { seed, capacities, percent ->
                val dice = Random(seed)
                val sold = capacities.sumOf(Int::toLong) * percent / 100
                val sent = ArrayList<Order>()
                val holds = capacities.indices.associate { "h${it + 1}" to Order("h${it + 1}", Rank(0, 0), 0) }.toMutableMap()
                val acks = ArrayList<Pair<String, Rank>>()
                var saga = Saga.plan("a", sold, 1, fleet(capacities))

                repeat(300) {
                    sent += saga.orders
                    saga = saga.copy(orders = persistentListOf())
                    val home = holds.keys.random(dice)
                    when (dice.nextInt(20)) {
                        in 0..8 -> {
                            sent.random(dice).let { order ->
                                val held = holds.getValue(order.device)
                                if (order.rank > held.rank) holds[order.device] = order
                                if (order.rank >= held.rank) acks += order.device to order.rank
                            }
                        }

                        in 9..16 -> {
                            acks.randomOrNull(dice)?.let { (device, rank) -> saga = saga.answer(device, rank) }
                        }

                        17 -> {
                            saga = if (dice.nextInt(4) == 0) saga.fail(home) else saga.withdraw(home)
                        }

                        18 -> {
                            if (dice.nextInt(5) == 0) saga = saga.fault(home)
                        }

                        else -> {
                            saga = saga.copy(epoch = saga.epoch + 1)
                        }
                    }
                    saga = saga.balance()

                    holds.values.sumOf { it.watts.toLong() } shouldBeLessThanOrEqual saga.ceilingW
                    saga.mayHoldW shouldBeLessThanOrEqual saga.ceilingW
                    saga.askedW shouldBeLessThanOrEqual saga.targetW
                    holds.filter { (device, order) -> order.watts > saga.shares.getValue(device).mayHoldW }.keys.shouldBeEmpty()
                    saga.shares.values.forEach { it.askedW shouldBeLessThanOrEqual it.capacityW }
                    // The totals are kept, not recomputed: they must not drift from the shares.
                    Saga("a", saga.epoch, saga.targetW, saga.ceilingW, saga.shares).run {
                        listOf(askedW, heldW, mayHoldW)
                    } shouldBe listOf(saga.askedW, saga.heldW, saga.mayHoldW)
                }

                // Once the homes answer again, the award settles: covered as far as the homes that are left allow.
                repeat(6 * capacities.size) {
                    (sent + saga.orders).groupBy { it.device }.forEach { (device, orders) ->
                        saga = saga.answer(device, orders.maxOf { it.rank })
                    }
                    sent += saga.orders
                    saga = saga.copy(orders = persistentListOf()).balance()
                }
                val open = saga.shares.values.filter { !it.failed }
                val possible =
                    saga.shares.values
                        .filter { it.failed }
                        .sumOf { it.heldW.toLong() } + open.sumOf { it.capacityW.toLong() }
                saga.heldW shouldBe minOf(saga.targetW, possible)
                saga.end().mayHoldW shouldBe 0
            }
        }
    })

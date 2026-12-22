package io.vanja.ballast.dispatch

import io.kotest.assertions.throwables.shouldThrow
import io.kotest.core.spec.style.StringSpec
import io.kotest.matchers.longs.shouldBeInRange
import io.kotest.matchers.nulls.shouldBeNull
import io.kotest.matchers.shouldBe
import java.sql.Connection
import java.sql.SQLException

private fun Connection.endLease() = transaction { run("update lease set expires_at = now()") }

private fun message(id: String) = Outgoing("topic", id, id, ByteArray(0))

class FenceTest :
    StringSpec({
        "there is one leader, and every leader has a higher epoch than the one before" {
            val database = Platform.database("one_leader")
            database.connect().use { a ->
                database.connect().use { b ->
                    Term.begin(a)?.epoch shouldBe 1
                    Term.begin(b).shouldBeNull()
                    b.endLease()
                    Term.begin(b)?.epoch shouldBe 2
                }
            }
        }

        "an old leader that wakes up can write nothing" {
            val database = Platform.database("old_leader")
            database.connect().use { a ->
                database.connect().use { b ->
                    val old = checkNotNull(Term.begin(a))
                    old.write { it.outbox(listOf(message("command-home-1-1-1"))) }
                    b.endLease()
                    val new = checkNotNull(Term.begin(b))
                    shouldThrow<LostLease> { old.write { it.outbox(listOf(message("command-home-1-1-2"))) } }
                    new.write { it.query("select message_id from outbox") { getString(1) } } shouldBe listOf("command-home-1-1-1")
                }
            }
        }

        "a relay that sleeps between reading and sending repeats old messages after newer ones, and then stops" {
            // This is the limit of the fence: PostgreSQL cannot stop a message that is already on its way to Kafka. The old
            // order does come out after the new one; it is the home that refuses it, because its rank is lower.
            val database = Platform.database("late_relay")
            val kafka = ArrayList<String>()
            database.connect().use { a ->
                database.connect().use { b ->
                    val old = checkNotNull(Term.begin(a))
                    old.write { it.outbox(listOf(message("1-1"))) }
                    val sleepy =
                        Relay(a, old) { batch ->
                            b.endLease()
                            val new = checkNotNull(Term.begin(b))
                            new.write { it.outbox(listOf(message("2-2"))) }
                            Relay(b, new) { fresh -> kafka += fresh.map { "new leader: ${it.key()}" } }.run()
                            kafka += batch.map { "old leader: ${it.key()}" }
                        }
                    shouldThrow<LostLease> { sleepy.run() }
                    kafka shouldBe listOf("new leader: 1-1", "new leader: 2-2", "old leader: 1-1")
                }
            }
        }

        "a leader paused inside a transaction does not block its successor for longer than a lease" {
            val database = Platform.database("paused_leader")
            database.connect().use { a ->
                database.connect().use { b ->
                    val old = checkNotNull(Term.begin(a))
                    b.endLease()
                    val started = System.nanoTime()
                    shouldThrow<SQLException> {
                        old.write { db ->
                            db.outbox(listOf(message("half-done")))
                            // "a" now sleeps in its transaction, holding the lease row, while "b" waits to take over.
                            Term.begin(b)?.epoch shouldBe 2
                            db.outbox(listOf(message("too late")))
                        }
                    }
                    (System.nanoTime() - started) / 1_000_000_000 shouldBeInRange 0L..LEASE_SECONDS + 5L
                    b.query("select count(*) from outbox") { getLong(1) } shouldBe listOf(0)
                    b.rollback()
                }
            }
        }

        "messages leave in the order in which they were decided" {
            val database = Platform.database("in_order")
            database.connect().use { db ->
                val term = checkNotNull(Term.begin(db))
                val decided = List(2500) { "$it" }
                for (some in decided.chunked(500)) term.write { it.outbox(some.map(::message)) }
                val sent = ArrayList<String>()
                Relay(db, term) { batch -> sent += batch.map { it.key() } }.run()
                sent shouldBe decided
                db.query("select count(*) from outbox where sent_at is null") { getLong(1) } shouldBe listOf(0)
            }
        }
    })

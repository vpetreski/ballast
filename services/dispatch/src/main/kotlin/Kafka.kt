package io.vanja.ballast.dispatch

import org.apache.kafka.clients.consumer.ConsumerRecord
import org.apache.kafka.clients.consumer.KafkaConsumer
import org.apache.kafka.clients.producer.KafkaProducer
import org.apache.kafka.clients.producer.ProducerRecord
import org.apache.kafka.common.TopicPartition
import org.apache.kafka.common.serialization.ByteArrayDeserializer
import org.apache.kafka.common.serialization.ByteArraySerializer
import org.apache.kafka.common.serialization.StringDeserializer
import org.apache.kafka.common.serialization.StringSerializer
import java.sql.Connection
import java.time.Duration

object Topic {
    const val CLOCK = "sim.clock.v1"
    const val STATES = "device.state.v1"
    const val AWARDS = "market.awards.v1"
    const val ACKS = "device.acks.v1"
    const val EVENTS = "grid.events.v1"
    const val EVIDENCE = "device.evidence.v1"
    const val METERS = "meter.readings.v1"
    const val DECISIONS = "operator.decisions.v1"
    const val COMMANDS = "dispatch.commands.v1"
    const val VERIFIED = "delivery.verified.v1"
    const val MANIFEST = "delivery.manifest.v1"

    val INPUTS = listOf(CLOCK, STATES, AWARDS, ACKS, EVENTS, EVIDENCE, METERS, DECISIONS)
}

typealias Record = ConsumerRecord<String?, ByteArray?>

/**
 * All inputs, read by the leader alone. The lease already decides who reads, so there is no consumer group to rebalance, and
 * the offsets live in PostgreSQL beside the state they produced: a record is applied exactly once, whenever we are killed.
 */
class Inputs(
    brokers: String,
) : AutoCloseable {
    private val consumer =
        KafkaConsumer(
            mapOf<String, Any>(
                "bootstrap.servers" to brokers,
                "group.id" to "dispatch",
                "enable.auto.commit" to false,
                "auto.offset.reset" to "earliest",
                "max.poll.records" to 1000,
                "default.api.timeout.ms" to 4000,
                "request.timeout.ms" to 3000,
            ),
            StringDeserializer(),
            ByteArrayDeserializer(),
        )

    /** Nobody waits for us yet, so a slow Kafka may take its time here. */
    private val partitions =
        Topic.INPUTS.flatMap { topic ->
            consumer.partitionsFor(topic, Duration.ofSeconds(30)).map { TopicPartition(topic, it.partition()) }
        }

    /** To be called once the lease is ours: from here on we read, starting where the last leader's transactions ended. */
    fun resume(db: Connection) {
        consumer.assign(partitions)
        consumer.seekToBeginning(partitions)
        val saved =
            db.query("select topic, partition, next_offset from inputs") { TopicPartition(getString(1), getInt(2)) to getLong(3) }
        for ((partition, next) in saved) if (partition in partitions) consumer.seek(partition, next)
    }

    fun poll(): List<Record> = consumer.poll(Duration.ofMillis(100)).toList()

    /** Call it in the transaction that applied [records], and after them. */
    fun save(
        db: Connection,
        records: List<Record>,
    ) = db.batch(
        "insert into inputs values (?, ?, ?) on conflict (topic, partition) do update set next_offset = excluded.next_offset",
        records.groupBy { TopicPartition(it.topic(), it.partition()) }.entries,
    ) { (partition, read) -> arrayOf(partition.topic(), partition.partition(), read.last().offset() + 1) }

    /** Only so that the usual tools can show how far behind we are. Nothing reads it back, so a lost one does not matter. */
    fun showProgress() = consumer.commitAsync { _, _ -> }

    /**
     * True if every record these topics hold right now has been handed out. Topics have no order among each other: an award can
     * be read before the states that were written earlier. Whoever decides on "all I know" has to ask this first.
     */
    fun caughtUp(vararg topics: String): Boolean {
        val wanted = partitions.filter { it.topic() in topics }
        val ends = consumer.endOffsets(wanted)
        return wanted.all { consumer.position(it) >= ends.getValue(it) }
    }

    override fun close() = consumer.close()
}

/** A message in the same transaction as the state it speaks of. Its id makes a second attempt a no-op. */
class Outgoing(
    val topic: String,
    val key: String,
    val messageId: String,
    val value: ByteArray,
)

fun Connection.outbox(messages: List<Outgoing>) {
    val cause = Telemetry.traceparent()
    batch(
        "insert into outbox (message_id, topic, key, value, traceparent) values (?, ?, ?, ?, ?) on conflict (message_id) do nothing",
        messages,
    ) { arrayOf(it.messageId, it.topic, it.key, it.value, cause) }
}

/** The one relay: only the leader runs it, in the order of the outbox. A crash between sending and marking repeats messages. */
class Relay(
    private val db: Connection,
    private val term: Term,
    private val publish: (List<ProducerRecord<String, ByteArray>>) -> Unit,
) {
    fun run() {
        while (true) {
            val ids = ArrayList<Long>()
            val batch =
                db.query("select id, topic, key, value, traceparent from outbox where sent_at is null order by id limit 1000") {
                    ids += getLong(1)
                    ProducerRecord(getString(2), getString(3), getBytes(4)).also { record ->
                        getString(5)?.let { record.headers().add("traceparent", it.toByteArray()) }
                    }
                }
            db.commit()
            if (batch.isEmpty()) return
            // Another instance may take over right here, and these messages then come out late. That is allowed: they were
            // committed by a valid leader, so the new one counts them, and whatever it orders on top has a higher rank.
            publish(batch)
            term.write { it.run("update outbox set sent_at = now() where id = any (?)", ids.toLongArray()) }
        }
    }
}

class Publisher(
    brokers: String,
) : AutoCloseable {
    private val producer =
        KafkaProducer(
            mapOf<String, Any>(
                "bootstrap.servers" to brokers,
                "enable.idempotence" to true,
                "linger.ms" to 5,
                "max.block.ms" to 8000,
                "request.timeout.ms" to 3000,
                "delivery.timeout.ms" to 8000,
            ),
            StringSerializer(),
            ByteArraySerializer(),
        )

    /** Returns once Kafka has confirmed every one of them. */
    fun publish(records: List<ProducerRecord<String, ByteArray>>) {
        val pending = records.map(producer::send)
        producer.flush()
        pending.forEach { it.get() }
    }

    override fun close() = producer.close(Duration.ofSeconds(3))
}

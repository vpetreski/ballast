package io.vanja.ballast.dispatch

import com.google.protobuf.MessageLite
import org.apache.kafka.clients.admin.Admin
import org.apache.kafka.clients.admin.NewTopic
import org.apache.kafka.clients.consumer.KafkaConsumer
import org.apache.kafka.clients.producer.ProducerRecord
import org.apache.kafka.common.TopicPartition
import org.apache.kafka.common.serialization.ByteArrayDeserializer
import org.apache.kafka.common.serialization.StringDeserializer
import org.testcontainers.kafka.KafkaContainer
import org.testcontainers.postgresql.PostgreSQLContainer
import java.time.Duration

/** Real Kafka and PostgreSQL in the versions of compose.yaml, started once for the whole test run. */
object Platform {
    private val kafka by lazy { KafkaContainer("apache/kafka-native:4.4.0").also { it.start() } }
    private val postgres by lazy {
        PostgreSQLContainer("postgres:18.7-trixie").withUsername("dispatch").withPassword("test").also { it.start() }
    }

    val brokers: String get() = kafka.bootstrapServers

    fun url(database: String): String = postgres.jdbcUrl.replace("/test?", "/$database?")

    /** Every test has its own empty database. */
    fun database(name: String): Database {
        postgres.createConnection("").use { it.createStatement().execute("create database $name") }
        return Database(url(name), "dispatch", "test").also { it.migrate() }
    }

    fun freshTopics() {
        Admin.create(mapOf<String, Any>("bootstrap.servers" to brokers)).use { admin ->
            admin.deleteTopics(admin.listTopics().names().get()).all().get()
            val names = Topic.INPUTS + listOf(Topic.COMMANDS, Topic.VERIFIED, Topic.MANIFEST)
            admin.createTopics(names.map { NewTopic(it, 3, 1) }).all().get()
            // The broker confirms a topic before it can answer for it.
            while (runCatching { admin.describeTopics(names).allTopicNames().get() }.getOrNull()?.values?.all { t ->
                    t.partitions().size == 3 && t.partitions().all { it.leader() != null }
                } != true
            ) {
                Thread.sleep(50)
            }
        }
    }
}

/** The rest of the island, as far as dispatch can tell: it writes to any topic and keeps all that dispatch says. */
class Bus : AutoCloseable {
    private val publisher = Publisher(Platform.brokers)
    private val consumer =
        KafkaConsumer(
            mapOf<String, Any>("bootstrap.servers" to Platform.brokers, "auto.offset.reset" to "earliest"),
            StringDeserializer(),
            ByteArrayDeserializer(),
        ).also { consumer ->
            consumer
                .assign(
                    listOf(Topic.COMMANDS, Topic.VERIFIED, Topic.MANIFEST).flatMap { t -> (0..2).map { TopicPartition(t, it) } },
                )
            consumer.seekToBeginning(consumer.assignment())
        }

    fun send(
        topic: String,
        vararg messages: Pair<String, MessageLite>,
    ) = publisher.publish(messages.map { (key, message) -> ProducerRecord(topic, key, message.toByteArray()) })

    fun sendRaw(
        topic: String,
        value: String,
    ) = publisher.publish(listOf(ProducerRecord(topic, "x", value.toByteArray())))

    fun poll(): List<Pair<String, ByteArray>> = consumer.poll(Duration.ofMillis(100)).map { it.topic() to it.value() }

    override fun close() {
        publisher.close()
        consumer.close()
    }
}

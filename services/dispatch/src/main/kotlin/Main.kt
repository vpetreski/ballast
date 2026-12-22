package io.vanja.ballast.dispatch

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.cancelAndJoin
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeoutOrNull
import java.nio.file.Path
import java.sql.Connection

private class Config(
    private val env: Map<String, String>,
) {
    val brokers = env["KAFKA_BROKERS"] ?: "kafka:9092"
    val database = env["DISPATCH_DB_URL"] ?: "jdbc:postgresql://postgres:5432/dispatch"
    val password = env.getValue("DISPATCH_DB_PASSWORD")
    val keys: Path = Path.of(env["DISPATCH_KEYS"] ?: "/keys")
    val scenario: Path = Path.of(env["DISPATCH_SCENARIO"] ?: "/app/island.toml")
    val port = env["DISPATCH_PORT"]?.toInt() ?: 7430
}

/** The last time the main loop came round, as leader or as standby. */
@Volatile
private var beatUs = 0L

private const val HEALTHY_US = 15_000_000L
private const val RETRY_MS = 1000L
private const val STOP_MS = 7000L

fun main() {
    val config = Config(System.getenv())
    val wall = WallClock.System
    val database = Database(config.database, "dispatch", config.password)
    database.migrate()
    val server = httpServer(config.port, database) { wall.nowUs() - beatUs < HEALTHY_US }.start(wait = false)
    runBlocking {
        val work = launch(Dispatchers.IO) { workForever(config, database, wall) }
        Runtime.getRuntime().addShutdownHook(
            Thread {
                // The current step still commits. If it hangs, we go without it: that is only one more way to be killed.
                runBlocking { withTimeoutOrNull(STOP_MS) { work.cancelAndJoin() } }
                server.stop()
            },
        )
    }
}

/** Stands by, leads, and starts over from the database after any failure. */
private suspend fun CoroutineScope.workForever(
    config: Config,
    database: Database,
    wall: WallClock,
) {
    val keys = Keys.of(config.keys)
    val standard = Curve.of(config.scenario)
    while (isActive) {
        try {
            // Everything slow comes before the lease. Two instances that first take it and then look for a slow Kafka would
            // lose it to each other forever.
            Inputs(config.brokers).use { inputs ->
                Publisher(config.brokers).use { publisher ->
                    database.connect().use { db ->
                        val term = awaitTerm(db, wall)
                        log.say("leading", "epoch" to term.epoch)
                        val leader = Leader(term, inputs, Relay(db, term, publisher::publish), keys, standard, wall)
                        leader.load()
                        while (isActive) {
                            leader.step()
                            beatUs = wall.nowUs()
                        }
                        term.release()
                    }
                }
            }
        } catch (e: CancellationException) {
            throw e
        } catch (e: Exception) {
            log.atWarn().setCause(e).log("term ended")
            delay(RETRY_MS)
        }
    }
}

private suspend fun awaitTerm(
    db: Connection,
    wall: WallClock,
): Term {
    while (true) {
        Term.begin(db)?.let { return it }
        beatUs = wall.nowUs()
        delay(RETRY_MS)
    }
}

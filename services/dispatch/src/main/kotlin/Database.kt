package io.vanja.ballast.dispatch

import org.flywaydb.core.Flyway
import org.postgresql.ds.PGSimpleDataSource
import java.sql.Connection
import java.sql.PreparedStatement
import java.sql.ResultSet

class Database(
    private val url: String,
    private val user: String,
    private val password: String,
) {
    private val source =
        PGSimpleDataSource().also {
            it.setURL(url)
            it.user = user
            it.password = password
            it.reWriteBatchedInserts = true
            // A leader that is paused inside a transaction holds the lease row. PostgreSQL ends it, so that others can go on.
            it.options = "-c idle_in_transaction_session_timeout=${LEASE_SECONDS * 1000}"
        }

    fun migrate() {
        Flyway
            .configure()
            .dataSource(url, user, password)
            .load()
            .migrate()
    }

    /** Transactions are explicit: nothing is committed behind our back. */
    fun connect(): Connection = source.connection.apply { autoCommit = false }
}

const val LEASE_SECONDS = 5

class LostLease : Exception("another instance leads now")

/** One term of leadership. All that a leader ever writes goes through [write]. */
class Term private constructor(
    private val db: Connection,
    val epoch: Long,
) {
    /**
     * Renewing the lease for our own epoch is also the fence. If somebody took over, no row matches and nothing is written;
     * if nobody did, the row stays locked until we commit, so nobody can take over halfway.
     */
    fun <T> write(work: (Connection) -> T): T =
        db.transaction {
            val renew = "update lease set expires_at = now() + make_interval(secs => ?) where epoch = ?"
            if (db.run(renew, LEASE_SECONDS, epoch) == 0) throw LostLease()
            work(db)
        }

    fun release() = db.transaction { db.run("update lease set expires_at = now() where epoch = ?", epoch) }

    companion object {
        /** Null while somebody else's lease runs. */
        fun begin(db: Connection): Term? =
            db
                .transaction {
                    val take =
                        "update lease set epoch = epoch + 1, expires_at = now() + make_interval(secs => ?) " +
                            "where expires_at <= now() returning epoch"
                    db.query(take, LEASE_SECONDS) { getLong(1) }
                }.firstOrNull()
                ?.let { Term(db, it) }
    }
}

fun <T> Connection.transaction(work: () -> T): T =
    try {
        work().also { commit() }
    } catch (e: Throwable) {
        runCatching { rollback() }.onFailure(e::addSuppressed)
        throw e
    }

fun Connection.run(
    sql: String,
    vararg args: Any?,
): Int = prepareStatement(sql).use { it.bind(args).executeUpdate() }

fun <T> Connection.query(
    sql: String,
    vararg args: Any?,
    row: ResultSet.() -> T,
): List<T> =
    prepareStatement(sql).use { statement ->
        statement.bind(args).executeQuery().use { rows -> buildList { while (rows.next()) add(rows.row()) } }
    }

fun <T> Connection.batch(
    sql: String,
    rows: Collection<T>,
    args: (T) -> Array<Any?>,
) {
    if (rows.isEmpty()) return
    prepareStatement(sql).use { statement ->
        for (row in rows) statement.bind(args(row)).addBatch()
        statement.executeBatch()
    }
}

private fun PreparedStatement.bind(args: Array<out Any?>) = apply { args.forEachIndexed { i, arg -> setObject(i + 1, arg) } }

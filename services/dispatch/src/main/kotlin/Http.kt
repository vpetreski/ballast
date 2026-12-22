package io.vanja.ballast.dispatch

import io.ktor.http.ContentType
import io.ktor.http.HttpStatusCode
import io.ktor.server.application.ApplicationCall
import io.ktor.server.cio.CIO
import io.ktor.server.engine.embeddedServer
import io.ktor.server.response.respondText
import io.ktor.server.routing.get
import io.ktor.server.routing.routing
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.add
import kotlinx.serialization.json.addJsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import kotlinx.serialization.json.putJsonObject
import java.sql.Connection

/** Read-only: it shows what is committed, whichever instance leads. */
fun httpServer(
    port: Int,
    database: Database,
    healthy: () -> Boolean,
) = embeddedServer(CIO, port = port) {
    routing {
        get("/healthz") {
            val ok = healthy()
            call.json(
                if (ok) HttpStatusCode.OK else HttpStatusCode.ServiceUnavailable,
                buildJsonObject {
                    put("status", if (ok) "ok" else "unavailable")
                    put("service", "dispatch")
                },
            )
        }
        get("/v1/awards/{id}") { call.found(database) { award(it, call.parameters["id"]) } }
        get("/v1/events/{id}/deliveries") { call.found(database) { deliveries(it, call.parameters["id"]) } }
    }
}

private suspend fun ApplicationCall.found(
    database: Database,
    read: (Connection) -> JsonObject?,
) {
    val body = withContext(Dispatchers.IO) { database.connect().use(read) }
    if (body !=
        null
    ) {
        json(HttpStatusCode.OK, body)
    } else {
        json(HttpStatusCode.NotFound, buildJsonObject { put("error", "not found") })
    }
}

private suspend fun ApplicationCall.json(
    status: HttpStatusCode,
    body: JsonObject,
) = respondText(body.toString(), ContentType.Application.Json, status)

private fun award(
    db: Connection,
    id: String?,
): JsonObject? =
    db
        .query(
            """
            select status, period_start_us, period_end_us, awarded_w, target_w, ceiling_w, deadband_uhz, full_at_uhz,
                   count(device_id), coalesce(sum(asked_w), 0), coalesce(sum(held_w), 0), coalesce(sum(may_hold_w), 0),
                   count(*) filter (where failed)
            from awards left join shares using (award_id) where award_id = ? group by awards.award_id
            """,
            id,
        ) {
            val armed = getString(1) == "ARMING" && getLong(11) == getLong(5)
            buildJsonObject {
                put("award_id", id)
                put("status", if (armed) "ARMED" else getString(1))
                put("period_start_us", getLong(2))
                put("period_end_us", getLong(3))
                put("awarded_w", getLong(4))
                putJsonObject("snapshot") {
                    put("homes", getLong(9))
                    put("target_w", getLong(5))
                    put("ceiling_w", getLong(6))
                }
                putJsonObject("curve") {
                    put("deadband_uhz", getLong(7))
                    put("full_at_uhz", getLong(8))
                }
                put("asked_w", getLong(10))
                put("confirmed_w", getLong(11))
                put("committed_w", getLong(12))
                put("failed_homes", getLong(13))
            }
        }.firstOrNull()

private fun deliveries(
    db: Connection,
    id: String?,
): JsonObject? {
    val settled = db.query("select settled from events where event_id = ?", id) { getBoolean(1) }.firstOrNull() ?: return null
    return buildJsonObject {
        put("event_id", id)
        put("settled", settled)
        db.query("select award_id, deliveries, accepted_j, deliveries_sha256 from manifests where event_id = ?", id) {
            putJsonObject("manifest") {
                put("award_id", getString(1))
                put("deliveries", getInt(2))
                put("accepted_j", getLong(3))
                put("deliveries_sha256", getString(4))
            }
        }
        putJsonArray("deliveries") {
            db.query(
                "select device_id, verdict, owed_j, evidence_j, metered_j, accepted_j from deliveries where event_id = ? order by 1",
                id,
            ) {
                addJsonObject {
                    put("device_id", getString(1))
                    put("verdict", getString(2))
                    put("owed_j", getLong(3))
                    put("evidence_j", getLong(4))
                    put("metered_j", getLong(5))
                    put("accepted_j", getLong(6))
                }
            }
        }
    }
}

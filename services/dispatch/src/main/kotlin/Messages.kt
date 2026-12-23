package io.vanja.ballast.dispatch

import com.google.protobuf.MessageLite
import com.google.protobuf.timestamp
import io.vanja.ballast.contracts.common.v1.Meta
import io.vanja.ballast.contracts.common.v1.Signed
import io.vanja.ballast.contracts.common.v1.meta
import io.vanja.ballast.contracts.common.v1.signed

/** This message can never succeed, now or later: it is set aside with the reason, and the ones behind it go on. */
class Unusable(
    val reason: String,
) : Exception(reason)

fun usable(
    condition: Boolean,
    reason: String,
) {
    if (!condition) throw Unusable(reason)
}

/**
 * Ids come from outside and end up in the database, which refuses a NUL, and in the ids of what we publish. ledger and members
 * accept this alphabet and 100 characters, and "verified-<event>-<device>" has to fit into them.
 */
private val ID = Regex("[A-Za-z0-9_.-]{1,45}")

fun id(text: String): String {
    usable(ID.matches(text), "malformed id")
    return text
}

/** No home holds or moves a terajoule. Up to that, no sum over a fleet comes near 64 bits. */
fun energy(joules: Long): Long {
    usable(joules in 0..1_000_000_000_000, "impossible energy")
    return joules
}

fun metaOf(
    messageId: String,
    atUs: Long,
    wallUs: Long,
): Meta =
    meta {
        this.messageId = messageId
        eventTimeUs = atUs
        producer = "dispatch"
        producedAt =
            timestamp {
                seconds = wallUs / 1_000_000
                nanos = (wallUs % 1_000_000).toInt() * 1000
            }
    }

fun outgoing(
    topic: String,
    key: String,
    meta: Meta,
    message: MessageLite,
) = Outgoing(topic, key, meta.messageId, message.toByteArray())

/** The signature covers these exact bytes, so they are made once and stored: a repeated order is the same bytes again. */
fun Keys.seal(
    device: String,
    meta: Meta,
    message: MessageLite,
): Signed =
    signed {
        this.meta = meta
        deviceId = device
        keyId = "dispatch"
        payload = message.toByteString()
        signature = sign(payload)
    }

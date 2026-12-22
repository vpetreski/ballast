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

/** Ids come from outside and end up in keys and in the database, which refuses some characters that protobuf allows. */
fun id(text: String): String {
    usable(text.length in 1..200 && text.none(Char::isISOControl), "malformed id")
    return text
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

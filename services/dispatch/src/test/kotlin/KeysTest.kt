package io.vanja.ballast.dispatch

import com.google.protobuf.kotlin.toByteString
import com.google.protobuf.kotlin.toByteStringUtf8
import io.kotest.core.spec.style.StringSpec
import io.kotest.matchers.shouldBe
import io.vanja.ballast.contracts.common.v1.copy
import java.security.KeyPairGenerator

/** Fresh Ed25519 keys in the raw form of infra/identity: seed and public key, both in hex. */
class RawKey {
    private val pair = KeyPairGenerator.getInstance("Ed25519").generateKeyPair()
    val seedHex =
        pair.private.encoded
            .takeLast(32)
            .toByteArray()
            .toHexString()
    val publicHex =
        pair.public.encoded
            .takeLast(32)
            .toByteArray()
            .toHexString()
}

class KeysTest :
    StringSpec({
        "only the named key, over exactly these bytes, is accepted" {
            val dispatch = RawKey()
            val device = RawKey()
            val keys = Keys(mapOf("dispatch" to dispatch.publicHex, "device:home-1" to device.publicHex), dispatch.seedHex)
            val envelope = keys.seal("home-1", metaOf("m", 0, 0), metaOf("inner", 0, 0))

            keys.signed(envelope, "dispatch") shouldBe true
            keys.signed(envelope.copy { payload = "something else".toByteStringUtf8() }, "dispatch") shouldBe false
            keys.signed(envelope.copy { signature = "short".toByteStringUtf8() }, "dispatch") shouldBe false
            keys.signed(envelope.copy { signature = ByteArray(64) { -1 }.toByteString() }, "dispatch") shouldBe false
            keys.signed(envelope.copy { keyId = "device:home-1" }, "device:home-1") shouldBe false
            keys.signed(envelope, "device:home-1") shouldBe false
            keys.signed(envelope.copy { keyId = "nobody" }, "nobody") shouldBe false
        }
    })

package io.vanja.ballast.dispatch

import com.google.protobuf.ByteString
import com.google.protobuf.kotlin.toByteString
import io.vanja.ballast.contracts.common.v1.Signed
import java.nio.file.Path
import java.security.KeyFactory
import java.security.PrivateKey
import java.security.PublicKey
import java.security.Signature
import java.security.SignatureException
import java.security.spec.PKCS8EncodedKeySpec
import java.security.spec.X509EncodedKeySpec
import kotlin.io.path.readLines
import kotlin.io.path.readText

/** Ed25519 with the raw keys that infra/identity provides. The JDK wants them wrapped in the standard DER headers. */
class Keys(
    private val publicHex: Map<String, String>,
    seedHex: String,
) {
    private val ed25519 = KeyFactory.getInstance("Ed25519")
    private val signing: PrivateKey = ed25519.generatePrivate(PKCS8EncodedKeySpec((PRIVATE_HEADER + seedHex).hexToByteArray()))
    private val parsed = HashMap<String, PublicKey>()

    fun sign(payload: ByteString): ByteString =
        Signature
            .getInstance("Ed25519")
            .apply {
                initSign(signing)
                update(payload.asReadOnlyByteBuffer())
            }.sign()
            .toByteString()

    /** True if [keyId] signed exactly these payload bytes. Look before you parse. */
    fun signed(
        envelope: Signed,
        keyId: String,
    ): Boolean {
        val hex = publicHex[keyId]
        if (envelope.keyId != keyId || hex == null || envelope.signature.size() != SIGNATURE_BYTES) return false
        val key = parsed.getOrPut(keyId) { ed25519.generatePublic(X509EncodedKeySpec((PUBLIC_HEADER + hex).hexToByteArray())) }
        return try {
            Signature.getInstance("Ed25519").run {
                initVerify(key)
                update(envelope.payload.asReadOnlyByteBuffer())
                verify(envelope.signature.toByteArray())
            }
        } catch (_: SignatureException) {
            false // 64 bytes that cannot be a signature at all
        }
    }

    companion object {
        private const val PRIVATE_HEADER = "302e020100300506032b657004220420"
        private const val PUBLIC_HEADER = "302a300506032b6570032100"
        private const val SIGNATURE_BYTES = 64

        fun of(folder: Path) =
            Keys(
                folder.resolve("public/keys.csv").readLines().associate { it.substringBefore(',') to it.substringAfter(',') },
                folder.resolve("dispatch/signing.key").readText().trim(),
            )
    }
}

package com.inputbridge.android.protocol

import org.json.JSONArray
import org.json.JSONObject
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.Base64
import javax.crypto.Cipher
import javax.crypto.Mac
import javax.crypto.spec.GCMParameterSpec
import javax.crypto.spec.SecretKeySpec

object Protocol {
    const val VERSION = 2
    const val LEGACY_VERSION = 1
    const val DEFAULT_PORT = 27123
    const val MAX_MESSAGE_BYTES = 64 * 1024
    const val HEARTBEAT_INTERVAL_MS = 1000L
    const val HEARTBEAT_TIMEOUT_MS = 5000L
    private const val MAX_CLOCK_SKEW_MS = 30_000L
    private const val AEAD_NAME = "AES-256-GCM"
    private const val IV_BYTES = 12
    private const val TAG_BITS = 128
    private val UNSIGNED_TYPES = setOf("hello", "error")
    private val PAIRING_TYPES = setOf("pair_request", "pair_approval")

    private val random = SecureRandom()

    private val validType = Regex("[a-z_]{1,32}")
    private val validSession = Regex("[a-f0-9]{32}")

    fun enrolledCredential(secret: ByteArray, challenge: String): ByteArray {
        require(secret.size == 16 && validSession.matches(challenge))
        val mac = Mac.getInstance("HmacSHA256")
        mac.init(SecretKeySpec(secret, "HmacSHA256"))
        return mac.doFinal(("InputBridge enrollment v3\u0000" + challenge).toByteArray(Charsets.UTF_8))
    }

    private fun randomBytes(count: Int): ByteArray = ByteArray(count).also { random.nextBytes(it) }

    private fun hex(bytes: ByteArray): String = bytes.joinToString("") { "%02x".format(it) }

    private fun sha256(data: ByteArray): ByteArray =
        MessageDigest.getInstance("SHA-256").digest(data)

    private fun deriveKey(token: ByteArray): ByteArray =
        sha256("inputbridge-aead-v2".toByteArray(Charsets.UTF_8) + token)

    private fun b64e(data: ByteArray): String =
        Base64.getUrlEncoder().withoutPadding().encodeToString(data)

    private fun b64d(text: String): ByteArray = Base64.getUrlDecoder().decode(text)

    fun canonical(obj: JSONObject): String {
        val keys = obj.keys().asSequence().sorted()
        return keys.joinToString(",", "{", "}") { key ->
            "${JSONObject.quote(key)}:${canonicalValue(obj.get(key))}"
        }
    }

    private fun canonicalValue(value: Any?): String = when (value) {
        null, JSONObject.NULL -> "null"
        is JSONObject -> canonical(value)
        is JSONArray -> (0 until value.length()).joinToString(",", "[", "]") {
            canonicalValue(value.get(it))
        }
        is String -> JSONObject.quote(value)
        is Number, is Boolean -> value.toString()
        else -> JSONObject.quote(value.toString())
    }

    fun sign(obj: JSONObject, token: ByteArray): JSONObject {
        val clone = JSONObject(canonical(obj))
        clone.remove("sig")
        clone.put("sig", hmac(canonical(clone).toByteArray(Charsets.UTF_8), token))
        return clone
    }

    private fun hmac(data: ByteArray, token: ByteArray): String {
        val mac = Mac.getInstance("HmacSHA256")
        mac.init(SecretKeySpec(token, "HmacSHA256"))
        return hex(mac.doFinal(data))
    }

    fun makeMessage(
        type: String,
        payload: JSONObject = JSONObject(),
        sessionId: String,
        seq: Int,
        token: ByteArray? = null,
    ): JSONObject {
        val plain = type in UNSIGNED_TYPES || type in PAIRING_TYPES
        require(type in UNSIGNED_TYPES || token != null)
        val obj = JSONObject()
            .put("v", if (plain) LEGACY_VERSION else VERSION)
            .put("type", type)
            .put("sessionId", sessionId)
            .put("seq", seq)
            .put("ts", System.currentTimeMillis())
            .put("payload", payload)
        if (plain) return if (token != null && PAIRING_TYPES.contains(type)) sign(obj, token) else obj

        val meta = metadata(obj, encrypted = true)
        val iv = randomBytes(IV_BYTES)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, SecretKeySpec(deriveKey(token!!), "AES"), GCMParameterSpec(TAG_BITS, iv))
        cipher.updateAAD(canonical(meta).toByteArray(Charsets.UTF_8))
        val ct = cipher.doFinal(payload.toString().toByteArray(Charsets.UTF_8))
        return meta
            .put("iv", b64e(iv))
            .put("ct", b64e(ct))
    }

    private fun metadata(obj: JSONObject, encrypted: Boolean): JSONObject {
        val meta = JSONObject()
            .put("v", if (encrypted) VERSION else LEGACY_VERSION)
            .put("type", obj.optString("type"))
            .put("sessionId", obj.optString("sessionId"))
            .put("seq", obj.optInt("seq"))
            .put("ts", obj.optLong("ts"))
        if (encrypted) meta.put("enc", AEAD_NAME)
        return meta
    }

    fun encodeLine(obj: JSONObject): String {
        val text = obj.toString()
        require(text.toByteArray(Charsets.UTF_8).size < MAX_MESSAGE_BYTES) { "message too large" }
        return text + "\n"
    }

    fun decodeLine(line: String, token: ByteArray? = null): JSONObject {
        require(line.toByteArray(Charsets.UTF_8).size <= MAX_MESSAGE_BYTES) { "message too large" }
        val obj = JSONObject(line)
        val type = obj.opt("type") as? String ?: error("Missing type")
        require(validType.matches(type))
        require(validSession.matches(obj.optString("sessionId")))
        require(obj.opt("seq") is Int && obj.getInt("seq") > 0)
        require(obj.opt("ts") is Long && obj.getLong("ts") > 0)
        if (obj.opt("v") == LEGACY_VERSION) {
            require(type in PAIRING_TYPES || type in UNSIGNED_TYPES)
            return validate(obj)
        }
        require(obj.opt("v") == VERSION && type !in PAIRING_TYPES && type !in UNSIGNED_TYPES)

        require(token != null) { "encrypted message without key" }
        require(obj.optString("enc") == AEAD_NAME) { "unsupported cipher" }
        val meta = metadata(obj, encrypted = true)
        val iv = b64d(obj.optString("iv", ""))
        val ct = b64d(obj.optString("ct", ""))
        require(iv.size == IV_BYTES) { "invalid iv" }
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, SecretKeySpec(deriveKey(token), "AES"), GCMParameterSpec(TAG_BITS, iv))
        cipher.updateAAD(canonical(meta).toByteArray(Charsets.UTF_8))
        val payload = JSONObject(String(cipher.doFinal(ct), Charsets.UTF_8))
        return meta.put("payload", payload)
    }

    private fun validate(obj: JSONObject): JSONObject {
        require(obj.optString("type").isNotEmpty()) { "missing message type" }
        require(obj.optString("sessionId").isNotEmpty()) { "missing session id" }
        require(obj.optInt("seq", -1) >= 1) { "invalid sequence" }
        require(obj.has("ts")) { "invalid timestamp" }
        require(obj.opt("payload") is JSONObject) { "invalid payload" }
        return obj
    }

    fun verify(
        obj: JSONObject,
        token: ByteArray?,
        expectedSession: String? = null,
        minSeq: Int = 1,
    ): Boolean {
        val type = obj.optString("type")
        if (UNSIGNED_TYPES.contains(type)) return false
        if (token == null) return false
        if (expectedSession != null && obj.optString("sessionId") != expectedSession) return false
        if (obj.optInt("seq") < minSeq) return false
        if (kotlin.math.abs(System.currentTimeMillis() - obj.optLong("ts")) > MAX_CLOCK_SKEW_MS) return false
        if (obj.optInt("v") == VERSION) return true
        if (obj.optInt("v") != LEGACY_VERSION || type !in PAIRING_TYPES) return false
        val supplied = obj.optString("sig", "")
        if (supplied.isEmpty()) return false
        val clone = JSONObject(canonical(obj))
        clone.remove("sig")
        val expected = hmac(canonical(clone).toByteArray(Charsets.UTF_8), token)
        return MessageDigest.isEqual(
            supplied.toByteArray(Charsets.UTF_8),
            expected.toByteArray(Charsets.UTF_8),
        )
    }

    class SequenceTracker {
        private var sessionId: String = ""
        private var lastSeq: Int = 0

        fun reset(id: String = "") {
            sessionId = id
            lastSeq = 0
        }

        fun check(obj: JSONObject): Boolean {
            val sid = obj.optString("sessionId")
            val seq = obj.optInt("seq")
            if (sessionId.isNotEmpty() && sid != sessionId) return false
            if (seq <= lastSeq) return false
            sessionId = sid
            lastSeq = seq
            return true
        }
    }
}

package com.inputbridge.android.qr

import org.json.JSONObject
import java.util.Base64

// Deliberately no data-class toString. Never put credentials in diagnostics.
class QrConfig(val host: String, val port: Int, val pin: ByteArray, val key: ByteArray) {
    val enrolled get() = key.size == 32

    init {
        require(port in 1..65535 && pin.size == 32 && key.size in setOf(16, 32))
    }
}

object QrPayload {
    const val VERSION = 3
    private val address = Regex("""([0-9]{1,3}(?:\.[0-9]{1,3}){3}):([0-9]{1,5})""")
    private val secret = Regex("[A-Za-z0-9_-]{64}")

    fun validHost(host: String): Boolean {
        val parts = host.split('.')
        if (parts.size != 4) return false
        val octets = parts.map { it.toIntOrNull() ?: return false }
        if (octets.any { it !in 0..255 } || octets.joinToString(".") != host) return false
        val (a, b) = octets
        return a == 10 || (a == 172 && b in 16..31) ||
            (a == 192 && b == 168) || (a == 169 && b == 254)
    }

    fun parse(text: String?): QrConfig {
        require(!text.isNullOrBlank() && text.length <= 256) { "Scan an InputBridge QR code" }
        val obj = runCatching { JSONObject(text) }.getOrNull()
        require(obj != null && obj.opt("v") == VERSION) { "Update the laptop app and create a new QR" }
        val match = address.matchEntire(obj.optString("a"))
        require(match != null && validHost(match.groupValues[1])) { "A local IPv4 address is required" }
        val port = match.groupValues[2].toInt()
        require(port in 1..65535) { "Invalid port" }
        val encoded = obj.optString("k")
        require(secret.matches(encoded)) { "Invalid pairing code" }
        val bytes = Base64.getUrlDecoder().decode(encoded)
        return QrConfig(match.groupValues[1], port, bytes.copyOfRange(0, 32), bytes.copyOfRange(32, 48))
    }
}

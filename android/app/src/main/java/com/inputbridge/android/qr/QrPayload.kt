package com.inputbridge.android.qr

import org.json.JSONObject
import java.util.Base64

// Deliberately no data-class toString. Never put credentials in diagnostics.
class QrConfig(val host: String, val port: Int, val pin: ByteArray, val key: ByteArray,
               val hotspot: String? = null) {
    val enrolled get() = key.size == 32

    init {
        require(port in 1..65535 && pin.size == 32 && key.size in setOf(16, 32))
        if (hotspot != null) {
            require(QrPayload.validHost(host) && QrPayload.validHost(hotspot) && hotspot != host && port >= 1024) {
                "Invalid hotspot address or port"
            }
        }
    }
}

object QrPayload {
    const val VERSION = 3
    private val address = Regex("""([0-9]{1,3}(?:\.[0-9]{1,3}){3}):([0-9]{1,5})""")
    private val secret = Regex("[A-Za-z0-9_-]{64}")
    private val hotspotAddress = Regex("[A-Za-z0-9_-]{14}")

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
        require(obj.has("a") != obj.has("h")) { "Scan a single laptop address" }
        val encoded = obj.optString("k")
        require(secret.matches(encoded)) { "Invalid pairing code" }
        val bytes = Base64.getUrlDecoder().decode(encoded)
        val pin = bytes.copyOfRange(0, 32)
        val key = bytes.copyOfRange(32, 48)
        if (obj.has("h")) {
            // Two IPv4 addresses and a port in network byte order fit the same QR size.
            val textAddress = obj.optString("h")
            require(hotspotAddress.matches(textAddress)) { "Invalid hotspot code" }
            val binary = Base64.getUrlDecoder().decode(textAddress)
            require(Base64.getUrlEncoder().withoutPadding().encodeToString(binary) == textAddress)
            fun ipv4(start: Int) = (start until start + 4).joinToString(".") { (binary[it].toInt() and 255).toString() }
            val port = (binary[8].toInt() and 255) * 256 + (binary[9].toInt() and 255)
            return QrConfig(ipv4(0), port, pin, key, ipv4(4))
        }
        val match = address.matchEntire(obj.optString("a"))
        require(match != null && validHost(match.groupValues[1])) { "A local IPv4 address is required" }
        val port = match.groupValues[2].toInt()
        require(port in 1..65535) { "Invalid port" }
        return QrConfig(match.groupValues[1], port, pin, key)
    }
}

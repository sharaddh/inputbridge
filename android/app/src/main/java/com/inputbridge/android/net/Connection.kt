package com.inputbridge.android.net

import com.inputbridge.android.protocol.Protocol
import org.json.JSONObject
import java.io.EOFException
import java.io.InputStream
import java.net.Socket
import java.net.SocketTimeoutException
import java.security.MessageDigest
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLSocket
import javax.net.ssl.X509TrustManager

/** The QR is the trust anchor for this socket only. No global TLS settings are changed. */
internal class LaptopTrust(private val pin: ByteArray) : X509TrustManager {
    override fun checkServerTrusted(chain: Array<X509Certificate>, authType: String) {
        val leaf = chain.firstOrNull() ?: throw CertificateException("Missing laptop certificate")
        leaf.checkValidity()
        val actual = MessageDigest.getInstance("SHA-256").digest(leaf.encoded)
        if (!MessageDigest.isEqual(pin, actual)) throw CertificateException("Laptop identity changed")
    }

    override fun checkClientTrusted(chain: Array<X509Certificate>, authType: String): Unit =
        throw CertificateException("Client certificates are not accepted")

    override fun getAcceptedIssuers() = emptyArray<X509Certificate>()

    fun connect(socket: Socket, host: String, port: Int): SSLSocket {
        val context = SSLContext.getInstance("TLS")
        context.init(null, arrayOf(this), null)
        val tls = context.socketFactory.createSocket(socket, host, port, true) as SSLSocket
        tls.enabledProtocols = tls.supportedProtocols.filter { it == "TLSv1.2" || it == "TLSv1.3" }.toTypedArray()
        tls.startHandshake()
        return tls
    }
}

/** Byte-bounded, keeps a fragmented UTF-8 frame across socket timeouts. */
internal class FrameReader(private val stream: InputStream) {
    private val frame = ByteArray(Protocol.MAX_MESSAGE_BYTES)
    private val chunk = ByteArray(8192)
    private var length = 0
    private var pos = 0
    private var end = 0

    // null means that a complete frame isn't ready. EOF always ends the connection.
    fun read(): String? {
        if (pos == end) {
            end = try {
                stream.read(chunk)
            } catch (_: SocketTimeoutException) {
                return null
            }
            if (end < 0) throw EOFException()
            pos = 0
        }
        while (pos < end) {
            val byte = chunk[pos++]
            if (byte == '\n'.code.toByte()) {
                require(length > 0)
                val value = frame.decodeToString(0, length, throwOnInvalidSequence = true)
                length = 0
                return value
            }
            require(length < frame.size - 1) { "Frame too large" }
            frame[length++] = byte
        }
        return null
    }
}

/**
 * Estimate extra queuing time relative to the fastest observed delivery.
 * The clocks have different origins. Only changes in their difference matter.
 * Start a fresh estimate for every TLS connection, including reconnects.
 */
internal class InputTiming {
    private var bestOffset = Long.MAX_VALUE

    fun observe(sentNs: Long, receivedNs: Long = System.nanoTime()): Long {
        require(sentNs > 0)
        val offset = receivedNs - sentNs
        bestOffset = minOf(bestOffset, offset)
        return (offset - bestOffset).coerceAtLeast(0)
    }

    /** Share one budget with the Android UI and gesture queues. */
    fun deadlineNs(payload: JSONObject, receivedNs: Long = System.nanoTime()): Long? {
        val sent = payload.integer("tSendMonoNs")
        val captured = payload.integer("tCaptureMonoNs")
        require(captured in 1..sent)
        val extra = observe(sent, receivedNs)
        if (extra > MAX_AGE_NS || sent - captured > MAX_AGE_NS - extra) return null
        return receivedNs + (MAX_AGE_NS - extra - (sent - captured))
    }

    companion object {
        const val MAX_AGE_NS = 250_000_000L
    }
}

private fun JSONObject.integer(name: String): Long = when (val value = opt(name)) {
    is Int -> value.toLong()
    is Long -> value
    else -> Long.MIN_VALUE
}

data class Route(
    val id: Long = 0,
    val keyboard: Boolean = false,
    val mouse: Boolean = false,
    val pointerRateHz: Int = 120,
) {
    val active get() = keyboard || mouse

    fun permits(input: JSONObject): Boolean {
        if (id <= 0 || input.integer("routeId") != id) return false
        val action = input.optString("action")
        return when (input.optString("kind")) {
            "pointer" -> mouse && input.coordinate("x") && input.coordinate("y") &&
                when (action) {
                    "move" -> true
                    "wheel" -> input.integer("delta") in -32768L..32767L &&
                        wheelFlags.all { !input.has(it) || input.opt(it) is Boolean }
                    "down", "up" -> input.optString("button") in buttons
                    else -> false
                }
            "key" -> keyboard && action == "down" && input.integer("vk") in 1L..255L &&
                keyFlags.all { !input.has(it) || input.opt(it) is Boolean } &&
                (!input.has("char") || (input.opt("char") as? String)?.length in 0..8)
            else -> false
        }
    }

    companion object {
        private val buttons = setOf("left", "right", "middle", "back", "forward")

        private val keyFlags = arrayOf("ctrl", "alt", "shift", "win", "repeat")
        private val wheelFlags = arrayOf("ctrl", "alt", "shift", "horizontal")

        private fun JSONObject.coordinate(name: String) =
            opt(name) is Number && optDouble(name) in 0.0..1.0

        fun requested(payload: JSONObject): Route {
            val id = payload.integer("routeId")
            require(id > 0)
            val mode = when (payload.getString("mode")) {
                "PHONE_BOTH" -> Route(id, keyboard = true, mouse = true)
                "PHONE_KEYBOARD" -> Route(id, keyboard = true)
                "PHONE_MOUSE" -> Route(id, mouse = true)
                "LAPTOP", "PAUSED" -> Route(id)
                else -> throw IllegalArgumentException("Unknown mode")
            }
            require(payload.opt("keyboard") == mode.keyboard && payload.opt("mouse") == mode.mouse)
            if (!mode.mouse) return mode
            val rate = if (payload.has("pointerRateHz")) payload.integer("pointerRateHz") else 120L
            require(rate == 30L || rate == 60L || rate == 120L)
            return mode.copy(pointerRateHz = rate.toInt())
        }
    }
}

package com.inputbridge.android.net

import com.inputbridge.android.protocol.Protocol
import com.inputbridge.android.qr.QrConfig
import com.inputbridge.android.qr.QrPayload
import org.json.JSONObject
import java.io.IOException
import java.net.InetSocketAddress
import java.net.Socket
import java.net.SocketTimeoutException
import java.security.cert.CertificateException
import java.util.concurrent.atomic.AtomicBoolean
import javax.net.ssl.SSLHandshakeException

/**
 * One worker owns the socket and protocol state. A new TCP connection always
 * starts in local mode, even when reconnecting to a previously paired laptop.
 */
class BridgeClient(private var config: QrConfig, private val events: Events) {
    interface Events {
        fun connecting(message: String)
        fun paired(config: QrConfig, name: String, newlyEnrolled: Boolean)
        fun stopped(message: String)
        fun capabilities(): JSONObject
        fun route(request: Route, preferences: JSONObject?): Boolean
        fun input(payload: JSONObject, deadlineNs: Long)
    }

    private val running = AtomicBoolean()
    @Volatile private var worker: Thread? = null
    @Volatile private var socket: Socket? = null
    @Volatile private var deadline = Long.MAX_VALUE
    private var retryDelay = 500L

    val isRunning get() = running.get()

    fun start() {
        if (!running.compareAndSet(false, true)) return
        worker = Thread(::runClient, "bridge-client").apply { isDaemon = true; start() }
    }

    fun stop() {
        running.set(false)
        runCatching { socket?.close() }
        worker?.interrupt()
    }

    private fun now() = System.nanoTime() / 1_000_000L

    private fun runClient() {
        var finalMessage = "Disconnected"
        // Closing the transport also interrupts a blocked TLS write, which
        // Java's socket read timeout alone cannot do.
        val watchdog = Thread({
            try {
                while (running.get()) {
                    Thread.sleep(250)
                    val current = socket
                    if (now() > deadline) runCatching { current?.close() }
                }
            } catch (_: InterruptedException) {
                // Worker exited.
            }
        }, "bridge-link-watchdog").apply { isDaemon = true; start() }
        try {
            events.connecting("Connecting to laptop…")
            while (running.get()) {
                try {
                    connect()
                } catch (error: SSLHandshakeException) {
                    // A Wi-Fi change can interrupt the handshake, too. Never
                    // retry a certificate failure or relax the pinned identity.
                    if (generateSequence<Throwable>(error) { it.cause }.take(8).any { it is CertificateException }) {
                        finalMessage = "Could not verify the laptop. Check the clock and scan a new QR."
                        break
                    }
                } catch (e: PairingRejected) {
                    finalMessage = e.reason
                    break
                } catch (_: SecurityException) {
                    finalMessage = "Allow local network access and reconnect."
                    break
                } catch (_: IOException) {
                    // A temporary link failure can be retried with the same credentials.
                } catch (_: Exception) {
                    finalMessage = "Invalid session. Update both apps and scan a new QR."
                    break
                } finally {
                    deadline = Long.MAX_VALUE
                    socket = null
                    events.route(Route(), null)
                }
                if (!running.get()) break
                events.connecting("Reconnecting… Check Wi-Fi and that InputBridge is listening on the laptop.")
                try {
                    Thread.sleep(retryDelay)
                } catch (_: InterruptedException) {
                    break
                }
                retryDelay = (retryDelay * 2).coerceAtMost(5000L)
            }
        } finally {
            running.set(false)
            watchdog.interrupt()
            events.stopped(finalMessage)
        }
    }

    private fun connect() {
        Socket().use { raw ->
            socket = raw
            if (!running.get()) return
            deadline = now() + 6000L
            raw.tcpNoDelay = true
            raw.connect(InetSocketAddress(config.host, config.port), 2000)
            raw.soTimeout = 4000
            LaptopTrust(config.pin).connect(raw, config.host, config.port).use { tls ->
                tls.soTimeout = 250
                val reader = FrameReader(tls.getInputStream())
                val output = tls.getOutputStream()
                fun readHandshake(): JSONObject {
                    while (running.get() && now() < deadline) {
                        val line = reader.read() ?: continue
                        return Protocol.decodeLine(line)
                    }
                    throw SocketTimeoutException()
                }

                val hello = readHandshake()
                require(hello.getString("type") == "hello" && hello.getInt("seq") == 1)
                require(hello.getJSONObject("payload").getInt("protocol") == QrPayload.VERSION)
                val session = hello.getString("sessionId")
                val tracker = Protocol.SequenceTracker()
                tracker.reset(session)
                var seq = 0
                fun send(type: String, payload: JSONObject = JSONObject()) {
                    if (!running.get()) return
                    val obj = Protocol.makeMessage(type, payload, session, ++seq, config.key)
                    output.write(Protocol.encodeLine(obj).toByteArray(Charsets.UTF_8))
                    output.flush()
                }

                send("pair_request", JSONObject().put("protocol", QrPayload.VERSION))
                val approval = readHandshake()
                if (approval.optString("type") == "error") {
                    throw PairingRejected(
                        if (approval.getJSONObject("payload").optString("code") == "clock") {
                            "Set automatic time on both devices and reconnect."
                        } else "Pairing expired or changed. Scan a new laptop QR.",
                    )
                }
                require(approval.getString("type") == "pair_approval" && approval.getInt("seq") == 2)
                require(Protocol.verify(approval, config.key, session) && tracker.check(approval))
                val data = approval.getJSONObject("payload")
                val enroll = !config.enrolled
                require(data.opt("enroll") == enroll && data.optInt("protocol") == QrPayload.VERSION)
                if (enroll) {
                    config = QrConfig(config.host, config.port, config.pin, Protocol.enrolledCredential(config.key, session))
                }
                if (!running.get()) return
                events.paired(config, "Laptop", enroll)
                retryDelay = 500
                deadline = now() + Protocol.HEARTBEAT_TIMEOUT_MS
                var lastCapabilities = ""
                var lastHeartbeat = now()
                var remoteName = ""
                var route = Route()
                val timing = InputTiming()
                var windowStart = now()
                var count = 0
                var lastMoveAck = 0L
                fun capabilities(force: Boolean) {
                    val caps = events.capabilities()
                    val fingerprint = caps.toString()
                    if (!force && lastCapabilities == fingerprint) return
                    lastCapabilities = fingerprint
                    send("capabilities", JSONObject().put("capabilities", caps))
                }
                capabilities(true)
                while (running.get()) {
                    val line = reader.read()
                    val current = now()
                    if (current > deadline) throw SocketTimeoutException()
                    if (current - lastHeartbeat >= Protocol.HEARTBEAT_INTERVAL_MS) {
                        send("heartbeat")
                        capabilities(false)
                        lastHeartbeat = current
                    }
                    if (line == null) continue
                    val obj = Protocol.decodeLine(line, config.key)
                    require(obj.getInt("v") == Protocol.VERSION && Protocol.verify(obj, config.key, session))
                    require(tracker.check(obj))
                    deadline = current + Protocol.HEARTBEAT_TIMEOUT_MS
                    val type = obj.getString("type")
                    val payload = obj.getJSONObject("payload")
                    when (type) {
                        "heartbeat" -> {
                            val sent = payload.getLong("echoMonoNs")
                            timing.observe(sent)
                            send("heartbeat", JSONObject().put("echoMonoNs", sent))
                        }
                        "capabilities_request" -> {
                            val name = payload.optString("deviceName").filterNot { it.isISOControl() }.take(48)
                            if (remoteName != name && name.isNotBlank()) {
                                remoteName = name
                                events.paired(config, name, false)
                            }
                            capabilities(false)
                        }
                        "mode" -> {
                            timing.observe(payload.getLong("tSendMonoNs"))
                            val requested = Route.requested(payload)
                            val accepted = events.route(requested, payload.optJSONObject("preferences"))
                            route = if (accepted) requested else Route()
                            send("ack", JSONObject().put("echoType", "mode")
                                .put("routeId", requested.id).put("accepted", accepted))
                        }
                        "input" -> {
                            if (current - windowStart >= 1000) {
                                count = 0
                                windowStart = current
                            }
                            require(++count <= 500 && route.permits(payload))
                            val deadlineNs = timing.deadlineNs(payload)
                            if (deadlineNs == null) {
                                if (payload.getString("action") == "move") continue
                                // A late press or release can click the wrong target.
                                // Drop the whole route and require a fresh switch.
                                throw SocketTimeoutException("Stale input")
                            }
                            events.input(payload, deadlineNs)
                            if (payload.optString("action") != "move" || current - lastMoveAck >= 250) {
                                lastMoveAck = current
                                send("ack", JSONObject().put("echoType", "input")
                                    .put("tInputMonoNs", payload.optLong("tSendMonoNs")))
                            }
                        }
                        "release_all" -> {
                            route = Route()
                            events.route(route, null)
                        }
                        "disconnect" -> {
                            running.set(false)
                            return
                        }
                        else -> throw IllegalArgumentException("Unexpected message type")
                    }
                }
            }
        }
    }

    private class PairingRejected(val reason: String) : Exception()
}

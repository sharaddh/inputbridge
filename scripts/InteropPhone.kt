// Runs the real Android network client on the JVM. No platform permissions are used.
import com.inputbridge.android.net.BridgeClient
import com.inputbridge.android.net.LaptopTrust
import com.inputbridge.android.net.Route
import com.inputbridge.android.qr.QrConfig
import com.inputbridge.android.qr.QrPayload
import org.json.JSONObject
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.security.cert.CertificateException
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import javax.net.ssl.SSLHandshakeException

fun main() {
    val qr = QrPayload.parse(readLine())
    val config = if (qr.hotspot != null) qr else QrConfig("127.0.0.1", qr.port, qr.pin, qr.key)
    val otherPin = qr.pin.copyOf().also { it[0] = (it[0].toInt() xor 1).toByte() }
    val initial = if (config.hotspot != null) {
        ServerSocket().use {
            it.reuseAddress = true
            it.soTimeout = 4000
            it.bind(InetSocketAddress(config.hotspot, config.port))
            it.accept().also { peer -> check(peer.inetAddress.hostAddress == config.host) }
        }
    } else Socket(config.host, config.port)
    initial.use { raw ->
        raw.soTimeout = 4000
        try {
            LaptopTrust(otherPin).connect(raw, config.host, config.port).close()
            error("Accepted an unrelated certificate")
        } catch (error: SSLHandshakeException) {
            check(generateSequence<Throwable>(error) { it.cause }.any { it is CertificateException })
        }
    }
    println("Rejected a mismatched laptop certificate.")
    val done = CountDownLatch(1)
    var activations = 0
    var moves = 0
    var released = false
    var enrolled = 0
    var nameVerified = false
    var lastX = -1.0
    var clicks = 0
    val wheel = mutableListOf<Int>()
    val letters = mutableListOf<String>()
    val shortcuts = mutableListOf<Int>()
    val client = BridgeClient(config, object : BridgeClient.Events {
        override fun connecting(message: String) = Unit
        override fun paired(config: QrConfig, name: String, newlyEnrolled: Boolean) {
            check(config.hotspot == qr.hotspot)
            if (newlyEnrolled) enrolled++
            if (name == "Laptop / कार्यालय") nameVerified = true
        }
        override fun stopped(message: String) {
            println(message)
            done.countDown()
        }
        override fun capabilities() = JSONObject().put("accessibility", true).put("ime", true)
            .put("pointerMove", true).put("pointerRateHz", 120).put("deviceName", "Phone / téléphone")
        override fun route(request: Route, preferences: JSONObject?): Boolean {
            if (request.active) {
                activations++
                check(request.keyboard && request.mouse == (activations == 1))
                if (request.mouse) {
                    check(preferences?.getString("middleButtonAction") == "recents")
                    check(preferences.getDouble("scrollSensitivity") == 1.25)
                } else check(released && preferences == null)
            } else if (activations > 0) released = true
            return true
        }
        override fun input(payload: JSONObject, deadlineNs: Long) {
            check(System.nanoTime() <= deadlineNs)
            if (payload.getString("kind") == "pointer") {
                val x = payload.getDouble("x")
                check(activations == 1 && x >= lastX)
                lastX = x
                when (payload.getString("action")) {
                    "move" -> moves++
                    "wheel" -> {
                        check(!payload.getBoolean("horizontal"))
                        wheel.add(payload.getInt("delta"))
                    }
                    "down", "up" -> {
                        check(x == 1.0 && payload.getDouble("y") == 0.0 && payload.getString("button") == "left")
                        check(payload.getString("action") == if (clicks == 0) "down" else "up")
                        clicks++
                    }
                    else -> error("unexpected action")
                }
            } else {
                val vk = payload.getInt("vk")
                when (vk) {
                    65 -> {
                        check(payload.getBoolean("shift") == letters.isNotEmpty())
                        letters.add(payload.getString("char"))
                        return
                    }
                    67, 86 -> check(payload.getBoolean("ctrl"))
                    9 -> check(payload.getBoolean("alt"))
                    91 -> check(!payload.optBoolean("win"))
                    69 -> {
                        check(payload.getString("char") == "é")
                        check(shortcuts == listOf(67, 86, 9, 91))
                        check(letters == listOf("A", "a"))
                        check(wheel == listOf(120, -120))
                        check(clicks == 2 && moves > 0)
                        println("phase $activations")
                        return
                    }
                    else -> error("unexpected key")
                }
                shortcuts.add(vk)
            }
        }
    })
    client.start()
    check(done.await(30, TimeUnit.SECONDS))
    client.stop()
    check(activations == 2 && released && nameVerified && enrolled == 1)
    println("Verified enrollment, input, release and reconnect. Received $moves movement updates.")
}

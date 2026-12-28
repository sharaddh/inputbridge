package com.inputbridge.android.net

import com.inputbridge.android.qr.QrConfig
import java.io.IOException
import java.net.ConnectException
import java.net.NoRouteToHostException
import java.net.SocketTimeoutException

/** A failed first scan and a dropped live session need different recovery advice. */
internal class ConnectionRetry {
    enum class Phase { DIALING, VERIFYING, CONNECTED }
    data class Decision(val message: String, val delayMs: Long?)

    var phase = Phase.DIALING
    private var failures = 0

    fun connected() {
        phase = Phase.CONNECTED
        failures = 0
    }

    fun failure(config: QrConfig, error: IOException): Decision {
        // Never include the socket exception text, QR data or credentials in logs.
        val address = "${config.host}:${config.port}"
        val problem = when {
            phase == Phase.CONNECTED -> "Lost the connection to $address."
            phase == Phase.VERIFYING -> "Reached $address, but setup was interrupted."
            config.hotspot != null -> "Waiting for ${config.host} on ${config.hotspot}:${config.port}."
            error is NoRouteToHostException -> "No network route to $address."
            error is SocketTimeoutException -> "No reply from $address."
            error is ConnectException -> "Could not open a connection to $address."
            else -> "Could not reach $address."
        }
        val help = when {
            phase == Phase.CONNECTED -> "Check that the laptop is still on the same Wi-Fi or hotspot."
            phase == Phase.VERIFYING -> "Check both clocks and the QR code."
            config.hotspot != null -> "Use Phone hotspot on the laptop and keep the hotspot on."
            error is SocketTimeoutException ->
                "Check the laptop firewall on TCP ${config.port}. Sharing this phone’s Wi-Fi? Choose Phone hotspot on the laptop."
            error is NoRouteToHostException -> "Join the same Wi-Fi or connect the laptop to this phone’s hotspot."
            error is ConnectException -> "Check that InputBridge is listening at this address."
            else -> "Check local network access and the laptop’s Wi-Fi address."
        }
        val limit = if (config.enrolled) 12 else 5
        failures++
        if (failures >= limit) {
            val next = if (config.enrolled) {
                "Reconnect or scan a new QR if the address changed."
            } else {
                "Create a new QR on the laptop and scan it."
            }
            return Decision("$problem $help $next", null)
        }
        val delay = (500L shl (failures - 1)).coerceAtMost(5000L)
        return Decision("$problem $help Retrying (${failures + 1}/$limit)…", delay)
    }
}

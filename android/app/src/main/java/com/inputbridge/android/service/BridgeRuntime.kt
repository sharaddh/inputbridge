package com.inputbridge.android.service

import android.Manifest
import android.app.Application
import android.app.KeyguardManager
import android.content.ComponentName
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import androidx.core.content.ContextCompat
import com.inputbridge.android.ime.BridgeIme
import com.inputbridge.android.ime.EditorKeys
import com.inputbridge.android.ime.Navigation
import com.inputbridge.android.net.BridgeClient
import com.inputbridge.android.net.Route
import com.inputbridge.android.qr.QrConfig
import com.inputbridge.android.settings.PairingStore
import com.inputbridge.android.settings.SettingsStore
import org.json.JSONObject
import java.util.ArrayDeque
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

object BridgeRuntime {
    enum class LinkState { STOPPED, CONNECTING, PAIRED, CONNECTED }

    data class Status(
        val link: LinkState = LinkState.STOPPED,
        val message: String = "Scan a laptop QR to get started.",
        val remoteName: String = "",
        val route: Route = Route(),
    ) {
        val paired get() = link == LinkState.PAIRED || link == LinkState.CONNECTED
    }

    private lateinit var app: Application
    private lateinit var storage: PairingStore
    private val storageWorker = Executors.newSingleThreadExecutor()
    private val listeners = CopyOnWriteArrayList<(Status) -> Unit>()
    private val ui = Handler(Looper.getMainLooper())
    private val pendingNotification = AtomicBoolean()
    private val logBuffer = ArrayDeque<String>()
    private var client: BridgeClient? = null
    private var generation = 0L
    // A normal disconnect must not discard an in-flight save. Only replacing
    // or forgetting a pairing invalidates the previous storage callback.
    private var pairingGeneration = 0L
    @Volatile var status = Status()
        private set
    @Volatile var hasPairing = false
        private set
    @Volatile var preferences: JSONObject? = null
        private set

    @Synchronized fun init(context: Context) {
        if (::app.isInitialized) return
        app = context.applicationContext as Application
        SettingsStore.init(app)
        storage = PairingStore(app)
        hasPairing = storage.hasPairing
        if (hasPairing) status = Status(message = "Reconnect to your saved laptop or scan a new QR.")
    }

    fun networkAllowed(context: Context): Boolean = Build.VERSION.SDK_INT < 37 ||
        ContextCompat.checkSelfPermission(context, Manifest.permission.ACCESS_LOCAL_NETWORK) ==
            PackageManager.PERMISSION_GRANTED

    @Synchronized fun connect(context: Context, qr: QrConfig? = null) {
        init(context)
        if (!networkAllowed(app)) {
            stopClient("Allow local network access to connect.")
            return
        }
        if (qr == null && !hasPairing) {
            log("Scan a laptop QR to connect.")
            return
        }
        detach()
        val owner = generation
        publish(Status(LinkState.CONNECTING, "Connecting to laptop…"))
        try {
            BridgeForegroundService.start(context, owner)
        } catch (_: RuntimeException) {
            stopClient("Could not start the connection. Open InputBridge and try again.")
            return
        }
        storageWorker.execute {
            val config = qr ?: runCatching { storage.read() }.getOrNull()
            synchronized(this) {
                if (owner != generation) return@synchronized
                if (config == null) {
                    stopClient("Could not open the saved pairing. Scan a new QR.")
                } else {
                    val bridge = BridgeClient(config, Session(owner))
                    client = bridge
                    bridge.start()
                }
            }
        }
    }

    // All lifecycle changes take this object's monitor. A late callback from
    // an old socket cannot overwrite a new pairing or reactivate a route.
    private class Session(private val owner: Long) : BridgeClient.Events {
        override fun connecting(message: String) = synchronized(BridgeRuntime) {
            if (generation == owner) publish(Status(LinkState.CONNECTING, message))
        }

        override fun paired(config: QrConfig, name: String, newlyEnrolled: Boolean) {
            synchronized(BridgeRuntime) {
                if (generation != owner) return
                if (newlyEnrolled) {
                    val pairing = ++pairingGeneration
                    storageWorker.execute {
                        val saved = runCatching { storage.save(config) }.isSuccess
                        if (!saved) runCatching { storage.clear() }
                        synchronized(BridgeRuntime) {
                            if (pairingGeneration == pairing) {
                                hasPairing = saved
                                if (!saved && generation == owner) {
                                    log("Could not save the laptop. Scan a new QR next time.")
                                }
                                notifyUi()
                            }
                        }
                    }
                }
                if (!status.paired) {
                    publish(Status(LinkState.PAIRED, "Connected. Switch input from the laptop.", name))
                } else if (status.remoteName != name) {
                    publish(status.copy(remoteName = name))
                }
            }
        }

        override fun stopped(message: String) = synchronized(BridgeRuntime) {
            if (generation == owner) stopClient(message)
        }

        override fun capabilities(): JSONObject {
            if (!networkAllowed(app)) throw SecurityException()
            return BridgeRuntime.capabilities()
        }

        override fun route(request: Route, preferences: JSONObject?): Boolean = synchronized(BridgeRuntime) {
            if (generation != owner || !status.paired) return false
            val service = InputAccessibilityService.instance
            val accepted = !request.active || (!locked() &&
                (!request.keyboard || keyboardSelected()) && (!request.mouse || service?.pointerReady == true))
            val route = if (accepted) request else Route()
            BridgeRuntime.preferences = if (route.mouse) preferences else null
            val message = when {
                !accepted -> "Check keyboard and accessibility setup, then switch again."
                route.keyboard && route.mouse -> "Laptop keyboard and mouse are active."
                route.keyboard -> "Laptop keyboard is active."
                route.mouse -> "Laptop mouse is active."
                else -> "Input is on the laptop."
            }
            publish(status.copy(link = if (route.active) LinkState.CONNECTED else LinkState.PAIRED,
                route = route, message = message))
            service?.setRoute(route)
            accepted
        }

        override fun input(payload: JSONObject, deadlineNs: Long) {
            val route = synchronized(BridgeRuntime) {
                if (generation != owner) return
                status.route
            }
            if (payload.optString("kind") == "pointer") {
                if (route.mouse) InputAccessibilityService.instance?.handle(payload, route, deadlineNs)
            } else if (route.keyboard && payload.optString("action") == "down") {
                ui.post {
                    if (status.route !== route || locked()) return@post
                    if (System.nanoTime() > deadlineNs) {
                        synchronized(BridgeRuntime) {
                            if (status.route === route) stopClient("Input delayed. Reconnect to continue.")
                        }
                        return@post
                    }
                    val editor = BridgeIme.instance?.editor()
                    val nav = Navigation.forKey(payload, editor != null)
                    val service = InputAccessibilityService.instance
                    if (nav != null && service != null) {
                        if (!payload.optBoolean("repeat")) service.navigate(nav, route)
                    } else if (editor != null && (nav == null || payload.optInt("vk") == 27)) {
                        EditorKeys.apply(editor, payload)
                    }
                }
            }
        }
    }

    private fun detach() {
        generation++
        val old = client
        client = null
        preferences = null
        status = Status()
        InputAccessibilityService.instance?.setRoute(status.route)
        old?.stop()
    }

    @Synchronized fun stopClient(message: String = "Disconnected") {
        detach()
        publish(Status(message = message))
    }

    @Synchronized fun serviceStopped(owner: Long) {
        // Android may destroy a service that requested stopSelf just before
        // the user pressed Reconnect. Only its own session can be stopped.
        if (generation == owner && status.link != LinkState.STOPPED) stopClient()
    }

    @Synchronized fun keyboardChanged() {
        if (status.route.keyboard && !keyboardSelected()) {
            stopClient("Keyboard changed. Select InputBridge and reconnect to type.")
        } else {
            invalidateCapabilities()
        }
    }

    @Synchronized fun revoke() {
        stopClient("Laptop forgotten. Scan a new QR to pair.")
        val pairing = ++pairingGeneration
        hasPairing = false
        storageWorker.execute {
            if (runCatching { storage.clear() }.isFailure) {
                synchronized(BridgeRuntime) {
                    if (pairingGeneration == pairing) {
                        hasPairing = storage.hasPairing
                        log("Could not finish removing the pairing. Revoke access on the computer too.")
                    }
                }
            }
        }
        notifyUi()
    }

    fun addListener(listener: (Status) -> Unit) {
        listeners.addIfAbsent(listener)
        listener(status)
    }

    fun removeListener(listener: (Status) -> Unit) {
        listeners.remove(listener)
    }

    private fun publish(next: Status) {
        if (next.message != status.message && logBuffer.peekLast() != next.message) {
            logBuffer.addLast(next.message)
            while (logBuffer.size > 120) logBuffer.removeFirst()
        }
        status = next
        notifyUi()
    }

    private fun notifyUi() {
        if (pendingNotification.compareAndSet(false, true)) {
            ui.post {
                pendingNotification.set(false)
                val snapshot = status
                listeners.forEach { it(snapshot) }
            }
        }
    }

    @Synchronized fun log(line: String) = publish(status.copy(message = line))

    @Synchronized fun logs(): List<String> = logBuffer.toList()

    fun invalidateCapabilities() = notifyUi()

    fun locked(): Boolean = app.getSystemService(KeyguardManager::class.java)?.isDeviceLocked == true

    private fun keyboardSelected(): Boolean {
        val selected = Settings.Secure.getString(app.contentResolver, Settings.Secure.DEFAULT_INPUT_METHOD)
        return selected?.let(ComponentName::unflattenFromString)?.packageName == app.packageName
    }

    fun capabilities(): JSONObject {
        val service = InputAccessibilityService.instance
        val unlocked = !locked()
        val pointer = service?.pointerReady == true && unlocked
        val keyboard = keyboardSelected() && unlocked
        val screen = app.resources.displayMetrics
        return JSONObject()
            .put("accessibility", service != null)
            .put("locked", !unlocked)
            .put("ime", keyboard)
            .put("pointerTap", pointer)
            .put("pointerSwipe", pointer)
            .put("pointerMove", pointer)
            .put("mouseButtons", false)
            .put("scroll", pointer)
            .put("text", keyboard)
            .put("keyEvents", unlocked && (service != null || keyboard))
            .put("pointerRateHz", SettingsStore.pointerRateHz)
            .put("deviceName", SettingsStore.deviceName)
            .put("screenWidth", screen.widthPixels)
            .put("screenHeight", screen.heightPixels)
    }
}

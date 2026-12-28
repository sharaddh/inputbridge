package com.inputbridge.android.service

import android.accessibilityservice.AccessibilityService
import android.content.Context
import android.content.res.Configuration
import android.graphics.PixelFormat
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import android.provider.Settings
import android.view.Choreographer
import android.view.Gravity
import android.view.View
import android.view.ViewConfiguration
import android.view.WindowManager
import android.view.accessibility.AccessibilityEvent
import com.inputbridge.android.ime.Navigation
import com.inputbridge.android.input.CoordinateMapper
import com.inputbridge.android.input.CursorRenderer
import com.inputbridge.android.input.GestureQueue
import com.inputbridge.android.input.LatestPoint
import com.inputbridge.android.input.Pixel
import com.inputbridge.android.input.PointerMetrics
import com.inputbridge.android.input.PointerOptions
import com.inputbridge.android.input.PointerSample
import com.inputbridge.android.net.Route
import com.inputbridge.android.settings.SettingsStore
import org.json.JSONObject
import java.lang.ref.WeakReference
import kotlin.math.hypot

class InputAccessibilityService : AccessibilityService() {
    private data class Press(val point: Pixel, val time: Long)

    private val main = Handler(Looper.getMainLooper())
    private val metrics = PointerMetrics()
    private val pending = LatestPoint()
    private val pressed = mutableMapOf<String, Press>()
    private lateinit var choreographer: Choreographer
    private val gestures = GestureQueue(this, metrics) { current(it) && !BridgeRuntime.locked() }
    private lateinit var manager: WindowManager
    private lateinit var mapper: CoordinateMapper
    private lateinit var options: PointerOptions
    private lateinit var power: PowerManager
    private var cursor: CursorRenderer? = null
    private var latest = PointerSample(0.5f, 0.5f, 0L)
    private var lastWakeCheck = 0L
    @Volatile private var route = Route()
    @Volatile private var geometryVersion = 0L
    private var prepared: Route? = null
    @Volatile var pointerReady = false
        private set

    private val frame = Choreographer.FrameCallback {
        val owner = route
        val sample = synchronized(this) {
            if (prepared === owner) pending.take() else null
        } ?: return@FrameCallback
        if (!current(owner) || sample.receivedNs < latest.receivedNs) return@FrameCallback
        val now = System.nanoTime()
        if (now > sample.deadlineNs) {
            metrics.stale()
        } else {
            wakeIfNeeded()
            move(sample)
            metrics.frame((now - sample.receivedNs) / 1_000_000L)
        }
    }

    override fun onCreate() {
        super.onCreate()
        BridgeRuntime.init(this)
        choreographer = Choreographer.getInstance()
        manager = getSystemService(Context.WINDOW_SERVICE) as WindowManager
        power = getSystemService(Context.POWER_SERVICE) as PowerManager
        mapper = CoordinateMapper(this)
        options = PointerOptions.load(null)
    }

    override fun onServiceConnected() {
        super.onServiceConnected()
        reference = WeakReference(this)
        installCursor()
        setRoute(BridgeRuntime.status.route)
        BridgeRuntime.invalidateCapabilities()
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) = Unit

    override fun onInterrupt() {
        cancelPending()
        if (route.mouse) BridgeRuntime.stopClient("Accessibility interrupted. Reconnect to continue.")
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        geometryVersion++
        cancelPending()
        removeCursor()
        installCursor()
        refreshCursor()
    }

    override fun onDestroy() {
        if (instance === this) {
            reference.clear()
            if (route.mouse) BridgeRuntime.stopClient("Accessibility stopped. Enable it before reconnecting.")
        }
        route = Route()
        cancelPending()
        main.removeCallbacksAndMessages(null)
        removeCursor()
        BridgeRuntime.invalidateCapabilities()
        super.onDestroy()
    }

    private fun cancelPending() {
        choreographer.removeFrameCallback(frame)
        pending.take()
        pressed.clear()
        gestures.clear()
    }

    private fun current(owner: Route) = owner.mouse && route === owner &&
        BridgeRuntime.status.route === owner && instance === this

    @Synchronized fun setRoute(request: Route) {
        route = request
        prepared = null
        pending.take()
        main.post {
            if (route !== request || instance !== this) return@post
            choreographer.removeFrameCallback(frame)
            gestures.clear()
            pressed.clear()
            configureCursor()
            // A fast first move can arrive before this UI task runs. Keep
            // that point, and display it with the new route's settings.
            synchronized(this) {
                if (current(request)) {
                    prepared = request
                    if (pending.hasPoint()) choreographer.postFrameCallback(frame)
                }
            }
        }
    }

    fun refreshCursor() {
        main.post {
            if (instance !== this) return@post
            if (cursor == null) installCursor()
            configureCursor()
        }
    }

    private fun configureCursor() {
        mapper.refresh(cursor?.rootWindowInsets)
        options = PointerOptions.load(BridgeRuntime.preferences)
        cursor?.apply {
            configure(options)
            val active = current(route)
            visibility = if (active) View.VISIBLE else View.GONE
            val params = layoutParams as WindowManager.LayoutParams
            val requested = if (active) minOf(route.pointerRateHz, SettingsStore.pointerRateHz) else 0
            val display = display
            val rate = if (requested > 60 && display != null) {
                val mode = display.mode
                display.supportedModes.asSequence()
                    .filter { it.physicalWidth == mode.physicalWidth && it.physicalHeight == mode.physicalHeight }
                    .map { it.refreshRate }
                    .filter { it > 61f && it <= requested + 0.5f }
                    .maxOrNull() ?: 0f
            } else 0f
            if (params.preferredRefreshRate != rate) {
                params.preferredRefreshRate = rate
                // This is a display hint. Only change the window at route or settings changes.
                runCatching { manager.updateViewLayout(this, params) }
            }
        }
        if (current(route)) move(latest)
    }

    /** Network thread. A high-rate move stream owns one slot and one display callback. */
    @Synchronized fun handle(payload: JSONObject, owner: Route, deadlineNs: Long) {
        if (!current(owner)) return
        val sample = PointerSample(payload.getDouble("x").toFloat(), payload.getDouble("y").toFloat(),
            System.nanoTime(), deadlineNs)
        val action = payload.getString("action")
        if (action == "move") {
            metrics.received()
            if (pending.offer(sample)) {
                metrics.queueDepth(1)
                if (prepared === owner) choreographer.postFrameCallback(frame)
            } else metrics.coalesced()
            return
        }
        val geometry = geometryVersion
        main.post {
            if (geometry != geometryVersion || !current(owner) || BridgeRuntime.locked()) return@post
            if (System.nanoTime() > sample.deadlineNs) {
                pressed.clear()
                metrics.stale()
                return@post
            }
            wakeIfNeeded()
            val point = move(sample)
            val button = payload.optString("button")
            when (action) {
                "down" -> pressed[button] = Press(point, payload.getLong("tCaptureMonoNs"))
                "up" -> {
                    val press = pressed.remove(button) ?: return@post
                    click(owner, button, press, point, payload.getLong("tCaptureMonoNs"), deadlineNs)
                }
                "wheel" -> {
                    val nativeHorizontal = payload.optBoolean("horizontal")
                    val horizontal = nativeHorizontal || payload.optBoolean("shift")
                    val delta = payload.getInt("delta") * options.direction * if (nativeHorizontal) -1 else 1
                    gestures.wheel(owner, deadlineNs, point, delta, horizontal, mapper.area, options.sensitivity)
                }
            }
        }
    }

    private fun move(sample: PointerSample): Pixel {
        val point = mapper.area.point(sample.x, sample.y, options.offsetX, options.offsetY)
        if (sample.receivedNs >= latest.receivedNs) {
            latest = sample
            cursor?.move(point)
        }
        return point
    }

    private fun click(owner: Route, button: String, press: Press, point: Pixel, time: Long, deadlineNs: Long) {
        when (button) {
            "left" -> {
                val duration = (time - press.time) / 1_000_000L
                val distance = hypot((point.x - press.point.x).toDouble(), (point.y - press.point.y).toDouble())
                if (distance > ViewConfiguration.get(this).scaledTouchSlop) {
                    gestures.swipe(owner, deadlineNs, press.point, point, duration.coerceIn(70L, 300L))
                } else {
                    cursor?.click(point)
                    val longPress = ViewConfiguration.getLongPressTimeout().toLong()
                    gestures.tap(owner, deadlineNs, point, if (duration >= longPress) longPress + 80L else 42L)
                }
            }
            "right" -> when (options.right) {
                "back" -> global(GLOBAL_ACTION_BACK)
                "context", "context_menu" -> gestures.tap(owner, deadlineNs, point,
                    ViewConfiguration.getLongPressTimeout() + 100L)
            }
            "middle" -> when (options.middle) {
                "recents" -> global(GLOBAL_ACTION_RECENTS)
                "home" -> global(GLOBAL_ACTION_HOME)
            }
            "back" -> global(GLOBAL_ACTION_BACK)
            "forward" -> global(GLOBAL_ACTION_RECENTS)
        }
    }

    fun navigate(action: Navigation, owner: Route) {
        if (!owner.keyboard || route !== owner || BridgeRuntime.status.route !== owner) return
        wakeIfNeeded()
        val command = when (action) {
            Navigation.BACK -> GLOBAL_ACTION_BACK
            Navigation.HOME -> GLOBAL_ACTION_HOME
            Navigation.RECENTS -> GLOBAL_ACTION_RECENTS
            Navigation.NOTIFICATIONS -> GLOBAL_ACTION_NOTIFICATIONS
            Navigation.QUICK_SETTINGS -> GLOBAL_ACTION_QUICK_SETTINGS
            else -> {
                if (Build.VERSION.SDK_INT < 33) return
                when (action) {
                    Navigation.LEFT -> GLOBAL_ACTION_DPAD_LEFT
                    Navigation.RIGHT -> GLOBAL_ACTION_DPAD_RIGHT
                    Navigation.UP -> GLOBAL_ACTION_DPAD_UP
                    Navigation.DOWN -> GLOBAL_ACTION_DPAD_DOWN
                    Navigation.SELECT -> GLOBAL_ACTION_DPAD_CENTER
                    else -> return
                }
            }
        }
        global(command)
    }

    private fun global(action: Int) {
        if (performGlobalAction(action)) metrics.gesture()
    }

    @Suppress("DEPRECATION")
    private fun wakeIfNeeded() {
        // Check once per second at most. Never wake a locked, secured device.
        val now = SystemClock.elapsedRealtime()
        if (now - lastWakeCheck < 1000) return
        lastWakeCheck = now
        if (power.isInteractive || BridgeRuntime.locked()) return
        runCatching {
            power.newWakeLock(PowerManager.SCREEN_BRIGHT_WAKE_LOCK or PowerManager.ACQUIRE_CAUSES_WAKEUP,
                "InputBridge:InputWake").acquire(2500L)
        }
    }

    fun pointerStats(): Map<String, Any> {
        val area = mapper.area
        return metrics.snapshot() + ("usable_bounds" to
            "${area.left},${area.top},${area.right},${area.bottom}")
    }

    private fun installCursor() {
        if (cursor != null) return
        val types = mutableListOf(WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY)
        if (Settings.canDrawOverlays(this)) types.add(WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY)
        for (type in types) {
            val view = CursorRenderer(this).apply {
                visibility = View.GONE
                importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
                setOnApplyWindowInsetsListener { source, insets ->
                    if (cursor === source) {
                        val previous = mapper.area
                        mapper.refresh(insets)
                        if (mapper.area != previous) {
                            geometryVersion++
                            pressed.clear()
                            gestures.clear()
                            if (current(route)) move(latest)
                        }
                    }
                    insets
                }
            }
            val params = WindowManager.LayoutParams(
                WindowManager.LayoutParams.MATCH_PARENT,
                WindowManager.LayoutParams.MATCH_PARENT,
                type,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
                    WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE or
                    WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN or
                    WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS,
                PixelFormat.TRANSLUCENT,
            ).apply {
                gravity = Gravity.TOP or Gravity.START
                if (type == WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY) alpha = 0.75f
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                    setFitInsetsTypes(0)
                    layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_ALWAYS
                } else if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                    layoutInDisplayCutoutMode = WindowManager.LayoutParams.LAYOUT_IN_DISPLAY_CUTOUT_MODE_SHORT_EDGES
                }
            }
            if (runCatching { manager.addView(view, params) }.isSuccess) {
                cursor = view
                pointerReady = true
                BridgeRuntime.invalidateCapabilities()
                return
            }
        }
        BridgeRuntime.log("Cursor unavailable. Check the optional overlay permission.")
    }

    private fun removeCursor() {
        pointerReady = false
        cursor?.let { runCatching { manager.removeViewImmediate(it) } }
        cursor = null
    }

    companion object {
        @Volatile private var reference = WeakReference<InputAccessibilityService>(null)
        val instance: InputAccessibilityService? get() = reference.get()
    }
}

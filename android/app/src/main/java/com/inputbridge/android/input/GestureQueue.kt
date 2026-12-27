package com.inputbridge.android.input

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.graphics.Path
import android.os.Handler
import android.os.Looper
import com.inputbridge.android.net.Route
import java.util.ArrayDeque

/** Dispatching another accessibility gesture cancels the previous one. Serialize taps
 * and swipes, merging only adjacent wheel ticks on the same axis and route. */
class GestureQueue(
    private val service: AccessibilityService,
    private val metrics: PointerMetrics,
    private val isCurrent: (Route) -> Boolean,
) {
    private data class Gesture(
        val route: Route,
        val deadlineNs: Long,
        val start: Pixel,
        val end: Pixel = start,
        val duration: Long = 42L,
        val wheel: Int = 0,
        val horizontal: Boolean = false,
        val area: UsableArea? = null,
        val sensitivity: Float = 1f,
    )

    private val queue = ArrayDeque<Gesture>()
    private val handler = Handler(Looper.getMainLooper())
    private var active: Gesture? = null
    private val next = Runnable { dispatchNext() }
    private val timeout = Runnable {
        if (active != null) {
            metrics.stale()
            finish()
        }
    }

    fun clear() {
        handler.removeCallbacks(next)
        handler.removeCallbacks(timeout)
        active = null
        queue.clear()
    }

    fun tap(route: Route, deadlineNs: Long, point: Pixel, duration: Long = 42) =
        add(Gesture(route, deadlineNs, point, duration = duration))

    fun swipe(route: Route, deadlineNs: Long, start: Pixel, end: Pixel, duration: Long) =
        add(Gesture(route, deadlineNs, start, end, duration))

    fun wheel(route: Route, deadlineNs: Long, point: Pixel, delta: Int, horizontal: Boolean,
              area: UsableArea, sensitivity: Float) {
        val prev = queue.peekLast()
        val merged = if (prev != null && prev.route === route && prev.wheel != 0 &&
            prev.deadlineNs >= System.nanoTime() && prev.horizontal == horizontal && (prev.wheel > 0) == (delta > 0)
        ) {
            queue.removeLast()
            prev.wheel + delta
        } else delta
        if (merged != 0) add(Gesture(route, deadlineNs, point, duration = 86L, wheel = merged.coerceIn(-360, 360),
            horizontal = horizontal, area = area, sensitivity = sensitivity))
    }

    private fun add(gesture: Gesture) {
        if (queue.size >= 16) {
            metrics.stale()
            return
        }
        queue.addLast(gesture)
        metrics.queueDepth(queue.size)
        dispatchNext()
    }

    private fun dispatchNext() {
        if (active != null) return
        while (!queue.isEmpty()) {
            val gesture = queue.removeFirst()
            if (!isCurrent(gesture.route) || System.nanoTime() > gesture.deadlineNs) {
                metrics.stale()
                continue
            }
            val (start, end) = if (gesture.wheel == 0) gesture.start to gesture.end
            else gesture.area?.scroll(gesture.start, gesture.wheel, gesture.horizontal, gesture.sensitivity) ?: continue
            val path = Path().apply {
                moveTo(start.x.toFloat(), start.y.toFloat())
                if (end != start) lineTo(end.x.toFloat(), end.y.toFloat())
            }
            val description = GestureDescription.Builder()
                .addStroke(GestureDescription.StrokeDescription(path, 0, gesture.duration)).build()
            val callback = object : AccessibilityService.GestureResultCallback() {
                override fun onCompleted(gestureDescription: GestureDescription) {
                    if (active === gesture) {
                        metrics.gesture()
                        finish()
                    }
                }

                override fun onCancelled(gestureDescription: GestureDescription) {
                    if (active === gesture) finish()
                }
            }
            active = gesture
            val dispatched = runCatching { service.dispatchGesture(description, callback, handler) }.getOrDefault(false)
            if (dispatched) {
                if (active === gesture) handler.postDelayed(timeout, gesture.duration + 300L)
                return
            }
            metrics.stale()
            active = null
        }
    }

    private fun finish() {
        handler.removeCallbacks(timeout)
        active = null
        handler.post(next)
    }
}

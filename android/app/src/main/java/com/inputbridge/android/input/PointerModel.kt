package com.inputbridge.android.input

import kotlin.math.abs
import kotlin.math.roundToInt

data class Pixel(val x: Int, val y: Int)

/** Right and bottom are exclusive, as in Android Rect. */
data class UsableArea(val left: Int, val top: Int, val right: Int, val bottom: Int) {
    fun point(x: Float, y: Float, dx: Int = 0, dy: Int = 0): Pixel {
        val lastX = (right - 1).coerceAtLeast(left)
        val lastY = (bottom - 1).coerceAtLeast(top)
        return Pixel(
            (left + (x.coerceIn(0f, 1f) * (lastX - left)).roundToInt() + dx).coerceIn(left, lastX),
            (top + (y.coerceIn(0f, 1f) * (lastY - top)).roundToInt() + dy).coerceIn(top, lastY),
        )
    }

    fun scroll(origin: Pixel, delta: Int, horizontal: Boolean, sensitivity: Float): Pair<Pixel, Pixel>? {
        val low = if (horizontal) left else top
        val high = (if (horizontal) right else bottom) - 1
        if (delta == 0 || high <= low) return null
        // A Windows detent is 120 units. Preserve high-resolution wheel deltas.
        val fraction = (abs(delta / 120f) * 0.14f * sensitivity).coerceIn(0.025f, 0.42f)
        val distance = ((high - low) * fraction).roundToInt().coerceAtLeast(1)
        val current = if (horizontal) origin.x else origin.y
        val start = if (delta > 0) current.coerceAtMost(high - distance)
                    else current.coerceAtLeast(low + distance)
        val end = if (delta > 0) start + distance else start - distance
        return if (horizontal) Pixel(start, origin.y) to Pixel(end, origin.y)
               else Pixel(origin.x, start) to Pixel(origin.x, end)
    }
}

data class PointerSample(val x: Float, val y: Float, val receivedNs: Long, val deadlineNs: Long = Long.MAX_VALUE)

/** Only the first producer after a frame schedules another display callback. */
class LatestPoint {
    private var latest: PointerSample? = null

    @Synchronized fun offer(point: PointerSample): Boolean {
        val schedule = latest == null
        latest = point
        return schedule
    }

    @Synchronized fun take(): PointerSample? = latest.also { latest = null }

    @Synchronized fun hasPoint(): Boolean = latest != null
}

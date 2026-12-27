package com.inputbridge.android.input

import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.Path
import android.os.SystemClock
import android.view.View
import androidx.core.graphics.withTranslation
import com.inputbridge.android.settings.SettingsStore

/** Shared by Settings, Home, and the service. All geometry is relative to the hotspot. */
class CursorGraphic(private val density: Float) {
    private val fill = Paint(Paint.ANTI_ALIAS_FLAG)
    private val outline = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeJoin = Paint.Join.ROUND
        strokeCap = Paint.Cap.ROUND
    }
    private val arrow = Path()
    private var style = SettingsStore.cursorStyle()
    private var size = 0f

    init {
        configure(style)
    }

    fun configure(value: SettingsStore.CursorStyle) {
        style = value
        size = value.sizeDp * density
        fill.color = value.fillColor
        outline.color = value.outlineColor
        outline.strokeWidth = value.outlineWidthDp * density
        if (value.shape == "crosshair") outline.strokeWidth = outline.strokeWidth.coerceAtLeast(1.5f * density)
        val width = if (value.shape == "compact") size * 0.72f else size
        arrow.reset()
        arrow.moveTo(0f, 0f)
        arrow.lineTo(0f, size * 0.8f)
        arrow.lineTo(width * 0.24f, size * 0.6f)
        arrow.lineTo(width * 0.44f, size * 0.96f)
        arrow.lineTo(width * 0.62f, size * 0.86f)
        arrow.lineTo(width * 0.43f, size * 0.5f)
        arrow.lineTo(width * 0.82f, size * 0.47f)
        arrow.close()
    }

    fun draw(canvas: Canvas, x: Float, y: Float) = canvas.withTranslation(
        x - style.hotspotX * size, y - style.hotspotY * size,
    ) {
        // Flip an arrow toward the screen interior without shifting the
        // calibrated hotspot. Centered dots and crosshairs remain symmetric.
        if (style.shape != "dot" && style.shape != "crosshair") {
            val pivotX = style.hotspotX * size
            val pivotY = style.hotspotY * size
            val flipX = x + size - pivotX >= width && pivotX < size / 2f
            val flipY = y + size - pivotY >= height && pivotY < size / 2f
            if (flipX || flipY) scale(if (flipX) -1f else 1f, if (flipY) -1f else 1f, pivotX, pivotY)
        }
        val half = size / 2f
        when (style.shape) {
            "dot" -> {
                val radius = (half - outline.strokeWidth / 2f).coerceAtLeast(1f)
                canvas.drawCircle(half, half, radius, fill)
                if (outline.strokeWidth > 0) canvas.drawCircle(half, half, radius, outline)
            }
            "crosshair" -> {
                canvas.drawLine(0f, half, size, half, outline)
                canvas.drawLine(half, 0f, half, size, outline)
                canvas.drawCircle(half, half, size / 8f, fill)
            }
            else -> {
                canvas.drawPath(arrow, fill)
                if (outline.strokeWidth > 0) canvas.drawPath(arrow, outline)
            }
        }
    }
}

/** A single non-touchable surface. Moving the cursor does not relayout a WindowManager window. */
class CursorRenderer(context: Context) : View(context) {
    private val density = resources.displayMetrics.density
    private val graphic = CursorGraphic(density)
    private val effect = Paint(Paint.ANTI_ALIAS_FLAG).apply { strokeWidth = 2f * density }
    private var point: Pixel? = null
    private val history = arrayOfNulls<Pixel>(6)
    private val times = LongArray(history.size)
    private var next = 0
    private var click: Pixel? = null
    private var clickTime = 0L
    private var trail = false
    private var ripple = false
    private val origin = IntArray(2)

    override fun onLayout(changed: Boolean, left: Int, top: Int, right: Int, bottom: Int) {
        super.onLayout(changed, left, top, right, bottom)
        getLocationOnScreen(origin)
        invalidate()
    }

    fun configure(options: PointerOptions) {
        graphic.configure(options.style)
        effect.color = options.style.fillColor
        trail = options.trail
        ripple = options.ripple
        point = null
        click = null
        history.fill(null)
        invalidate()
    }

    fun move(target: Pixel) {
        if (target == point) return
        if (trail) {
            history[next] = point
            times[next] = SystemClock.uptimeMillis()
            next = (next + 1) % history.size
        }
        point = target
        invalidate()
    }

    fun click(target: Pixel) {
        if (!ripple) return
        click = target
        clickTime = SystemClock.uptimeMillis()
        invalidate()
    }

    override fun onDraw(canvas: Canvas) {
        val target = point ?: return
        // Keep screen coordinates until draw time. The first point may
        // arrive before layout, or the system may reposition the overlay.
        val dx = origin[0].toFloat()
        val dy = origin[1].toFloat()
        var animate = false
        val now = SystemClock.uptimeMillis()
        if (trail) {
            effect.style = Paint.Style.FILL
            for (i in history.indices) {
                val previous = history[i] ?: continue
                val age = now - times[i]
                if (age >= 100) {
                    history[i] = null
                    continue
                }
                effect.alpha = (115 - age).toInt()
                canvas.drawCircle(previous.x - dx, previous.y - dy, 2.5f * density, effect)
                animate = true
            }
        }
        click?.let {
            val progress = (now - clickTime) / 210f
            if (progress < 1f) {
                effect.style = Paint.Style.STROKE
                effect.alpha = (220 * (1f - progress)).toInt().coerceIn(0, 255)
                canvas.drawCircle(it.x - dx, it.y - dy, (4f + 16f * progress) * density, effect)
                animate = true
            } else click = null
        }
        graphic.draw(canvas, target.x - dx, target.y - dy)
        if (animate) postInvalidateOnAnimation()
    }
}

package com.inputbridge.android.input

import android.content.Context
import android.os.Build
import android.util.DisplayMetrics
import android.view.WindowInsets
import android.view.WindowManager
import androidx.core.graphics.Insets

class CoordinateMapper(context: Context) {
    private val manager = context.getSystemService(Context.WINDOW_SERVICE) as WindowManager
    var area = UsableArea(0, 0, 1, 1)
        private set

    init {
        refresh()
    }

    @Suppress("DEPRECATION")
    fun refresh(overlayInsets: WindowInsets? = null) {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val metrics = runCatching { manager.currentWindowMetrics }.getOrNull()
            if (metrics != null) {
                val bounds = metrics.bounds
                val types = WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout()
                val insets = metrics.windowInsets.getInsetsIgnoringVisibility(types)
                area = UsableArea(bounds.left + insets.left, bounds.top + insets.top,
                    bounds.right - insets.right, bounds.bottom - insets.bottom)
                return
            }
        }
        val metrics = DisplayMetrics()
        manager.defaultDisplay.getRealMetrics(metrics)
        // Android 8–10 only supplies the system bar and cutout insets after
        // attaching the overlay. Stable insets exclude the software keyboard.
        var edges = overlayInsets?.let {
            Insets.of(it.stableInsetLeft, it.stableInsetTop, it.stableInsetRight, it.stableInsetBottom)
        } ?: Insets.NONE
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
            overlayInsets?.displayCutout?.let {
                edges = Insets.max(edges, Insets.of(it.safeInsetLeft, it.safeInsetTop,
                    it.safeInsetRight, it.safeInsetBottom))
            }
        }
        area = UsableArea(edges.left, edges.top, metrics.widthPixels - edges.right, metrics.heightPixels - edges.bottom)
    }
}

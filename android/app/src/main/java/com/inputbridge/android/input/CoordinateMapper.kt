package com.inputbridge.android.input

import android.content.Context
import android.os.Build
import android.util.DisplayMetrics
import android.view.WindowInsets
import android.view.WindowManager

class CoordinateMapper(context: Context) {
    private val manager = context.getSystemService(Context.WINDOW_SERVICE) as WindowManager
    var area = UsableArea(0, 0, 1, 1)
        private set

    init {
        refresh()
    }

    fun refresh() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val metrics = runCatching { manager.currentWindowMetrics }.getOrNull()
            if (metrics != null) {
                val bounds = metrics.bounds
                val types = WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout()
                val insets = metrics.windowInsets.getInsetsIgnoringVisibility(types)
                area = UsableArea(insets.left, insets.top, bounds.width() - insets.right, bounds.height() - insets.bottom)
                return
            }
        }
        val metrics = DisplayMetrics()
        @Suppress("DEPRECATION")
        manager.defaultDisplay.getRealMetrics(metrics)
        area = UsableArea(0, 0, metrics.widthPixels, metrics.heightPixels)
    }
}

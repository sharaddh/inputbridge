package com.inputbridge.android

import android.content.res.Configuration
import android.view.ViewGroup
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat

/** Preserve the layout's own padding while keeping controls clear of cutouts, bars and the keyboard. */
internal fun AppCompatActivity.showLayout(layout: Int) {
    WindowCompat.setDecorFitsSystemWindows(window, false)
    setContentView(layout)
    val root = findViewById<ViewGroup>(android.R.id.content).getChildAt(0)
    val left = root.paddingLeft
    val top = root.paddingTop
    val right = root.paddingRight
    val bottom = root.paddingBottom
    val light = resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK != Configuration.UI_MODE_NIGHT_YES
    WindowCompat.getInsetsController(window, root).apply {
        isAppearanceLightStatusBars = light
        isAppearanceLightNavigationBars = light
    }
    ViewCompat.setOnApplyWindowInsetsListener(root) { view, insets ->
        val edges = insets.getInsets(WindowInsetsCompat.Type.systemBars() or
            WindowInsetsCompat.Type.displayCutout() or WindowInsetsCompat.Type.ime())
        view.setPadding(left + edges.left, top + edges.top, right + edges.right, bottom + edges.bottom)
        insets
    }
    ViewCompat.requestApplyInsets(root)
}

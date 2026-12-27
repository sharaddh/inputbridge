package com.inputbridge.android.input

import android.graphics.Color
import com.inputbridge.android.settings.SettingsStore
import org.json.JSONObject

/** Laptop overrides are scoped to the route and never replace the phone's preferences. */
data class PointerOptions(
    val style: SettingsStore.CursorStyle,
    val direction: Int,
    val sensitivity: Float,
    val right: String,
    val middle: String,
    val trail: Boolean = false,
    val ripple: Boolean = false,
    val offsetX: Int = SettingsStore.calibrationOffsetX,
    val offsetY: Int = SettingsStore.calibrationOffsetY,
) {
    companion object {
        fun load(remote: JSONObject?): PointerOptions {
            val local = SettingsStore.cursorStyle()
            if (remote == null) return PointerOptions(local, SettingsStore.scrollDirection,
                SettingsStore.scrollSensitivity, SettingsStore.rightButtonAction, SettingsStore.middleButtonAction)
            val shape = when (val name = remote.optString("cursorShape")) {
                "dot", "compact", "crosshair" -> name
                else -> "classic"
            }
            val size = when (remote.optString("cursorSize")) {
                "small" -> 20
                "large" -> 40
                else -> 28
            }
            val hotspot = if (shape == "dot" || shape == "crosshair") 0.5f else 0f
            fun color(key: String, fallback: Int) =
                runCatching { Color.parseColor(remote.getString(key)) }.getOrDefault(fallback)
            val style = local.copy(shape = shape, sizeDp = size,
                fillColor = color("cursorFill", local.fillColor),
                outlineColor = color("cursorOutline", local.outlineColor), hotspotX = hotspot, hotspotY = hotspot)
            return PointerOptions(
                style, if (remote.optInt("scrollDirection", 1) < 0) -1 else 1,
                remote.optDouble("scrollSensitivity", 1.0).toFloat().coerceIn(0.25f, 3f),
                remote.optString("rightButtonAction", "context"),
                remote.optString("middleButtonAction", "none"),
                remote.optBoolean("cursorTrail"), remote.optBoolean("clickRipple"),
            )
        }
    }
}

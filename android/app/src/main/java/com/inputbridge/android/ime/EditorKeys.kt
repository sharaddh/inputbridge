package com.inputbridge.android.ime

import android.os.SystemClock
import android.view.KeyEvent
import android.view.inputmethod.InputConnection
import org.json.JSONObject

/** Navigation is resolved before text editing so a focused editor cannot eat Alt+Tab. */
enum class Navigation {
    BACK, HOME, RECENTS, NOTIFICATIONS, QUICK_SETTINGS, LEFT, RIGHT, UP, DOWN, SELECT;

    companion object {
        fun forKey(payload: JSONObject, editing: Boolean): Navigation? {
            val vk = payload.optInt("vk")
            val win = payload.optBoolean("win")
            val alt = payload.optBoolean("alt")
            val ctrl = payload.optBoolean("ctrl")
            return when {
                vk == 9 && (alt || win) && !ctrl -> RECENTS
                vk == 91 || vk == 92 || vk == 172 || (vk == 68 && win) -> HOME
                vk == 78 && win && !alt && !ctrl -> NOTIFICATIONS
                vk == 65 && win && !alt && !ctrl -> QUICK_SETTINGS
                vk == 27 || vk == 166 -> BACK
                vk == 37 && alt && !ctrl -> BACK
                // Never steer focus away from a text editor when the user
                // is moving the caret, selecting text or inserting a newline.
                editing || ctrl || alt || win || payload.optBoolean("shift") -> null
                vk == 36 -> HOME
                vk == 37 -> LEFT
                vk == 38 -> UP
                vk == 39 -> RIGHT
                vk == 40 -> DOWN
                vk == 13 -> SELECT
                else -> null
            }
        }
    }
}

internal object EditorKeys {
    fun apply(ic: InputConnection, payload: JSONObject) {
        if (payload.optString("action") != "down" || payload.optBoolean("win")) return
        val vk = payload.optInt("vk")
        val text = payload.optString("char")
        val ctrl = payload.optBoolean("ctrl")
        val alt = payload.optBoolean("alt")
        val shift = payload.optBoolean("shift")
        if (!alt) {
            val command = when {
                ctrl && vk == 65 -> android.R.id.selectAll
                ctrl && (vk == 67 || vk == 45) -> android.R.id.copy
                ctrl && vk == 86 -> if (shift) android.R.id.pasteAsPlainText else android.R.id.paste
                !ctrl && shift && vk == 45 -> android.R.id.paste
                !ctrl && shift && vk == 46 -> android.R.id.cut
                ctrl && vk == 88 -> android.R.id.cut
                ctrl && vk == 90 -> if (shift) android.R.id.redo else android.R.id.undo
                ctrl && vk == 89 -> android.R.id.redo
                else -> null
            }
            if (command != null) {
                // Avoid repeated pastes/edits while a shortcut is held.
                if (payload.optBoolean("repeat") || ic.performContextMenuAction(command)) return
                // A custom editor may support Ctrl+key but no context menu.
            }
        }
        // Respect the desktop layout, including AltGr and multi-unit characters.
        if (ctrl == alt && text.isNotEmpty() && text.none { it.isISOControl() }) {
            if (ic.commitText(text, 1)) return
        }
        val code = when (vk) {
            8 -> KeyEvent.KEYCODE_DEL
            9 -> KeyEvent.KEYCODE_TAB
            13 -> KeyEvent.KEYCODE_ENTER
            27 -> KeyEvent.KEYCODE_ESCAPE
            32 -> KeyEvent.KEYCODE_SPACE
            33 -> KeyEvent.KEYCODE_PAGE_UP
            34 -> KeyEvent.KEYCODE_PAGE_DOWN
            35 -> KeyEvent.KEYCODE_MOVE_END
            36 -> KeyEvent.KEYCODE_MOVE_HOME
            37 -> KeyEvent.KEYCODE_DPAD_LEFT
            38 -> KeyEvent.KEYCODE_DPAD_UP
            39 -> KeyEvent.KEYCODE_DPAD_RIGHT
            40 -> KeyEvent.KEYCODE_DPAD_DOWN
            45 -> KeyEvent.KEYCODE_INSERT
            46 -> KeyEvent.KEYCODE_FORWARD_DEL
            in 48..57 -> KeyEvent.KEYCODE_0 + vk - 48
            in 65..90 -> KeyEvent.KEYCODE_A + vk - 65
            in 112..123 -> KeyEvent.KEYCODE_F1 + vk - 112
            else -> return
        }
        var meta = 0
        if (ctrl) meta = meta or KeyEvent.META_CTRL_ON or KeyEvent.META_CTRL_LEFT_ON
        if (alt) meta = meta or KeyEvent.META_ALT_ON or KeyEvent.META_ALT_LEFT_ON
        if (shift) meta = meta or KeyEvent.META_SHIFT_ON or KeyEvent.META_SHIFT_LEFT_ON
        val now = SystemClock.uptimeMillis()
        ic.sendKeyEvent(KeyEvent(now, now, KeyEvent.ACTION_DOWN, code, 0, meta))
        ic.sendKeyEvent(KeyEvent(now, now, KeyEvent.ACTION_UP, code, 0, meta))
    }
}

package com.inputbridge.android.ime

import android.inputmethodservice.InputMethodService
import android.view.KeyEvent
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputConnection
import org.json.JSONObject

class BridgeIme : InputMethodService() {
    override fun onCreate() {
        super.onCreate()
        instance = this
    }

    override fun onDestroy() {
        instance = null
        super.onDestroy()
    }

    fun canHandle(): Boolean = currentInputConnection != null

    fun handle(payload: JSONObject) {
        val action = payload.optString("action", "")
        if (action != "down" && action != "repeat") return
        val ic = currentInputConnection ?: return
        val vk = payload.optInt("vk", -1)
        val text = payload.optString("char", "")
        val ctrl = payload.optBoolean("ctrl", false)
        val alt = payload.optBoolean("alt", false)
        val shift = payload.optBoolean("shift", false)

        if (ctrl && !alt) {
            when (vk) {
                65 -> { ic.performContextMenuAction(android.R.id.selectAll); return } // A
                67 -> { ic.performContextMenuAction(android.R.id.copy); return } // C
                86 -> { ic.performContextMenuAction(android.R.id.paste); return } // V
                88 -> { ic.performContextMenuAction(android.R.id.cut); return } // X
                90, 89 -> { // Z/Y best-effort undo
                    sendKey(ic, KeyEvent.KEYCODE_Z, ctrl = true, shift = vk == 89 || shift)
                    return
                }
            }
        }

        if (alt && !ctrl) {
            when (vk) {
                9 -> { // Alt+Tab -> recents
                    com.inputbridge.android.service.InputAccessibilityService.instance
                        ?.performGlobalAction(android.accessibilityservice.AccessibilityService.GLOBAL_ACTION_RECENTS)
                    return
                }
                37 -> { sendKey(ic, KeyEvent.KEYCODE_DPAD_LEFT, alt = true); return }
                39 -> { sendKey(ic, KeyEvent.KEYCODE_DPAD_RIGHT, alt = true); return }
            }
        }

        if (text.isNotEmpty() && text[0].code >= 32 && !ctrl && !alt) {
            ic.commitText(text, 1)
            return
        }

        val keyCode = when (vk) {
            8 -> KeyEvent.KEYCODE_DEL
            9 -> KeyEvent.KEYCODE_TAB
            13 -> KeyEvent.KEYCODE_ENTER
            27 -> KeyEvent.KEYCODE_ESCAPE
            36 -> KeyEvent.KEYCODE_MOVE_HOME
            35 -> KeyEvent.KEYCODE_MOVE_END
            33 -> KeyEvent.KEYCODE_PAGE_UP
            34 -> KeyEvent.KEYCODE_PAGE_DOWN
            37 -> KeyEvent.KEYCODE_DPAD_LEFT
            38 -> KeyEvent.KEYCODE_DPAD_UP
            39 -> KeyEvent.KEYCODE_DPAD_RIGHT
            40 -> KeyEvent.KEYCODE_DPAD_DOWN
            46 -> KeyEvent.KEYCODE_FORWARD_DEL
            112 -> KeyEvent.KEYCODE_F1
            113 -> KeyEvent.KEYCODE_F2
            114 -> KeyEvent.KEYCODE_F3
            115 -> KeyEvent.KEYCODE_F4
            116 -> KeyEvent.KEYCODE_F5
            117 -> KeyEvent.KEYCODE_F6
            118 -> KeyEvent.KEYCODE_F7
            119 -> KeyEvent.KEYCODE_F8
            120 -> KeyEvent.KEYCODE_F9
            121 -> KeyEvent.KEYCODE_F10
            122 -> KeyEvent.KEYCODE_F11
            123 -> KeyEvent.KEYCODE_F12
            else -> 0
        }
        if (keyCode != 0) {
            sendKey(ic, keyCode, ctrl = ctrl, alt = alt, shift = shift)
        }
    }

    private fun sendKey(ic: InputConnection, keyCode: Int, ctrl: Boolean = false, alt: Boolean = false, shift: Boolean = false) {
        var meta = 0
        if (ctrl) meta = meta or KeyEvent.META_CTRL_ON or KeyEvent.META_CTRL_LEFT_ON
        if (alt) meta = meta or KeyEvent.META_ALT_ON or KeyEvent.META_ALT_LEFT_ON
        if (shift) meta = meta or KeyEvent.META_SHIFT_ON or KeyEvent.META_SHIFT_LEFT_ON
        val now = android.os.SystemClock.uptimeMillis()
        ic.sendKeyEvent(KeyEvent(now, now, KeyEvent.ACTION_DOWN, keyCode, 0, meta))
        ic.sendKeyEvent(KeyEvent(now, now + 5, KeyEvent.ACTION_UP, keyCode, 0, meta))
    }

    companion object {
        var instance: BridgeIme? = null
            private set
    }
}

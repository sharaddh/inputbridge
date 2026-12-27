package com.inputbridge.android

import android.app.Activity
import android.view.KeyEvent
import android.view.View
import android.view.inputmethod.BaseInputConnection
import android.widget.Button
import android.widget.Spinner
import com.inputbridge.android.ime.EditorKeys
import com.inputbridge.android.settings.SettingsStore
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35], qualifiers = "w360dp-h760dp")
class AndroidUiTest {
    private class Editor(target: View) : BaseInputConnection(target, true) {
        val commands = mutableListOf<Int>()
        val text = mutableListOf<String>()
        val keys = mutableListOf<KeyEvent>()
        var supportsMenu = true
        override fun performContextMenuAction(id: Int): Boolean {
            commands.add(id)
            return supportsMenu
        }
        override fun commitText(value: CharSequence?, newCursorPosition: Int): Boolean {
            text.add(value.toString())
            return true
        }
        override fun sendKeyEvent(event: KeyEvent): Boolean {
            keys.add(event)
            return true
        }
    }

    private fun key(vk: Int) = JSONObject().put("vk", vk).put("action", "down")

    @Test fun editorShortcutsAndFallbackEvents() {
        val activity = Robolectric.buildActivity(Activity::class.java).setup()
        val editor = Editor(View(activity.get()))
        for (vk in listOf(65, 67, 86, 88, 90, 89)) {
            EditorKeys.apply(editor, key(vk).put("ctrl", true))
        }
        EditorKeys.apply(editor, key(86).put("ctrl", true).put("repeat", true))
        assertEquals(listOf(android.R.id.selectAll, android.R.id.copy, android.R.id.paste,
            android.R.id.cut, android.R.id.undo, android.R.id.redo), editor.commands)
        assertTrue(editor.keys.isEmpty())
        editor.supportsMenu = false
        EditorKeys.apply(editor, key(86).put("ctrl", true))
        assertEquals(listOf(KeyEvent.ACTION_DOWN, KeyEvent.ACTION_UP), editor.keys.map { it.action })
        assertTrue(editor.keys.all { it.keyCode == KeyEvent.KEYCODE_V && it.isCtrlPressed })
        activity.pause().stop().destroy()
    }

    @Test fun editorPreservesShiftAltGrAndUnicodeWithoutTypingSuperChords() {
        val activity = Robolectric.buildActivity(Activity::class.java).setup()
        val editor = Editor(View(activity.get()))
        EditorKeys.apply(editor, key(65).put("shift", true).put("char", "A"))
        EditorKeys.apply(editor, key(69).put("ctrl", true).put("alt", true).put("char", "€"))
        EditorKeys.apply(editor, key(231).put("char", "🖱"))
        EditorKeys.apply(editor, key(68).put("win", true).put("char", "d"))
        EditorKeys.apply(editor, key(65).put("action", "up").put("char", "a"))
        EditorKeys.apply(editor, key(37).put("shift", true))
        assertEquals(listOf("A", "€", "🖱"), editor.text)
        assertEquals(2, editor.keys.size)
        assertTrue(editor.keys.all { it.isShiftPressed && it.keyCode == KeyEvent.KEYCODE_DPAD_LEFT })
        activity.pause().stop().destroy()
    }

    @Test fun firstUseShowsScanAndSetupWithoutEnablingInput() {
        val controller = Robolectric.buildActivity(MainActivity::class.java).setup()
        val activity = controller.get()
        assertTrue(activity.findViewById<Button>(R.id.btnScan).isShown)
        assertFalse(activity.findViewById<Button>(R.id.btnDisconnect).isShown)
        assertFalse(activity.findViewById<Button>(R.id.btnReconnect).isShown)
        assertTrue(activity.findViewById<Button>(R.id.btnAccess).isEnabled)
        assertTrue(activity.findViewById<Button>(R.id.btnIme).isEnabled)
        controller.pause().stop().destroy()
    }

    @Test fun auxiliaryScreensOpenAndClose() {
        Robolectric.buildActivity(SettingsActivity::class.java).setup().pause().stop().destroy()
        Robolectric.buildActivity(CalibrationActivity::class.java).setup().pause().stop().destroy()
        Robolectric.buildActivity(DiagnosticsActivity::class.java).setup().pause().stop().destroy()
    }

    @Test fun shapeChangesResetHotspotButOpeningSettingsPreservesIt() {
        SettingsStore.init(org.robolectric.RuntimeEnvironment.getApplication())
        SettingsStore.cursorShape = "classic"
        SettingsStore.setHotspot(0.2f, 0.3f)
        val screen = Robolectric.buildActivity(SettingsActivity::class.java).setup()
        val activity = screen.get()
        shadowOf(activity.mainLooper).idle()
        assertEquals(0.2f, SettingsStore.cursorHotspotX)
        assertEquals(0.3f, SettingsStore.cursorHotspotY)
        activity.findViewById<Spinner>(R.id.spCursorShape).setSelection(2)
        activity.findViewById<Spinner>(R.id.spMiddleButton).setSelection(1)
        shadowOf(activity.mainLooper).idle()
        assertEquals("dot", SettingsStore.cursorShape)
        assertEquals(0.5f, SettingsStore.cursorHotspotX)
        assertEquals(0.5f, SettingsStore.cursorHotspotY)
        assertEquals("home", SettingsStore.middleButtonAction)
        screen.pause().stop().destroy()
    }
}

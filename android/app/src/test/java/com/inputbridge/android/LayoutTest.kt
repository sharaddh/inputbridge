package com.inputbridge.android

import android.app.Activity
import android.graphics.Bitmap
import android.graphics.Canvas
import android.view.View
import android.view.ViewGroup
import android.widget.TextView
import com.inputbridge.android.input.CursorGraphic
import com.inputbridge.android.settings.SettingsStore
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode
import java.io.File

/** Exercise Android's native text layout at a narrow phone width. */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [35], qualifiers = "w320dp-h640dp-mdpi")
@GraphicsMode(GraphicsMode.Mode.NATIVE)
class LayoutTest {
    private fun checkControls(view: View) {
        if (view.visibility != View.VISIBLE) return
        if (view is CalibrationView) {
            assertTrue("Calibration target collapsed", view.height >= 180 * view.resources.displayMetrics.density)
        }
        if (view is TextView && view.isClickable && view.text.isNotBlank()) {
            val contentHeight = view.height - view.compoundPaddingTop - view.compoundPaddingBottom
            val layout = view.layout
            assertTrue("Clipped button: " + view.text, layout != null && layout.height <= contentHeight + 1)
        }
        if (view is ViewGroup) for (i in 0 until view.childCount) checkControls(view.getChildAt(i))
    }

    private fun <T : Activity> checkScreen(type: Class<T>) {
        val screen = Robolectric.buildActivity(type).setup()
        val activity = screen.get()
        shadowOf(activity.mainLooper).idle()
        val root = activity.window.decorView
        assertTrue(root.width > 0 && root.height > 0)
        val bitmap = Bitmap.createBitmap(root.width, root.height, Bitmap.Config.ARGB_8888)
        root.draw(Canvas(bitmap))
        System.getenv("INPUTBRIDGE_SCREENSHOTS")?.let { path ->
            val file = File(path, type.simpleName + "-" + root.width + ".png")
            file.parentFile?.mkdirs()
            file.outputStream().use { bitmap.compress(Bitmap.CompressFormat.PNG, 100, it) }
        }
        checkControls(activity.findViewById(android.R.id.content))
        screen.pause().stop().destroy()
    }

    @Test fun home() = checkScreen(MainActivity::class.java)
    @Test fun settings() = checkScreen(SettingsActivity::class.java)
    @Test fun calibration() = checkScreen(CalibrationActivity::class.java)
    @Test fun diagnostics() = checkScreen(DiagnosticsActivity::class.java)

    @Test fun arrowRemainsVisibleAtEveryCornerWithoutMovingTheTip() {
        val arrow = CursorGraphic(1f)
        arrow.configure(SettingsStore.CursorStyle("classic", 24, -1, -16777216, 2f, 0f, 0f))
        for (x in listOf(0, 99)) for (y in listOf(0, 99)) {
            val bitmap = Bitmap.createBitmap(100, 100, Bitmap.Config.ARGB_8888)
            arrow.draw(Canvas(bitmap), x.toFloat(), y.toFloat())
            assertTrue(bitmap.getPixel(x, y) != 0)
            val pixels = IntArray(10000)
            bitmap.getPixels(pixels, 0, 100, 0, 0, 100, 100)
            assertTrue("missing arrow at ($x, $y)", pixels.count { it != 0 } > 100)
        }
    }

    @Test @Config(qualifiers = "w640dp-h320dp-land-night-mdpi")
    fun landscapeCalibration() = checkScreen(CalibrationActivity::class.java)

    @Test @Config(qualifiers = "w393dp-h850dp-night-mdpi")
    fun darkHome() = checkScreen(MainActivity::class.java)
}

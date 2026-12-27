package com.inputbridge.android

import android.content.Context
import android.content.Intent
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import com.inputbridge.android.input.CursorGraphic
import android.os.Bundle
import android.util.AttributeSet
import android.view.View
import android.widget.AdapterView
import android.widget.Button
import android.widget.EditText
import android.widget.ImageButton
import android.widget.RadioGroup
import android.widget.SeekBar
import android.widget.Spinner
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.appcompat.app.AppCompatDelegate
import androidx.core.content.ContextCompat
import androidx.core.view.doOnLayout
import androidx.core.widget.NestedScrollView
import com.inputbridge.android.service.BridgeRuntime
import com.inputbridge.android.service.InputAccessibilityService
import com.inputbridge.android.settings.SettingsStore

internal fun applyAppTheme() {
    val mode = when (SettingsStore.themeMode) {
        "light" -> AppCompatDelegate.MODE_NIGHT_NO
        "dark" -> AppCompatDelegate.MODE_NIGHT_YES
        else -> AppCompatDelegate.MODE_NIGHT_FOLLOW_SYSTEM
    }
    if (AppCompatDelegate.getDefaultNightMode() != mode) {
        AppCompatDelegate.setDefaultNightMode(mode)
    }
}

class CursorPreviewView @JvmOverloads constructor(
    context: Context,
    attrs: AttributeSet? = null,
) : View(context, attrs) {
    private val graphic = CursorGraphic(resources.displayMetrics.density)
    private val guidePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = ContextCompat.getColor(context, R.color.divider)
        strokeWidth = 1f
        setStyle(Paint.Style.STROKE)
    }
    private val hotspotPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = ContextCompat.getColor(context, R.color.primary)
        setStyle(Paint.Style.FILL)
    }

    fun setStyle(value: SettingsStore.CursorStyle) {
        graphic.configure(value)
        invalidate()
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val cx = width / 2f
        val cy = height / 2f
        val guide = 28f * resources.displayMetrics.density
        canvas.drawLine(cx - guide, cy, cx + guide, cy, guidePaint)
        canvas.drawLine(cx, cy - guide, cx, cy + guide, guidePaint)
        graphic.draw(canvas, cx, cy)
        canvas.drawCircle(cx, cy, 3f, hotspotPaint)
    }
}

class SettingsActivity : AppCompatActivity() {
    private val cursorColors = listOf(Color.WHITE, Color.BLACK, Color.BLUE, Color.RED, Color.YELLOW, Color.GREEN, Color.rgb(25, 28, 32))
    private val rightButtons = listOf("context_menu", "back", "none")
    private val middleButtons = listOf("recents", "home", "none")
    private val shapes = listOf("classic", "compact", "dot", "crosshair")
    private var loading = true

    override fun onCreate(savedInstanceState: Bundle?) {
        BridgeRuntime.init(this)
        applyAppTheme()
        super.onCreate(savedInstanceState)
        showLayout(R.layout.activity_settings)
        findViewById<ImageButton>(R.id.btnSettingsBack).setOnClickListener { finish() }
        bindControls()
        loadValues()
        if (savedInstanceState == null && intent.getBooleanExtra(EXTRA_CURSOR, false)) {
            val scroll = findViewById<NestedScrollView>(R.id.settingsScroll)
            scroll.doOnLayout { scroll.scrollTo(0, findViewById<View>(R.id.cursorSection).top) }
        }
    }

    override fun onPause() {
        if (!loading) {
            val name = findViewById<EditText>(R.id.etDeviceName).text.toString().trim()
            if (name.isNotEmpty()) SettingsStore.deviceName = name
            BridgeRuntime.invalidateCapabilities()
            InputAccessibilityService.instance?.refreshCursor()
        }
        super.onPause()
    }

    private fun bindControls() {
        findViewById<Button>(R.id.btnSaveDevice).setOnClickListener {
            val name = findViewById<EditText>(R.id.etDeviceName).text.toString().trim()
            if (name.isEmpty()) {
                Toast.makeText(this, getString(R.string.device_name_hint), Toast.LENGTH_SHORT).show()
                return@setOnClickListener
            }
            SettingsStore.deviceName = name
            BridgeRuntime.invalidateCapabilities()
            Toast.makeText(this, R.string.saved, Toast.LENGTH_SHORT).show()
        }

        findViewById<RadioGroup>(R.id.rgTheme).setOnCheckedChangeListener { _, id ->
            if (loading) return@setOnCheckedChangeListener
            SettingsStore.themeMode = when (id) {
                R.id.rbThemeLight -> "light"
                R.id.rbThemeDark -> "dark"
                else -> "system"
            }
            applyAppTheme()
        }

        findViewById<RadioGroup>(R.id.rgPointerRate).setOnCheckedChangeListener { _, id ->
            if (loading) return@setOnCheckedChangeListener
            SettingsStore.pointerRateHz = when (id) {
                R.id.rbRate30 -> 30
                R.id.rbRate120 -> 120
                else -> 60
            }
            InputAccessibilityService.instance?.refreshCursor()
        }

        findViewById<RadioGroup>(R.id.rgScrollDirection).setOnCheckedChangeListener { _, id ->
            if (loading) return@setOnCheckedChangeListener
            SettingsStore.scrollDirection = if (id == R.id.rbScrollReversed) -1 else 1
            InputAccessibilityService.instance?.refreshCursor()
        }

        findViewById<SeekBar>(R.id.sbScrollSensitivity).setOnSeekBarChangeListener(
            seekBarListener { progress ->
                val value = 0.5f + progress / 100f
                SettingsStore.scrollSensitivity = value
                InputAccessibilityService.instance?.refreshCursor()
                findViewById<TextView>(R.id.tvScrollSensitivityValue).text =
                    getString(R.string.value_decimal, value)
            },
        )

        bindSpinner(R.id.spRightButton, rightButtons) { SettingsStore.rightButtonAction = it }
        bindSpinner(R.id.spMiddleButton, middleButtons) { SettingsStore.middleButtonAction = it }
        bindSpinner(R.id.spCursorShape, shapes) { shape ->
            if (SettingsStore.cursorShape != shape) {
                SettingsStore.cursorShape = shape
                loadHotspot()
                refreshPreview()
            }
        }

        findViewById<SeekBar>(R.id.sbCursorSize).setOnSeekBarChangeListener(
            seekBarListener { progress ->
                val value = progress + 16
                SettingsStore.cursorSizeDp = value
                findViewById<TextView>(R.id.tvCursorSizeValue).text = getString(R.string.value_dp, value)
                refreshPreview()
            },
        )

        bindSpinner(R.id.spFillColor, cursorColors) { color ->
            SettingsStore.cursorFillColor = color
            refreshPreview()
        }
        bindSpinner(R.id.spOutlineColor, cursorColors) { color ->
            SettingsStore.cursorOutlineColor = color
            refreshPreview()
        }

        findViewById<SeekBar>(R.id.sbOutlineWidth).setOnSeekBarChangeListener(
            seekBarListener { progress ->
                val value = progress / 10f
                SettingsStore.cursorOutlineWidthDp = value
                findViewById<TextView>(R.id.tvOutlineWidthValue).text =
                    getString(R.string.value_decimal, value)
                refreshPreview()
            },
        )

        findViewById<SeekBar>(R.id.sbHotspotX).setOnSeekBarChangeListener(
            seekBarListener { progress ->
                SettingsStore.setHotspot(
                    progress / 100f,
                    findViewById<SeekBar>(R.id.sbHotspotY).progress / 100f,
                )
                findViewById<TextView>(R.id.tvHotspotXValue).text =
                    getString(R.string.value_percent, progress)
                refreshPreview()
            },
        )

        findViewById<SeekBar>(R.id.sbHotspotY).setOnSeekBarChangeListener(
            seekBarListener { progress ->
                SettingsStore.setHotspot(
                    findViewById<SeekBar>(R.id.sbHotspotX).progress / 100f,
                    progress / 100f,
                )
                findViewById<TextView>(R.id.tvHotspotYValue).text =
                    getString(R.string.value_percent, progress)
                refreshPreview()
            },
        )

        findViewById<Button>(R.id.btnResetCursor).setOnClickListener {
            SettingsStore.resetCursor()
            loadValues()
        }
        findViewById<Button>(R.id.btnOpenCalibration).setOnClickListener {
            startActivity(Intent(this, CalibrationActivity::class.java))
        }
        findViewById<Button>(R.id.btnResetCalibration).setOnClickListener {
            SettingsStore.setCalibration(0, 0)
            InputAccessibilityService.instance?.refreshCursor()
            Toast.makeText(this, R.string.saved, Toast.LENGTH_SHORT).show()
        }
    }

    private fun seekBarListener(onProgress: (Int) -> Unit): SeekBar.OnSeekBarChangeListener =
        object : SeekBar.OnSeekBarChangeListener {
            override fun onProgressChanged(seekBar: SeekBar?, progress: Int, fromUser: Boolean) {
                if (!loading && fromUser) onProgress(progress)
            }

            override fun onStartTrackingTouch(seekBar: SeekBar?) = Unit

            override fun onStopTrackingTouch(seekBar: SeekBar?) = Unit
        }

    private fun <T> bindSpinner(id: Int, options: List<T>, select: (T) -> Unit) {
        findViewById<Spinner>(id).onItemSelectedListener = object : AdapterView.OnItemSelectedListener {
            override fun onItemSelected(parent: AdapterView<*>?, view: View?, position: Int, itemId: Long) {
                if (!loading && position in options.indices) {
                    select(options[position])
                    InputAccessibilityService.instance?.refreshCursor()
                }
            }

            override fun onNothingSelected(parent: AdapterView<*>?) = Unit
        }
    }

    private fun loadValues() {
        loading = true
        findViewById<EditText>(R.id.etDeviceName).setText(SettingsStore.deviceName)

        findViewById<RadioGroup>(R.id.rgTheme).check(
            when (SettingsStore.themeMode) {
                "light" -> R.id.rbThemeLight
                "dark" -> R.id.rbThemeDark
                else -> R.id.rbThemeSystem
            },
        )
        findViewById<RadioGroup>(R.id.rgPointerRate).check(
            when (SettingsStore.pointerRateHz) {
                30 -> R.id.rbRate30
                120 -> R.id.rbRate120
                else -> R.id.rbRate60
            },
        )
        findViewById<RadioGroup>(R.id.rgScrollDirection).check(
            if (SettingsStore.scrollDirection < 0) R.id.rbScrollReversed else R.id.rbScrollNatural,
        )
        val sensitivity = ((SettingsStore.scrollSensitivity - 0.5f) * 100f).toInt()
        findViewById<SeekBar>(R.id.sbScrollSensitivity).progress = sensitivity
        findViewById<TextView>(R.id.tvScrollSensitivityValue).text =
            getString(R.string.value_decimal, SettingsStore.scrollSensitivity)

        findViewById<Spinner>(R.id.spRightButton).setSelection(
            rightButtons.indexOf(SettingsStore.rightButtonAction).coerceAtLeast(0),
        )
        findViewById<Spinner>(R.id.spMiddleButton).setSelection(
            middleButtons.indexOf(SettingsStore.middleButtonAction).coerceAtLeast(0),
        )
        findViewById<Spinner>(R.id.spCursorShape).setSelection(
            shapes.indexOf(SettingsStore.cursorShape).coerceAtLeast(0),
        )
        val size = SettingsStore.cursorSizeDp
        findViewById<SeekBar>(R.id.sbCursorSize).progress = size - 16
        findViewById<TextView>(R.id.tvCursorSizeValue).text = getString(R.string.value_dp, size)

        val style = SettingsStore.cursorStyle()
        findViewById<Spinner>(R.id.spFillColor).setSelection(
            cursorColors.indexOf(style.fillColor).coerceAtLeast(0),
        )
        findViewById<Spinner>(R.id.spOutlineColor).setSelection(
            cursorColors.indexOf(style.outlineColor).coerceAtLeast(0),
        )
        val outlineWidth = (SettingsStore.cursorOutlineWidthDp * 10f).toInt()
        findViewById<SeekBar>(R.id.sbOutlineWidth).progress = outlineWidth
        findViewById<TextView>(R.id.tvOutlineWidthValue).text =
            getString(R.string.value_decimal, SettingsStore.cursorOutlineWidthDp)

        loadHotspot()
        loading = false
        refreshPreview()
    }

    private fun loadHotspot() {
        val style = SettingsStore.cursorStyle()
        val hotspotX = (style.hotspotX * 100f).toInt()
        val hotspotY = (style.hotspotY * 100f).toInt()
        findViewById<SeekBar>(R.id.sbHotspotX).progress = hotspotX
        findViewById<SeekBar>(R.id.sbHotspotY).progress = hotspotY
        findViewById<TextView>(R.id.tvHotspotXValue).text = getString(R.string.value_percent, hotspotX)
        findViewById<TextView>(R.id.tvHotspotYValue).text = getString(R.string.value_percent, hotspotY)
    }

    private fun refreshPreview() {
        findViewById<CursorPreviewView>(R.id.cursorPreview).setStyle(SettingsStore.cursorStyle())
        if (!loading) InputAccessibilityService.instance?.refreshCursor()
    }

    companion object {
        const val EXTRA_CURSOR = "showCursor"
    }
}

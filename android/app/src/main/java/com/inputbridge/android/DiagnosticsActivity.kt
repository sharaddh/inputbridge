package com.inputbridge.android

import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.widget.ImageButton
import android.widget.TextView
import androidx.appcompat.app.AppCompatActivity
import com.inputbridge.android.service.BridgeRuntime
import com.inputbridge.android.service.InputAccessibilityService

class DiagnosticsActivity : AppCompatActivity() {
    private val listener: (BridgeRuntime.Status) -> Unit = ::render
    private val ui = Handler(Looper.getMainLooper())
    private val refresh = object : Runnable {
        override fun run() {
            val stats = InputAccessibilityService.instance?.pointerStats()
            val text = if (stats != null) {
                getString(R.string.pointer_stats, stats["received"], stats["frames"], stats["coalesced"],
                    stats["stale"], stats["gestures"], stats["last_frame_ms"], stats["max_queue_depth"],
                    stats["usable_bounds"])
            } else getString(R.string.pointer_idle)
            val view = findViewById<TextView>(R.id.tvPointerStats)
            if (view.text.toString() != text) view.text = text
            ui.postDelayed(this, 750L)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        BridgeRuntime.init(this)
        applyAppTheme()
        super.onCreate(savedInstanceState)
        showLayout(R.layout.activity_diagnostics)
        findViewById<ImageButton>(R.id.btnDiagnosticsBack).setOnClickListener { finish() }
    }

    override fun onStart() {
        super.onStart()
        BridgeRuntime.addListener(listener)
        ui.post(refresh)
    }

    override fun onStop() {
        ui.removeCallbacks(refresh)
        BridgeRuntime.removeListener(listener)
        super.onStop()
    }

    private fun render(status: BridgeRuntime.Status) {
        findViewById<TextView>(R.id.tvDiagLink).setText(linkLabel(status.link))
        findViewById<TextView>(R.id.tvDiagMessage).text = status.message
        val caps = BridgeRuntime.capabilities()
        fun capability(id: Int, label: Int, key: String) {
            val state = if (caps.optBoolean(key)) R.string.availability_ready else R.string.availability_off
            findViewById<TextView>(id).text = getString(label, getString(state))
        }
        capability(R.id.tvCapKeyboard, R.string.capability_keyboard, "ime")
        capability(R.id.tvCapPointer, R.string.capability_pointer, "pointerTap")
        capability(R.id.tvCapTyping, R.string.capability_typing, "text")
        capability(R.id.tvCapScroll, R.string.capability_scroll, "scroll")
        findViewById<TextView>(R.id.tvLog).text = BridgeRuntime.logs().takeLast(30)
            .asReversed().joinToString("\n").ifEmpty { getString(R.string.log_empty) }
    }
}

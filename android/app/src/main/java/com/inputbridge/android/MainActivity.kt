package com.inputbridge.android

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.database.ContentObserver
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.view.View
import android.view.inputmethod.InputMethodManager
import android.widget.Button
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat
import androidx.core.net.toUri
import androidx.core.view.isVisible
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import com.inputbridge.android.input.PointerOptions
import com.inputbridge.android.qr.QrPayload
import com.inputbridge.android.service.BridgeRuntime
import com.inputbridge.android.service.BridgeRuntime.LinkState
import com.inputbridge.android.service.InputAccessibilityService
import com.inputbridge.android.settings.SettingsStore

internal fun linkLabel(link: LinkState): Int = when (link) {
    LinkState.CONNECTED -> R.string.state_connected
    LinkState.PAIRED -> R.string.state_paired
    LinkState.CONNECTING -> R.string.state_connecting
    LinkState.STOPPED -> R.string.state_not_connected
}

class MainActivity : AppCompatActivity() {
    private val listener: (BridgeRuntime.Status) -> Unit = ::render
    private val keyboardObserver = object : ContentObserver(Handler(Looper.getMainLooper())) {
        override fun onChange(selfChange: Boolean) = render(BridgeRuntime.status)
    }
    private val inputMethods get() = getSystemService(INPUT_METHOD_SERVICE) as InputMethodManager
    private fun imeEnabled() = inputMethods.enabledInputMethodList.any { it.packageName == packageName }
    private var pendingScan = true

    private val scan = registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
        if (result.resultCode == RESULT_OK) {
            try {
                val qr = QrPayload.parse(result.data?.getStringExtra(QrScanActivity.EXTRA_QR))
                fun pair() {
                    BridgeRuntime.connect(this, qr)
                    offerNotifications()
                }
                if (qr.hotspot == null) {
                    pair()
                } else {
                    MaterialAlertDialogBuilder(this)
                        .setTitle(R.string.hotspot_title)
                        .setMessage(getString(R.string.hotspot_confirm, qr.host, qr.hotspot, qr.port))
                        .setNegativeButton(android.R.string.cancel, null)
                        .setPositiveButton(R.string.hotspot_connect) { _, _ -> pair() }
                        .show()
                }
            } catch (error: IllegalArgumentException) {
                toast(getString(R.string.toast_invalid_qr, error.message.orEmpty()))
            }
        }
    }

    private val camera = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) openScanner() else showPermissionHelp(R.string.toast_camera_needed)
    }

    private val network = registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
        if (granted) connect(pendingScan) else showPermissionHelp(R.string.network_needed)
    }

    private val notification = registerForActivityResult(ActivityResultContracts.RequestPermission()) { }

    override fun onCreate(savedInstanceState: Bundle?) {
        BridgeRuntime.init(this)
        applyAppTheme()
        super.onCreate(savedInstanceState)
        showLayout(R.layout.activity_main)
        pendingScan = savedInstanceState?.getBoolean("scan", true) ?: true
        findViewById<Button>(R.id.btnScan).setOnClickListener { connect(true) }
        findViewById<Button>(R.id.btnRescan).setOnClickListener { connect(true) }
        findViewById<Button>(R.id.btnReconnect).setOnClickListener { connect(false) }
        findViewById<Button>(R.id.btnDisconnect).setOnClickListener { BridgeRuntime.stopClient() }
        findViewById<Button>(R.id.btnRevoke).setOnClickListener {
            MaterialAlertDialogBuilder(this)
                .setTitle(R.string.forget_title)
                .setMessage(R.string.forget_detail)
                .setNegativeButton(android.R.string.cancel, null)
                .setPositiveButton(R.string.revoke) { _, _ -> BridgeRuntime.revoke() }
                .show()
        }
        findViewById<Button>(R.id.btnAccess).setOnClickListener {
            openSettings(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
        }
        findViewById<Button>(R.id.btnIme).setOnClickListener {
            if (imeEnabled()) inputMethods.showInputMethodPicker()
            else openSettings(Intent(Settings.ACTION_INPUT_METHOD_SETTINGS))
        }
        findViewById<Button>(R.id.btnOverlay).setOnClickListener {
            if (Settings.canDrawOverlays(this)) {
                InputAccessibilityService.instance?.refreshCursor()
                toast(getString(R.string.toast_overlay_refreshed))
            } else {
                openSettings(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, "package:$packageName".toUri()))
            }
        }
        for (button in listOf(R.id.btnSettings, R.id.btnCustomize)) {
            findViewById<View>(button).setOnClickListener {
                startActivity(Intent(this, SettingsActivity::class.java)
                    .putExtra(SettingsActivity.EXTRA_CURSOR, button == R.id.btnCustomize))
            }
        }
        findViewById<Button>(R.id.btnDiagnostics).setOnClickListener {
            startActivity(Intent(this, DiagnosticsActivity::class.java))
        }
    }

    override fun onSaveInstanceState(outState: Bundle) {
        outState.putBoolean("scan", pendingScan)
        super.onSaveInstanceState(outState)
    }

    private fun connect(shouldScan: Boolean) {
        pendingScan = shouldScan
        if (Build.VERSION.SDK_INT >= 37 && !BridgeRuntime.networkAllowed(this)) {
            network.launch(Manifest.permission.ACCESS_LOCAL_NETWORK)
        } else if (!shouldScan) {
            BridgeRuntime.connect(this)
            offerNotifications()
        } else if (!packageManager.hasSystemFeature(PackageManager.FEATURE_CAMERA_ANY)) {
            toast(getString(R.string.camera_missing))
        } else if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
            openScanner()
        } else {
            camera.launch(Manifest.permission.CAMERA)
        }
    }

    private fun openScanner() = scan.launch(Intent(this, QrScanActivity::class.java))

    private fun offerNotifications() {
        if (Build.VERSION.SDK_INT >= 33 && ContextCompat.checkSelfPermission(this, Manifest.permission.POST_NOTIFICATIONS)
            != PackageManager.PERMISSION_GRANTED && !shouldShowRequestPermissionRationale(Manifest.permission.POST_NOTIFICATIONS)
        ) {
            notification.launch(Manifest.permission.POST_NOTIFICATIONS)
        }
    }

    private fun showPermissionHelp(message: Int) {
        MaterialAlertDialogBuilder(this)
            .setMessage(message)
            .setPositiveButton(R.string.permissions_settings) { _, _ ->
                openSettings(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, "package:$packageName".toUri()))
            }.setNegativeButton(android.R.string.cancel, null).show()
    }

    private fun openSettings(intent: Intent) {
        runCatching { startActivity(intent) }.onFailure { toast(getString(R.string.settings_missing)) }
    }

    private fun toast(message: String) = Toast.makeText(this, message, Toast.LENGTH_LONG).show()

    override fun onStart() {
        super.onStart()
        BridgeRuntime.addListener(listener)
        contentResolver.registerContentObserver(
            Settings.Secure.getUriFor(Settings.Secure.DEFAULT_INPUT_METHOD), false, keyboardObserver,
        )
    }

    override fun onResume() {
        super.onResume()
        applyAppTheme()
        InputAccessibilityService.instance?.refreshCursor()
        render(BridgeRuntime.status)
    }

    override fun onStop() {
        contentResolver.unregisterContentObserver(keyboardObserver)
        BridgeRuntime.removeListener(listener)
        super.onStop()
    }

    private fun render(status: BridgeRuntime.Status) {
        val saved = BridgeRuntime.hasPairing
        val stopped = status.link == LinkState.STOPPED
        val connecting = status.link == LinkState.CONNECTING
        val colors = when (status.link) {
            LinkState.PAIRED -> R.drawable.bg_status_paired to R.color.status_paired_text
            LinkState.CONNECTED -> R.drawable.bg_status_connected to R.color.status_connected_text
            LinkState.CONNECTING -> R.drawable.bg_status_connecting to R.color.status_connecting_text
            LinkState.STOPPED -> R.drawable.bg_status_idle to R.color.status_idle_text
        }
        findViewById<TextView>(R.id.tvState).apply {
            setText(if (!saved && stopped) R.string.state_not_paired else linkLabel(status.link))
            setBackgroundResource(colors.first)
            setTextColor(ContextCompat.getColor(context, colors.second))
        }
        findViewById<TextView>(R.id.tvDeviceName).text = when {
            status.remoteName.isNotBlank() -> status.remoteName
            connecting -> getString(R.string.going_online)
            saved -> getString(R.string.saved_laptop)
            else -> getString(R.string.pair_laptop)
        }
        findViewById<TextView>(R.id.tvMessage).text = when {
            stopped && !saved && status == BridgeRuntime.Status() -> getString(R.string.pair_explanation)
            else -> status.message
        }
        findViewById<TextView>(R.id.tvSessionHint).setText(
            if (status.paired) R.string.session_active else R.string.session_idle,
        )
        findViewById<View>(R.id.btnScan).isVisible = stopped && !saved
        findViewById<View>(R.id.btnRescan).isVisible = (stopped && saved) || connecting
        findViewById<View>(R.id.btnReconnect).isVisible = stopped && saved
        findViewById<Button>(R.id.btnDisconnect).apply {
            isVisible = !stopped
            setText(if (connecting) R.string.cancel_connect else R.string.disconnect)
        }
        findViewById<View>(R.id.btnRevoke).isVisible = saved
        val caps = BridgeRuntime.capabilities()
        val pointer = caps.optBoolean("pointerMove")
        val keyboard = caps.optBoolean("ime")
        check(R.id.tvCheckAccess, pointer)
        check(R.id.tvCheckIme, keyboard)
        findViewById<View>(R.id.btnAccess).isVisible = !pointer
        findViewById<View>(R.id.btnOverlay).isVisible = caps.optBoolean("accessibility") && !pointer && !caps.optBoolean("locked")
        findViewById<Button>(R.id.btnIme).setText(when {
            keyboard -> R.string.change_keyboard
            imeEnabled() -> R.string.keyboard
            else -> R.string.enable_keyboard
        })
        val remote = BridgeRuntime.preferences
        findViewById<CursorPreviewView>(R.id.cursorPreview).setStyle(PointerOptions.load(remote).style)
        findViewById<TextView>(R.id.tvPreviewHint).setText(
            if (remote == null) R.string.preview_hint else R.string.override_hint,
        )
    }

    private fun check(id: Int, ready: Boolean) {
        findViewById<TextView>(id).apply {
            setText(if (ready) R.string.check_done else R.string.check_needed)
            setBackgroundResource(if (ready) R.drawable.bg_status_connected else R.drawable.bg_status_idle)
            setTextColor(ContextCompat.getColor(context, if (ready) R.color.status_connected_text else R.color.status_idle_text))
        }
    }
}

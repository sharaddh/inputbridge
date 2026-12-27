package com.inputbridge.android.service

import android.app.KeyguardManager
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.database.ContentObserver
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.provider.Settings
import androidx.core.content.ContextCompat
import com.inputbridge.android.MainActivity
import com.inputbridge.android.R

class BridgeForegroundService : Service() {
    private var owner = -1L
    private val keyboard = object : ContentObserver(Handler(Looper.getMainLooper())) {
        override fun onChange(selfChange: Boolean) = BridgeRuntime.keyboardChanged()
    }
    private val listener: (BridgeRuntime.Status) -> Unit = { state ->
        if (state.link == BridgeRuntime.LinkState.STOPPED) {
            stopSelf()
        } else {
            getSystemService(NotificationManager::class.java)?.notify(NOTIFICATION_ID, notification(state))
        }
    }
    private val screen = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            if (intent.action == Intent.ACTION_SCREEN_OFF &&
                getSystemService(KeyguardManager::class.java)?.isDeviceSecure == true
            ) {
                BridgeRuntime.stopClient("Phone locked. Reconnect after unlocking.")
            }
        }
    }

    override fun onCreate() {
        super.onCreate()
        BridgeRuntime.init(this)
        val manager = getSystemService(NotificationManager::class.java)
        manager?.createNotificationChannel(
            NotificationChannel(CHANNEL_ID, "InputBridge", NotificationManager.IMPORTANCE_LOW).apply {
                description = "Keyboard and mouse connection"
            },
        )
        startForeground(NOTIFICATION_ID, notification(BridgeRuntime.status))
        ContextCompat.registerReceiver(this, screen, IntentFilter(Intent.ACTION_SCREEN_OFF),
            ContextCompat.RECEIVER_NOT_EXPORTED)
        contentResolver.registerContentObserver(
            Settings.Secure.getUriFor(Settings.Secure.DEFAULT_INPUT_METHOD), false, keyboard,
        )
        BridgeRuntime.addListener(listener)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.hasExtra(EXTRA_OWNER) == true) owner = intent.getLongExtra(EXTRA_OWNER, -1L)
        if (intent?.action == ACTION_STOP) BridgeRuntime.stopClient()
        if (BridgeRuntime.status.link == BridgeRuntime.LinkState.STOPPED) stopSelf(startId)
        return START_NOT_STICKY
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onDestroy() {
        BridgeRuntime.removeListener(listener)
        unregisterReceiver(screen)
        contentResolver.unregisterContentObserver(keyboard)
        BridgeRuntime.serviceStopped(owner)
        super.onDestroy()
    }

    private fun notification(state: BridgeRuntime.Status): Notification {
        val flags = PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
        val open = PendingIntent.getActivity(this, 0,
            Intent(this, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP), flags)
        val stop = PendingIntent.getService(this, 1,
            Intent(this, BridgeForegroundService::class.java).setAction(ACTION_STOP), flags)
        val label = when (state.link) {
            BridgeRuntime.LinkState.CONNECTING -> R.string.state_connecting
            BridgeRuntime.LinkState.PAIRED -> R.string.state_paired
            BridgeRuntime.LinkState.CONNECTED -> R.string.state_connected
            BridgeRuntime.LinkState.STOPPED -> R.string.state_not_connected
        }
        return Notification.Builder(this, CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_bridge)
            .setContentTitle(getString(R.string.app_name) + " · " + getString(label))
            .setContentText(state.message)
            .setContentIntent(open)
            .setOnlyAlertOnce(true)
            .setOngoing(true)
            .addAction(Notification.Action.Builder(null, getString(R.string.disconnect), stop).build())
            .build()
    }

    companion object {
        private const val CHANNEL_ID = "inputbridge"
        private const val NOTIFICATION_ID = 1
        private const val ACTION_STOP = "com.inputbridge.android.DISCONNECT"
        private const val EXTRA_OWNER = "com.inputbridge.android.SESSION"

        fun start(context: Context, owner: Long) {
            val intent = Intent(context, BridgeForegroundService::class.java).putExtra(EXTRA_OWNER, owner)
            ContextCompat.startForegroundService(context, intent)
        }
    }
}

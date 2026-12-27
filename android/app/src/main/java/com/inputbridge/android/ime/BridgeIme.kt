package com.inputbridge.android.ime

import android.inputmethodservice.InputMethodService
import android.view.View
import android.view.inputmethod.InputMethodManager
import android.widget.Button
import com.inputbridge.android.service.BridgeRuntime
import com.inputbridge.android.R
import java.lang.ref.WeakReference

class BridgeIme : InputMethodService() {
    override fun onCreate() {
        super.onCreate()
        BridgeRuntime.init(this)
        reference = WeakReference(this)
        BridgeRuntime.invalidateCapabilities()
    }

    override fun onDestroy() {
        if (instance === this) reference.clear()
        BridgeRuntime.invalidateCapabilities()
        super.onDestroy()
    }

    override fun onCreateInputView(): View = Button(this).apply {
        setText(R.string.ime_active)
        isAllCaps = false
        setOnClickListener { getSystemService(InputMethodManager::class.java)?.showInputMethodPicker() }
    }

    fun editor() = if (currentInputStarted) currentInputConnection else null

    companion object {
        @Volatile private var reference = WeakReference<BridgeIme>(null)
        val instance get() = reference.get()
    }
}

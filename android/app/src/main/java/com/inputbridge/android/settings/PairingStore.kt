package com.inputbridge.android.settings

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import androidx.core.content.edit
import com.inputbridge.android.qr.QrConfig
import com.inputbridge.android.qr.QrPayload
import org.json.JSONObject
import java.security.KeyStore
import java.util.Base64
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/** Store only an authenticated, enrolled laptop. The QR itself is never persisted. */
internal class PairingStore(context: Context) {
    private val prefs = context.getSharedPreferences("inputbridge", Context.MODE_PRIVATE)
    private val alias = "inputbridge-enrollment-v3"
    private val entry = "sealed_v3"

    init {
        if (prefs.contains("paired_token")) {
            prefs.edit { remove("host"); remove("port"); remove("paired_token") }
        }
    }

    val hasPairing: Boolean get() = prefs.contains(entry)

    private fun key(create: Boolean): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getKey(alias, null) as? SecretKey)?.let { return it }
        check(create)
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        generator.init(
            KeyGenParameterSpec.Builder(alias, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build(),
        )
        return generator.generateKey()
    }

    fun save(config: QrConfig) {
        require(config.enrolled && QrPayload.validHost(config.host))
        val encoder = Base64.getEncoder()
        val value = JSONObject()
            .put("host", config.host).put("port", config.port)
            .put("hotspot", config.hotspot)
            .put("pin", encoder.encodeToString(config.pin))
            .put("key", encoder.encodeToString(config.key))
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, key(create = true))
        require(cipher.iv.size == 12)
        val sealed = cipher.iv + cipher.doFinal(value.toString().toByteArray(Charsets.UTF_8))
        check(prefs.edit().putString(entry, encoder.encodeToString(sealed)).commit())
    }

    fun read(): QrConfig {
        val decoder = Base64.getDecoder()
        val data = decoder.decode(prefs.getString(entry, null) ?: error("Missing pairing"))
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, key(create = false), GCMParameterSpec(128, data, 0, 12))
        val value = JSONObject(String(cipher.doFinal(data, 12, data.size - 12), Charsets.UTF_8))
        val host = value.getString("host")
        require(QrPayload.validHost(host))
        return QrConfig(host, value.getInt("port"), decoder.decode(value.getString("pin")),
            decoder.decode(value.getString("key")), value.optString("hotspot").ifEmpty { null })
            .also { require(it.enrolled) }
    }

    fun clear() {
        val cleared = prefs.edit().clear().commit()
        KeyStore.getInstance("AndroidKeyStore").apply { load(null) }.deleteEntry(alias)
        check(cleared)
    }
}

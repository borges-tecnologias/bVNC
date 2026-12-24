package com.vncponte.app

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * Guarda a senha de cada computador, criptografada com AES-GCM.
 * A chave AES fica no Android Keystore (hardware seguro do celular) e nunca
 * sai dele; nas preferências fica só o texto cifrado.
 *
 * Chave de busca: o que foi digitado (ID ou IP:porta, sem espaços) e também a
 * ID do computador, para que a senha salva via IP sirva para a ID e vice-versa.
 */
object PasswordStore {
    private const val ALIAS = "vncponte_senhas"
    private const val PREFS = "senhas"

    fun normalize(target: String) = target.replace(" ", "").trim()

    fun get(ctx: Context, key: String): String? {
        val k = normalize(key)
        if (k.isEmpty()) return null
        val stored = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getString(k, null) ?: return null
        return try {
            val raw = Base64.decode(stored, Base64.NO_WRAP)
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, raw, 0, 12))
            String(cipher.doFinal(raw, 12, raw.size - 12), Charsets.UTF_8)
        } catch (_: Exception) {
            null // chave do Keystore perdida/trocada: trata como não salva
        }
    }

    fun put(ctx: Context, keys: Collection<String>, password: String) {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, key())
        val data = cipher.iv + cipher.doFinal(password.toByteArray(Charsets.UTF_8))
        val enc = Base64.encodeToString(data, Base64.NO_WRAP)
        val ed = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
        keys.map(::normalize).filter { it.isNotEmpty() }.forEach { ed.putString(it, enc) }
        ed.apply()
    }

    fun remove(ctx: Context, keys: Collection<String>) {
        val ed = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
        keys.map(::normalize).forEach { ed.remove(it) }
        ed.apply()
    }

    private fun key(): SecretKey {
        val ks = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (ks.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        val gen = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        gen.init(
            KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build()
        )
        return gen.generateKey()
    }
}

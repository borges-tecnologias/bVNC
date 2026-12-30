package com.vncponte.app

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.os.Build
import android.widget.Toast
import org.json.JSONObject
import java.io.FileNotFoundException
import java.io.IOException
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest

/** Última Release do GitHub. url e sha256 são nulos se ela não tiver um APK que dê para conferir. */
class Release(val version: String, val url: String?, val sha256: String?)

/**
 * Atualização pelas Releases do GitHub. No PC, o mesmo papel é de agent/update.py:
 * mudou um texto ou uma regra aqui, mude lá. As funções de rede não rodam na thread da tela.
 */
object Updater {
    private const val API = "https://api.github.com/repos/borges-tecnologias/bVNC/releases/latest"

    /** Lê a última versão publicada. A mensagem da IOException é para o usuário. */
    fun checkUpdates(): Release {
        try {
            val json = JSONObject(open(API).inputStream.use { String(it.readBytes(), Charsets.UTF_8) })
            val version = json.getString("tag_name").removePrefix("v")
            numbers(version) // tag fora do formato vX.Y.Z: NumberFormatException
            val assets = json.getJSONArray("assets")
            for (i in 0 until assets.length()) {
                val asset = assets.getJSONObject(i)
                val digest = asset.optString("digest")
                if (asset.getString("name").endsWith(".apk") && digest.startsWith("sha256:"))
                    return Release(version, asset.getString("browser_download_url"), digest.removePrefix("sha256:"))
            }
            return Release(version, null, null)
        } catch (e: FileNotFoundException) { // resposta 404
            throw IOException("Ainda não há nenhuma versão publicada no GitHub.", e)
        } catch (e: Exception) {
            throw IOException("Não foi possível verificar as atualizações. Confira a internet e tente de novo.", e)
        }
    }

    fun isNewer(version: String, installed: String): Boolean {
        val a = numbers(version)
        val b = numbers(installed)
        for (i in 0 until maxOf(a.size, b.size)) {
            val diff = a.getOrElse(i) { 0 } - b.getOrElse(i) { 0 }
            if (diff != 0) return diff > 0
        }
        return false
    }

    fun message(version: String, installed: String) =
        if (version == installed) "Você está na versão $installed, a mesma versão que está no GitHub."
        else "Você está na versão $installed e no GitHub está a versão $version."

    /** Baixa direto para o instalador do Android e só confirma se o SHA-256 bater. */
    fun install(ctx: Context, release: Release, progress: (Int) -> Unit) {
        val installer = ctx.packageManager.packageInstaller
        val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
        params.setAppPackageName(ctx.packageName)
        // O Android 12+ dispensa a confirmação quando o app atualiza a si mesmo e já tem permissão.
        if (Build.VERSION.SDK_INT >= 31)
            params.setRequireUserAction(PackageInstaller.SessionParams.USER_ACTION_NOT_REQUIRED)
        val id = installer.createSession(params)
        try {
            installer.openSession(id).use { session ->
                val digest = MessageDigest.getInstance("SHA-256")
                val conn = open(release.url!!)
                val total = conn.contentLengthLong
                conn.inputStream.use { input ->
                    session.openWrite("bvnc.apk", 0, total).use { out ->
                        val buf = ByteArray(65536)
                        var done = 0L
                        var shown = -1
                        while (true) {
                            val n = input.read(buf)
                            if (n < 0) break
                            digest.update(buf, 0, n)
                            out.write(buf, 0, n)
                            done += n
                            val percent = if (total > 0) (done * 100 / total).toInt() else 0
                            if (percent != shown) { shown = percent; progress(percent) }
                        }
                        session.fsync(out)
                    }
                }
                if (digest.digest().joinToString("") { "%02x".format(it) } != release.sha256)
                    throw IOException("O arquivo baixado não confere com o do GitHub. Nada foi instalado.")
                // MUTABLE: o sistema devolve o resultado dentro do Intent.
                val flags = PendingIntent.FLAG_UPDATE_CURRENT or
                    (if (Build.VERSION.SDK_INT >= 31) PendingIntent.FLAG_MUTABLE else 0)
                session.commit(PendingIntent.getBroadcast(
                    ctx, id, Intent(ctx, UpdateReceiver::class.java), flags).intentSender)
            }
        } catch (e: Exception) {
            try { installer.abandonSession(id) } catch (_: Exception) {}
            throw e
        }
    }

    private fun numbers(version: String) = version.split(".").map { it.toInt() }

    private fun open(url: String) = (URL(url).openConnection() as HttpURLConnection).apply {
        connectTimeout = 20_000
        readTimeout = 20_000
    }
}

/** Resultado da instalação. Quando dá certo, o Android fecha o app e isto não aparece. */
class UpdateReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent) {
        when (intent.getIntExtra(PackageInstaller.EXTRA_STATUS, PackageInstaller.STATUS_FAILURE)) {
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                @Suppress("DEPRECATION")
                val confirm = intent.getParcelableExtra<Intent>(Intent.EXTRA_INTENT) ?: return
                ctx.startActivity(confirm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            }
            PackageInstaller.STATUS_SUCCESS -> {}
            PackageInstaller.STATUS_FAILURE_ABORTED -> show(ctx, "Atualização cancelada")
            else -> show(ctx, "Não foi possível instalar: " + intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE))
        }
    }

    private fun show(ctx: Context, text: String) = Toast.makeText(ctx, text, Toast.LENGTH_LONG).show()
}

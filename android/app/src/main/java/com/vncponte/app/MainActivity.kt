package com.vncponte.app

import android.app.Activity
import android.app.AlertDialog
import android.content.Context
import android.content.Intent
import android.net.ConnectivityManager
import android.net.wifi.WifiManager
import android.os.Bundle
import android.view.View
import android.view.ViewGroup
import android.widget.BaseAdapter
import android.text.Editable
import android.text.TextWatcher
import android.text.method.PasswordTransformationMethod
import android.widget.Button
import android.widget.CheckBox
import android.widget.EditText
import android.widget.ImageButton
import android.widget.ListView
import android.widget.TextView
import org.json.JSONObject
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.Inet4Address
import java.net.InetAddress
import java.net.SocketTimeoutException

class MainActivity : Activity() {

    private lateinit var target: EditText
    private lateinit var password: EditText
    private lateinit var eye: ImageButton
    private lateinit var server: EditText
    private lateinit var status: TextView
    private lateinit var version: TextView
    private lateinit var savePassword: CheckBox
    private var listAdapter: BaseAdapter? = null
    private val found = mutableListOf<Triple<String, String, String>>() // (ip:porta, rótulo, id)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        // Soma as barras do sistema (status/navegação/recorte) ao espaçamento de 20dp.
        val pad = (20 * resources.displayMetrics.density).toInt()
        findViewById<View>(R.id.root).setOnApplyWindowInsetsListener { v, insets ->
            val i = insets.getInsets(android.view.WindowInsets.Type.systemBars() or
                android.view.WindowInsets.Type.displayCutout() or android.view.WindowInsets.Type.ime())
            v.setPadding(pad + i.left, pad + i.top, pad + i.right, pad + i.bottom)
            insets
        }
        target = findViewById(R.id.target)
        password = findViewById(R.id.password)
        eye = findViewById(R.id.show_password)
        eye.setOnClickListener { showPassword(password.transformationMethod != null) }
        server = findViewById(R.id.server)
        status = findViewById(R.id.status)
        version = findViewById(R.id.version)
        version.text = "versão ${installedVersion()}"
        findViewById<Button>(R.id.update).setOnClickListener { checkUpdates(asked = true) }
        savePassword = findViewById(R.id.save_password)

        val prefs = getSharedPreferences("cfg", Context.MODE_PRIVATE)
        savePassword.isChecked = prefs.getBoolean("save_password", true)
        // Vazio -> servidor padrão. Porta 22118 é do agente, não do servidor: remove.
        val savedServer = prefs.getString("server", "")!!.trim().removeSuffix(":$DIRECT_PORT")
        server.setText(savedServer.ifEmpty { getString(R.string.default_server) })

        // Ao mexer na ID/IP, a senha do campo é trocada pela senha salva daquele
        // computador ou apagada, se não houver nenhuma salva para ele.
        target.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
            override fun onTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
            override fun afterTextChanged(e: Editable) {
                password.setText(passwordFor(e.toString()) ?: "")
            }
        })
        target.setText(prefs.getString("target", ""))

        savePassword.setOnCheckedChangeListener { _, checked ->
            prefs.edit().putBoolean("save_password", checked).apply()
            if (!checked) PasswordStore.remove(this, listOf(target.text.toString()))
        }

        val list = findViewById<ListView>(R.id.lan_list)
        // Adapter próprio: getCount, getItem e getView leem a mesma lista (found).
        list.adapter = object : BaseAdapter() {
            override fun getCount() = found.size
            override fun getItem(position: Int) = found[position]
            override fun getItemId(position: Int) = position.toLong()
            override fun getView(position: Int, convertView: View?, parent: ViewGroup): View {
                val v = convertView ?: layoutInflater.inflate(android.R.layout.simple_list_item_2, parent, false)
                val (addr, label, _) = found[position]
                v.findViewById<TextView>(android.R.id.text1).apply { text = label; setTextColor(0xFFFFFFFF.toInt()) }
                v.findViewById<TextView>(android.R.id.text2).apply { text = addr; setTextColor(0xFFAAB4BE.toInt()) }
                return v
            }
        }.also { listAdapter = it }
        list.setOnItemClickListener { _, _, pos, _ ->
            val (addr, _, id) = found[pos]
            target.setText(addr)
            // A senha da ID (do QR Code ou salva) também vale aqui, e o IP pode ter sido de outro computador.
            scanned[id]?.let { scanned[addr] = it }
            passwordFor(id)?.let { password.setText(it) }
            if (password.text.isEmpty()) password.requestFocus()
        }

        findViewById<Button>(R.id.connect).setOnClickListener { connect() }
        findViewById<Button>(R.id.scan).setOnClickListener { scan() }
        findViewById<Button>(R.id.scan_qr).setOnClickListener {
            startActivityForResult(Intent(this, ScanActivity::class.java), REQUEST_QR)
        }
        scan()
        if (savedInstanceState == null) checkUpdates(asked = false)
    }

    private fun installedVersion() = packageManager.getPackageInfo(packageName, 0).versionName!!

    /** Ao abrir (asked = false), avisa uma vez por versão nova. Pelo botão, a resposta sempre aparece. */
    private fun checkUpdates(asked: Boolean) {
        if (updating) return
        val installed = installedVersion()
        if (asked) version.text = "Verificando atualizações…"
        Thread {
            val release = try { Updater.checkUpdates() } catch (e: Exception) {
                runOnUiThread {
                    version.text = "versão $installed"
                    if (asked) showUpdate(e.message!!, null)
                }
                return@Thread
            }
            runOnUiThread {
                val newer = Updater.isNewer(release.version, installed)
                version.text = "versão $installed" + if (newer) " · nova: ${release.version}" else ""
                val prefs = getSharedPreferences("cfg", Context.MODE_PRIVATE)
                if (asked || (newer && prefs.getString("notified_version", "") != release.version)) {
                    if (newer) prefs.edit().putString("notified_version", release.version).apply()
                    showUpdate(Updater.message(release.version, installed), release.takeIf { newer && it.url != null })
                }
            }
        }.start()
    }

    /** O botão Atualizar só aparece quando há um instalador para baixar. */
    private fun showUpdate(text: String, release: Release?) {
        if (isFinishing || isDestroyed) return
        val dialog = AlertDialog.Builder(this).setTitle("Atualização").setNegativeButton("Fechar", null)
        if (release == null) dialog.setMessage(text)
        else dialog.setMessage("$text\n\nO Android pode pedir para confirmar. O app fecha ao terminar; abra de novo.")
            .setPositiveButton("Atualizar") { _, _ -> update(release) }
        dialog.show()
    }

    private fun update(release: Release) {
        if (updating) return
        updating = true
        Thread {
            var error: String? = null
            try {
                Updater.install(applicationContext, release) { percent ->
                    runOnUiThread { version.text = "Baixando a versão ${release.version}: $percent%" }
                }
            } catch (e: Exception) {
                error = "Não foi possível atualizar: ${e.message}"
            }
            updating = false
            runOnUiThread {
                version.text = "versão ${installedVersion()}"
                error?.let { showUpdate(it, release) }
            }
        }.start()
    }

    private fun passwordFor(key: String) = scanned[PasswordStore.normalize(key)] ?: PasswordStore.get(this, key)

    /** Mostra ou esconde a senha, mantendo o cursor onde estava. */
    private fun showPassword(show: Boolean) {
        val start = maxOf(0, password.selectionStart)
        val end = maxOf(0, password.selectionEnd)
        password.transformationMethod = if (show) null else PasswordTransformationMethod.getInstance()
        password.setSelection(start, end)
        eye.setImageResource(if (show) R.drawable.ic_eye_off else R.drawable.ic_eye)
        eye.contentDescription = getString(if (show) R.string.hide_password else R.string.show_password)
    }

    override fun onStop() {
        super.onStop()
        showPassword(false)  // ao sair da tela, a senha volta a ficar escondida
    }

    private fun connect() {
        val t = target.text.toString().trim()
        if (t.isEmpty()) { status.text = "Digite a ID ou o IP"; return }
        getSharedPreferences("cfg", Context.MODE_PRIVATE).edit()
            .putString("target", t).putString("server", server.text.toString().trim()).apply()
        if (password.text.isEmpty()) { status.text = "Digite a senha"; password.requestFocus(); return }
        status.text = ""
        startActivityForResult(Intent(this, ViewerActivity::class.java)
            .putExtra("target", t)
            .putExtra("password", password.text.toString())
            .putExtra("server", server.text.toString().trim())
            .putExtra("save_password", savePassword.isChecked), REQUEST_VIEWER)
    }

    @Deprecated("API simples é suficiente aqui")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == REQUEST_QR) {
            val code = data?.getStringExtra(ScanActivity.EXTRA_TEXT)?.let { ConnectionCode.parse(it) } ?: return
            scanned.clear()
            for (key in listOf(code.id, code.target)) if (key.isNotEmpty()) scanned[PasswordStore.normalize(key)] = code.password
            target.setText(code.target)      // também troca a senha pela salva; por isso vem antes
            password.setText(code.password)
            if (code.server.isNotEmpty()) server.setText(code.server)
            status.text = "Dados lidos do QR Code. Toque em Conectar."
            return
        }
        data?.getStringExtra("error")?.let { status.text = it }
        // A senha pode ter sido apagada (senha incorreta): atualiza o campo.
        if (data?.getBooleanExtra("wrong_password", false) == true) scanned.clear()
        password.setText(passwordFor(target.text.toString()) ?: "")
    }

    /** Envia "VNCP?" em broadcast UDP; cada agente na rede responde com sua ID. */
    private fun scan() {
        status.text = "Buscando na rede local…"
        found.clear()
        listAdapter?.notifyDataSetChanged()
        Thread {
            val wifi = applicationContext.getSystemService(Context.WIFI_SERVICE) as WifiManager
            val lock = wifi.createMulticastLock("vncp").apply { setReferenceCounted(false); acquire() }
            val results = linkedMapOf<String, Pair<String, String>>()
            try {
                DatagramSocket().use { sock ->
                    sock.broadcast = true
                    sock.soTimeout = 400
                    val msg = "VNCP?".toByteArray()
                    val targets = broadcastAddresses() + InetAddress.getByName("255.255.255.255")
                    repeat(3) {
                        for (addr in targets.distinct()) {
                            try { sock.send(DatagramPacket(msg, msg.size, addr, DISCOVERY_PORT)) } catch (_: Exception) {}
                        }
                        val end = System.currentTimeMillis() + 500
                        while (System.currentTimeMillis() < end) {
                            try {
                                val buf = ByteArray(2048)
                                val p = DatagramPacket(buf, buf.size)
                                sock.receive(p)
                                val o = JSONObject(String(p.data, 0, p.length))
                                val ip = p.address.hostAddress ?: continue
                                val id = o.optString("id")
                                val pretty = if (id.length == 9) "${id.substring(0, 3)} ${id.substring(3, 6)} ${id.substring(6)}" else id
                                results["$ip:${o.optInt("port", DIRECT_PORT)}"] = "${o.optString("name")}  ·  ID $pretty" to id
                            } catch (_: SocketTimeoutException) { break }
                        }
                    }
                }
            } catch (e: Exception) {
                runOnUiThread { status.text = "Erro na busca: ${e.message}" }
            } finally {
                lock.release()
            }
            runOnUiThread {
                found.clear()
                results.forEach { (addr, v) -> found += Triple(addr, v.first, v.second) }
                listAdapter?.notifyDataSetChanged()
                if (status.text.startsWith("Buscando"))
                    status.text = if (found.isEmpty()) "Nenhum computador encontrado na rede" else ""
            }
        }.start()
    }

    /** Endereço de broadcast da sub-rede (ex.: 192.168.0.255), calculado pelo prefixo. */
    private fun broadcastAddresses(): List<InetAddress> {
        val cm = getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        val lp = cm.getLinkProperties(cm.activeNetwork) ?: return emptyList()
        return lp.linkAddresses.mapNotNull { la ->
            val a = la.address as? Inet4Address ?: return@mapNotNull null
            val ip = a.address.fold(0) { acc, b -> (acc shl 8) or (b.toInt() and 0xFF) }
            val mask = if (la.prefixLength == 0) 0 else -1 shl (32 - la.prefixLength)
            val bc = ip or mask.inv()
            InetAddress.getByAddress(byteArrayOf((bc ushr 24).toByte(), (bc ushr 16).toByte(), (bc ushr 8).toByte(), bc.toByte()))
        }
    }

    private companion object {
        const val REQUEST_VIEWER = 1
        const val REQUEST_QR = 2
        @Volatile var updating = false

        /** Senha lida do QR Code, por ID/IP. Só em memória, mas sobrevive ao girar a tela. */
        val scanned = mutableMapOf<String, String>()
    }
}

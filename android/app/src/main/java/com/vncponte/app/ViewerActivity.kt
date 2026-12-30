package com.vncponte.app

import android.app.Activity
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.os.Build
import android.os.Bundle
import android.text.Editable
import android.text.InputType
import android.text.TextWatcher
import android.view.Gravity
import android.view.KeyEvent
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.view.WindowInsets
import android.view.WindowManager
import android.view.inputmethod.EditorInfo
import android.view.inputmethod.InputMethodManager
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.HorizontalScrollView
import android.widget.LinearLayout
import android.widget.TextView
import org.json.JSONObject
import java.util.concurrent.Executors
import java.util.concurrent.Semaphore

class ViewerActivity : Activity(), RemoteView.Listener {

    private lateinit var remote: RemoteView
    private lateinit var status: TextView
    private lateinit var kbd: EditText
    private lateinit var dragBtn: Button

    @Volatile private var channel: Channel? = null
    @Volatile private var closing = false
    private val sender = Executors.newSingleThreadExecutor()

    // Buffer duplo: decodifica no bitmap de trás enquanto o da frente é exibido.
    private var front: Bitmap? = null
    private var back: Bitmap? = null
    private val swapped = Semaphore(1)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        buildUi()
        hideSystemBars()
        Thread(::runConnection, "conexao").start()
    }

    // ------------------------------------------------------------------ interface
    private fun buildUi() {
        val root = FrameLayout(this)
        remote = RemoteView(this).also { it.listener = this }
        root.addView(remote, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))

        status = TextView(this).apply {
            setTextColor(0xFFFFFFFF.toInt())
            setBackgroundColor(0x99000000.toInt())
            setPadding(16, 8, 16, 8)
            text = "Conectando…"
        }
        root.addView(status, FrameLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT, Gravity.TOP or Gravity.START))

        // Campo invisível que recebe o teclado do celular.
        kbd = EditText(this).apply {
            alpha = 0f
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS or
                InputType.TYPE_TEXT_VARIATION_VISIBLE_PASSWORD
            imeOptions = EditorInfo.IME_FLAG_NO_EXTRACT_UI or EditorInfo.IME_ACTION_SEND
            setText(SENTINEL)
            setSelection(1)
        }
        root.addView(kbd, FrameLayout.LayoutParams(1, 1, Gravity.BOTTOM))
        setupKeyboard()

        val bar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setBackgroundColor(0xCC101820.toInt())
            setPadding(8, 4, 8, 4)
        }
        fun btn(label: String, action: (Button) -> Unit) = Button(this).apply {
            text = label
            isAllCaps = false
            minWidth = 0
            minimumWidth = 0
            setTextColor(0xFFFFFFFF.toInt())
            setBackgroundResource(R.drawable.btn_bg)
            setPadding(28, 0, 28, 0)
            setOnClickListener { action(this) }
            bar.addView(this, LinearLayout.LayoutParams(WRAP_CONTENT, WRAP_CONTENT).apply { marginEnd = 8 })
        }
        btn("⌨ Teclado") { toggleKeyboard() }
        val prefs = getSharedPreferences("cfg", Context.MODE_PRIVATE)
        lateinit var padBtn: Button
        fun showModes() {
            padBtn.text = if (remote.touchpad) "🖱 Touchpad: sim" else "🖱 Touchpad: não"
            dragBtn.text = if (remote.dragMode) "✋ Arrastar: sim" else "✋ Arrastar: não"
        }
        // Touchpad e Arrastar usam o mesmo gesto (1 dedo): ligar um desliga o outro.
        padBtn = btn("") {
            remote.touchpad = !remote.touchpad
            if (remote.touchpad) remote.dragMode = false
            prefs.edit().putBoolean("touchpad", remote.touchpad).apply()
            showModes()
        }
        dragBtn = btn("") {
            remote.dragMode = !remote.dragMode
            if (remote.dragMode) remote.touchpad = false
            showModes()
        }
        remote.touchpad = prefs.getBoolean("touchpad", true)
        showModes()
        btn("▲") { send(json("t" to "scroll", "steps" to -3)) }
        btn("▼") { send(json("t" to "scroll", "steps" to 3)) }
        btn("Esc") { key(0xFF1B) }
        btn("Tab") { key(0xFF09) }
        btn("Enter") { key(0xFF0D) }
        btn("⌫") { key(0xFF08) }
        btn("←") { key(0xFF51) }
        btn("↑") { key(0xFF52) }
        btn("↓") { key(0xFF54) }
        btn("→") { key(0xFF53) }
        btn("Ajustar") { remote.fit() }
        btn("Sair") { finish() }

        val scroller = HorizontalScrollView(this).apply {
            isHorizontalScrollBarEnabled = false
            addView(bar)
        }
        root.addView(scroller, FrameLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT, Gravity.BOTTOM))
        // Android 15+ desenha atrás das barras do sistema: afasta a barra de botões
        // da barra de navegação e o texto de status do recorte da câmera.
        root.setOnApplyWindowInsetsListener { _, insets ->
            val (top, bottom) = if (Build.VERSION.SDK_INT >= 30) {
                val i = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout())
                i.top to i.bottom
            } else {
                @Suppress("DEPRECATION") insets.systemWindowInsetTop to insets.systemWindowInsetBottom
            }
            scroller.setPadding(0, 0, 0, bottom)
            (status.layoutParams as FrameLayout.LayoutParams).topMargin = top
            status.requestLayout()
            insets
        }
        setContentView(root)
    }

    private fun hideSystemBars() {
        if (Build.VERSION.SDK_INT >= 30) {
            window.insetsController?.hide(WindowInsets.Type.statusBars())
            window.insetsController?.systemBarsBehavior =
                android.view.WindowInsetsController.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
        } else {
            @Suppress("DEPRECATION")
            window.addFlags(WindowManager.LayoutParams.FLAG_FULLSCREEN)
        }
    }

    private fun toggleKeyboard() {
        val imm = getSystemService(Context.INPUT_METHOD_SERVICE) as InputMethodManager
        kbd.requestFocus()
        imm.showSoftInput(kbd, InputMethodManager.SHOW_IMPLICIT)
    }

    /**
     * Truque do "sentinela": o campo sempre contém um espaço. Se o texto cresce,
     * enviamos o que foi digitado; se o espaço some, foi um backspace.
     */
    private fun setupKeyboard() {
        var resetting = false
        kbd.addTextChangedListener(object : TextWatcher {
            override fun beforeTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
            override fun onTextChanged(s: CharSequence?, a: Int, b: Int, c: Int) {}
            override fun afterTextChanged(s: Editable) {
                if (resetting) return
                val t = s.toString()
                when {
                    t.isEmpty() -> key(0xFF08)
                    t.startsWith(SENTINEL) && t.length > 1 -> send(json("t" to "text", "text" to t.substring(1)))
                    t != SENTINEL -> send(json("t" to "text", "text" to t))
                    else -> return
                }
                resetting = true
                s.replace(0, s.length, SENTINEL)
                kbd.setSelection(1)
                resetting = false
            }
        })
        kbd.setOnEditorActionListener { _, _, _ -> key(0xFF0D); true }
        kbd.setOnKeyListener { _, code, ev ->
            if (ev.action != KeyEvent.ACTION_DOWN) return@setOnKeyListener false
            when (code) {
                KeyEvent.KEYCODE_DEL -> { key(0xFF08); true }
                KeyEvent.KEYCODE_ENTER -> { key(0xFF0D); true }
                else -> false
            }
        }
    }

    // ------------------------------------------------------------------ envio
    private fun send(obj: JSONObject) {
        val ch = channel ?: return
        sender.execute {
            try { ch.send(obj) } catch (_: Exception) { }
        }
    }

    private fun key(keysym: Int) = send(json("t" to "key", "keysym" to keysym))

    override fun onClick(nx: Float, ny: Float, button: String, count: Int) =
        send(json("t" to "click", "x" to nx, "y" to ny, "b" to button, "n" to count))

    override fun onMove(nx: Float, ny: Float) = send(json("t" to "move", "x" to nx, "y" to ny))

    override fun onDrag(nx: Float, ny: Float, phase: Int) = when (phase) {
        0 -> send(json("t" to "button", "x" to nx, "y" to ny, "b" to "left", "down" to true))
        1 -> send(json("t" to "move", "x" to nx, "y" to ny))
        else -> send(json("t" to "button", "x" to nx, "y" to ny, "b" to "left", "down" to false))
    }

    // ------------------------------------------------------------------ conexão
    private fun runConnection() {
        val target = intent.getStringExtra("target") ?: ""
        val password = intent.getStringExtra("password") ?: ""
        val server = intent.getStringExtra("server") ?: ""
        try {
            val res = Connector.connect(target, server) { msg -> runOnUiThread { status.text = msg } }
            channel = res.channel
            runOnUiThread { status.text = "Autenticando…" }
            val hello = try {
                Connector.authenticate(res.channel, password)
            } catch (e: WrongPasswordException) {
                PasswordStore.remove(this, listOf(target, idFromTarget(target)))
                throw e
            }
            if (intent.getBooleanExtra("save_password", true)) {
                PasswordStore.put(this, listOf(target, hello.optString("id")), password)
            }
            val title = "${hello.optString("name")} · ${res.mode}"
            runOnUiThread { status.text = title }

            var frames = 0
            var t0 = System.currentTimeMillis()
            while (!closing) {
                val m = res.channel.read()
                if (m.type != T_BIN) continue
                swapped.acquire()             // espera a tela usar o último quadro
                val bmp = decode(m.data)
                if (bmp == null) { swapped.release(); continue }
                runOnUiThread {
                    back = front
                    front = bmp
                    remote.setFrame(bmp)
                    swapped.release()
                }
                send(json("t" to "ack"))
                frames++
                val now = System.currentTimeMillis()
                if (now - t0 >= 2000) {
                    val fps = frames * 1000f / (now - t0)
                    runOnUiThread { status.text = "$title · %.0f fps".format(fps) }
                    frames = 0; t0 = now
                }
            }
        } catch (e: Exception) {
            if (!closing) {
                setResult(RESULT_CANCELED, Intent().putExtra("error", "Erro: ${e.message ?: e.javaClass.simpleName}")
                    .putExtra("wrong_password", e is WrongPasswordException))
                runOnUiThread { finish() }
            }
        }
    }

    /** Decodifica o JPEG reaproveitando a memória do bitmap de trás (evita lixo no GC). */
    private fun decode(data: ByteArray): Bitmap? {
        val opts = BitmapFactory.Options().apply {
            inMutable = true
            inBitmap = back
        }
        return try {
            BitmapFactory.decodeByteArray(data, 0, data.size, opts)
        } catch (_: IllegalArgumentException) {
            BitmapFactory.decodeByteArray(data, 0, data.size)
        }
    }

    override fun onDestroy() {
        closing = true
        channel?.close()
        sender.shutdownNow()
        super.onDestroy()
    }

    private fun idFromTarget(t: String) = PasswordStore.normalize(t).takeIf { s -> s.all { it.isDigit() } } ?: t

    companion object {
        private const val SENTINEL = " "
    }
}

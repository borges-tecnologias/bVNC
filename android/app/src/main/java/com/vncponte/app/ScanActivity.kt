package com.vncponte.app

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.ImageFormat
import android.graphics.SurfaceTexture
import android.hardware.camera2.CameraAccessException
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.hardware.camera2.CaptureRequest
import android.media.Image
import android.media.ImageReader
import android.os.Bundle
import android.os.Handler
import android.os.HandlerThread
import android.os.Looper
import android.util.Size
import android.view.Gravity
import android.view.Surface
import android.view.TextureView
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.view.WindowInsets
import android.widget.Button
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView

/**
 * Câmera para ler o QR Code do computador. Devolve o texto em EXTRA_TEXT.
 * A imagem é analisada no próprio celular (QrDecoder) e nunca é gravada.
 */
class ScanActivity : Activity(), TextureView.SurfaceTextureListener {
    private lateinit var root: FrameLayout
    private lateinit var preview: TextureView
    private lateinit var hint: TextView

    // Imagens são analisadas nesta thread; o resto da câmera responde na principal.
    private var thread: HandlerThread? = null
    private var handler: Handler? = null
    private var camera: CameraDevice? = null
    private var reader: ImageReader? = null
    private var surface: Surface? = null
    @Volatile private var running = false
    private var asked = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        asked = savedInstanceState?.getBoolean("asked") ?: false
        root = FrameLayout(this).apply { setBackgroundColor(Color.BLACK) }
        preview = TextureView(this).apply { surfaceTextureListener = this@ScanActivity }
        root.addView(preview, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT, Gravity.CENTER))

        val density = resources.displayMetrics.density
        val pad = (16 * density).toInt()
        val bar = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(0xCC101820.toInt())
        }
        hint = TextView(this).apply {
            text = HINT
            setTextColor(Color.WHITE)
            textSize = 16f
            gravity = Gravity.CENTER
        }
        bar.addView(hint, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        bar.addView(Button(this).apply {
            text = "Cancelar"
            setOnClickListener { finish() }
        }, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = pad / 2 })
        root.addView(bar, FrameLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT, Gravity.BOTTOM))
        bar.setPadding(pad, pad, pad, pad)
        root.setOnApplyWindowInsetsListener { _, insets ->
            bar.setPadding(pad, pad, pad, pad + insets.getInsets(WindowInsets.Type.systemBars()).bottom)
            insets
        }
        setContentView(root)
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putBoolean("asked", asked)
    }

    override fun onResume() {
        super.onResume()
        if (checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
            hint.text = HINT
            if (preview.isAvailable) start()
        } else if (!asked) {
            asked = true
            requestPermissions(arrayOf(Manifest.permission.CAMERA), 1)
        } else {
            hint.text = "Sem acesso à câmera. Permita em Configurações › Apps › bVNC › Permissões, ou digite os dados."
        }
    }

    override fun onPause() {
        stop()
        super.onPause()
    }

    // ------------------------------------------------------------ câmera
    private fun start() {
        if (running || checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) return
        val texture = preview.surfaceTexture ?: return
        running = true
        val t = HandlerThread("camera").also { it.start() }
        val h = Handler(t.looper)
        thread = t
        handler = h
        try {
            open(getSystemService(Context.CAMERA_SERVICE) as CameraManager, texture, h)
        } catch (e: CameraAccessException) {
            fail()
        } catch (e: IllegalArgumentException) {
            fail()
        }
    }

    @SuppressLint("MissingPermission") // conferida em start()
    private fun open(manager: CameraManager, texture: SurfaceTexture, h: Handler) {
        val ids = manager.cameraIdList
        val id = ids.firstOrNull {
            manager.getCameraCharacteristics(it).get(CameraCharacteristics.LENS_FACING) == CameraCharacteristics.LENS_FACING_BACK
        } ?: ids.firstOrNull() ?: return fail()
        val info = manager.getCameraCharacteristics(id)
        val size = chooseSize(info) ?: return fail()
        fitPreview(size)
        texture.setDefaultBufferSize(size.width, size.height)
        val out = Surface(texture)
        surface = out
        val images = ImageReader.newInstance(size.width, size.height, ImageFormat.YUV_420_888, 2)
        reader = images
        images.setOnImageAvailableListener({ r -> onImage(r) }, h)
        val modes = info.get(CameraCharacteristics.CONTROL_AF_AVAILABLE_MODES) ?: IntArray(0)
        val focus = CaptureRequest.CONTROL_AF_MODE_CONTINUOUS_PICTURE.takeIf { modes.contains(it) }

        val main = Handler(Looper.getMainLooper())
        val mine = thread
        manager.openCamera(id, object : CameraDevice.StateCallback() {
            override fun onOpened(device: CameraDevice) {
                if (!running || thread !== mine) { device.close(); return } // a tela já saiu
                camera = device
                try {
                    preview(device, out, images.surface, focus, main)
                } catch (e: CameraAccessException) {
                    fail()
                } catch (e: IllegalStateException) {
                    fail() // a tela fechou no meio da abertura
                } catch (e: IllegalArgumentException) {
                    fail()
                }
            }

            override fun onDisconnected(device: CameraDevice) { device.close() }
            override fun onError(device: CameraDevice, error: Int) { device.close(); fail() }
        }, main)
    }

    @Suppress("DEPRECATION") // a API nova pede mais código e não muda nada aqui
    private fun preview(device: CameraDevice, screen: Surface, analysis: Surface, focus: Int?, h: Handler) {
        val request = device.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW).apply {
            addTarget(screen)
            addTarget(analysis)
            if (focus != null) set(CaptureRequest.CONTROL_AF_MODE, focus)
        }
        device.createCaptureSession(listOf(screen, analysis), object : CameraCaptureSession.StateCallback() {
            override fun onConfigured(session: CameraCaptureSession) {
                if (!running || camera !== device) return
                try {
                    session.setRepeatingRequest(request.build(), null, h)
                } catch (e: CameraAccessException) {
                    fail()
                } catch (_: IllegalStateException) {
                    // sessão já fechada
                }
            }

            override fun onConfigureFailed(session: CameraCaptureSession) = fail()
        }, h)
    }

    /** A maior resolução até 1280x960: detalhe suficiente sem pesar na análise. */
    private fun chooseSize(info: CameraCharacteristics): Size? {
        val sizes = info.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP)
            ?.getOutputSizes(ImageFormat.YUV_420_888)?.sortedBy { it.width * it.height } ?: return null
        return sizes.lastOrNull { it.width <= 1280 && it.height <= 960 } ?: sizes.firstOrNull()
    }

    /** Amplia a prévia até cobrir a tela, sem distorcer (em pé, a imagem da câmera fica girada). */
    private fun fitPreview(size: Size) {
        val ratio = maxOf(size.width, size.height).toFloat() / minOf(size.width, size.height)
        val h = maxOf(root.height.toFloat(), root.width * ratio)
        preview.layoutParams = FrameLayout.LayoutParams((h / ratio).toInt(), h.toInt(), Gravity.CENTER)
    }

    private fun onImage(r: ImageReader) {
        if (!running) return
        val image = try { r.acquireLatestImage() } catch (_: IllegalStateException) { null } ?: return
        val width = image.width
        val height = image.height
        val luma = try { copyLuma(image) } catch (_: IllegalStateException) { return } finally { image.close() }
        val text = QrDecoder.decode(luma, width, height) ?: return
        runOnUiThread {
            if (!running) return@runOnUiThread
            if (ConnectionCode.parse(text) == null) {
                hint.text = "Este QR Code não é do bVNC."
                return@runOnUiThread
            }
            setResult(RESULT_OK, Intent().putExtra(EXTRA_TEXT, text))
            finish()
        }
    }

    /** Plano Y (tons de cinza), tirando a folga que a câmera pode deixar no fim das linhas. */
    private fun copyLuma(image: Image): ByteArray {
        val plane = image.planes[0]
        val out = ByteArray(image.width * image.height)
        for (y in 0 until image.height) {
            plane.buffer.position(y * plane.rowStride)
            plane.buffer.get(out, y * image.width, image.width)
        }
        return out
    }

    private fun fail() = runOnUiThread {
        if (running) hint.text = "Não foi possível abrir a câmera. Feche outros apps que a usem ou digite os dados."
    }

    private fun stop() {
        running = false
        camera?.close()
        camera = null
        val images = reader; val out = surface; val t = thread
        // O leitor fecha na thread que analisa as imagens, para não sumir no meio de uma.
        handler?.post {
            images?.close()
            out?.release()
            t?.quitSafely()
        }
        handler = null
        thread = null
        reader = null
        surface = null
    }

    // ------------------------------------------------------------ TextureView
    override fun onSurfaceTextureAvailable(texture: SurfaceTexture, width: Int, height: Int) = start()
    override fun onSurfaceTextureSizeChanged(texture: SurfaceTexture, width: Int, height: Int) {}
    override fun onSurfaceTextureUpdated(texture: SurfaceTexture) {}
    override fun onSurfaceTextureDestroyed(texture: SurfaceTexture): Boolean { stop(); return true }

    companion object {
        const val EXTRA_TEXT = "text"
        private const val HINT = "Aponte para o QR Code na tela do computador"
    }
}

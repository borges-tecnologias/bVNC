package com.vncponte.app

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Paint
import android.view.GestureDetector
import android.view.MotionEvent
import android.view.ScaleGestureDetector
import android.view.View

/**
 * Mostra a tela remota com zoom e deslocamento.
 *
 * Gestos:
 *   pinça (2 dedos)      -> zoom em torno dos dedos (até 8x)
 *   arrastar (1 dedo)    -> move a imagem (modo normal)
 *                           ou arrasta no computador (modo "arrastar": segura o botão esquerdo)
 *   toque                -> clique esquerdo
 *   toque duplo          -> clique duplo
 *   toque longo          -> clique direito
 *
 * Modo touchpad (como o de um notebook):
 *   arrastar (1 dedo)    -> move a seta do mouse, de qualquer ponto da tela
 *   arrastar (2 dedos)   -> move a imagem (quando há zoom)
 *   toque / duplo / longo -> clique / clique duplo / clique direito onde a seta estiver
 */
class RemoteView(context: Context) : View(context) {

    interface Listener {
        fun onClick(nx: Float, ny: Float, button: String, count: Int)
        fun onDrag(nx: Float, ny: Float, phase: Int) // 0 = início, 1 = movendo, 2 = fim
        fun onMove(nx: Float, ny: Float)
    }

    var listener: Listener? = null
    var dragMode = false
    var touchpad = false
        set(v) { field = v; invalidate() }

    // Posição da seta no modo touchpad (0..1). Começa no centro: o 1º movimento leva a seta para lá.
    private var cursorX = 0.5f
    private var cursorY = 0.5f
    private val cursorPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE; strokeWidth = 4f; color = 0xFF4FC3F7.toInt()
    }

    private var bitmap: Bitmap? = null
    private var scale = 1f
    private var minScale = 1f
    private var tx = 0f
    private var ty = 0f
    private val paint = Paint(Paint.FILTER_BITMAP_FLAG)

    private var dragging = false
    private var multiTouch = false

    fun setFrame(b: Bitmap) {
        val old = bitmap
        bitmap = b
        if (old == null || old.width != b.width || old.height != b.height) fit()
        invalidate()
    }

    /** Ajusta a imagem inteira na tela. */
    fun fit() {
        val b = bitmap ?: return
        if (width == 0 || height == 0) return
        minScale = minOf(width.toFloat() / b.width, height.toFloat() / b.height)
        scale = minScale
        clamp()
        invalidate()
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        super.onSizeChanged(w, h, oldw, oldh)
        val b = bitmap ?: return
        val wasFit = scale <= minScale * 1.01f
        minScale = minOf(w.toFloat() / b.width, h.toFloat() / b.height)
        if (wasFit) scale = minScale
        scale = scale.coerceAtLeast(minScale)
        clamp()
    }

    override fun onDraw(canvas: Canvas) {
        val b = bitmap ?: return
        canvas.save()
        canvas.translate(tx, ty)
        canvas.scale(scale, scale)
        canvas.drawBitmap(b, 0f, 0f, paint)
        canvas.restore()
        // Marca local da seta: responde na hora, sem esperar o próximo quadro do PC.
        if (touchpad) canvas.drawCircle(tx + cursorX * b.width * scale, ty + cursorY * b.height * scale, 18f, cursorPaint)
    }

    /** Move a seta pelo deslocamento do dedo e mantém a seta visível quando há zoom. */
    private fun moveCursor(dx: Float, dy: Float) {
        val b = bitmap ?: return
        cursorX = (cursorX + dx * TOUCHPAD_SPEED / (b.width * scale)).coerceIn(0f, 1f)
        cursorY = (cursorY + dy * TOUCHPAD_SPEED / (b.height * scale)).coerceIn(0f, 1f)
        val vx = tx + cursorX * b.width * scale
        val vy = ty + cursorY * b.height * scale
        val m = 0.15f * minOf(width, height)
        if (vx < m) tx += m - vx else if (vx > width - m) tx -= vx - (width - m)
        if (vy < m) ty += m - vy else if (vy > height - m) ty -= vy - (height - m)
        clamp()
        invalidate()
        listener?.onMove(cursorX, cursorY)
    }

    /** Ponto do clique: onde a seta está (touchpad) ou onde o dedo tocou. */
    private fun clickPoint(e: MotionEvent) = if (touchpad) cursorX to cursorY else norm(e.x, e.y)

    /** Mantém a imagem dentro da tela; centraliza quando menor que a tela. */
    private fun clamp() {
        val b = bitmap ?: return
        val cw = b.width * scale
        val ch = b.height * scale
        tx = if (cw <= width) (width - cw) / 2 else tx.coerceIn(width - cw, 0f)
        ty = if (ch <= height) (height - ch) / 2 else ty.coerceIn(height - ch, 0f)
    }

    /** Coordenada da tela do celular -> posição normalizada (0..1) na tela remota. */
    private fun norm(x: Float, y: Float): Pair<Float, Float>? {
        val b = bitmap ?: return null
        val nx = (x - tx) / scale / b.width
        val ny = (y - ty) / scale / b.height
        if (nx < 0f || nx > 1f || ny < 0f || ny > 1f) return null
        return nx to ny
    }

    private val scaleDetector = ScaleGestureDetector(context, object : ScaleGestureDetector.SimpleOnScaleGestureListener() {
        override fun onScale(d: ScaleGestureDetector): Boolean {
            val newScale = (scale * d.scaleFactor).coerceIn(minScale, minScale * 8f)
            val f = newScale / scale
            // zoom em torno do ponto entre os dedos
            tx = d.focusX - (d.focusX - tx) * f
            ty = d.focusY - (d.focusY - ty) * f
            scale = newScale
            clamp()
            invalidate()
            return true
        }
    })

    private val gestureDetector = GestureDetector(context, object : GestureDetector.SimpleOnGestureListener() {
        override fun onScroll(e1: MotionEvent?, e2: MotionEvent, dx: Float, dy: Float): Boolean {
            if (dragMode && !multiTouch) return false
            if (touchpad && !multiTouch) { moveCursor(-dx, -dy); return true }
            tx -= dx
            ty -= dy
            clamp()
            invalidate()
            return true
        }

        override fun onSingleTapConfirmed(e: MotionEvent): Boolean {
            clickPoint(e)?.let { (x, y) -> listener?.onClick(x, y, "left", 1) }
            return true
        }

        override fun onDoubleTap(e: MotionEvent): Boolean {
            clickPoint(e)?.let { (x, y) -> listener?.onClick(x, y, "left", 2) }
            return true
        }

        override fun onLongPress(e: MotionEvent) {
            if (dragMode || multiTouch) return
            clickPoint(e)?.let { (x, y) ->
                performHapticFeedback(android.view.HapticFeedbackConstants.LONG_PRESS)
                listener?.onClick(x, y, "right", 1)
            }
        }
    })

    init {
        gestureDetector.setIsLongpressEnabled(true)
        setBackgroundColor(0xFF000000.toInt())
    }

    override fun onTouchEvent(e: MotionEvent): Boolean {
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN -> multiTouch = false
            MotionEvent.ACTION_POINTER_DOWN -> {
                multiTouch = true
                if (dragging) endDrag(e.getX(0), e.getY(0))
            }
        }
        scaleDetector.onTouchEvent(e)
        if (dragMode && !multiTouch) handleDrag(e)
        gestureDetector.onTouchEvent(e)
        return true
    }

    private var downX = 0f
    private var downY = 0f

    /** Modo arrastar: segura o botão esquerdo no computador enquanto o dedo se move. */
    private fun handleDrag(e: MotionEvent) {
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN -> { downX = e.x; downY = e.y }
            MotionEvent.ACTION_MOVE -> {
                val moved = Math.hypot((e.x - downX).toDouble(), (e.y - downY).toDouble()) > 12
                if (!dragging && moved) {
                    norm(downX, downY)?.let { (x, y) -> listener?.onDrag(x, y, 0); dragging = true }
                }
                if (dragging) norm(e.x, e.y)?.let { (x, y) -> listener?.onDrag(x, y, 1) }
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> if (dragging) endDrag(e.x, e.y)
        }
    }

    private fun endDrag(x: Float, y: Float) {
        val b = bitmap
        val (nx, ny) = norm(x, y) ?: if (b != null)
            ((x - tx) / scale / b.width).coerceIn(0f, 1f) to ((y - ty) / scale / b.height).coerceIn(0f, 1f)
        else 0f to 0f
        listener?.onDrag(nx, ny, 2)
        dragging = false
    }

    companion object {
        private const val TOUCHPAD_SPEED = 1.5f // >1: atravessa a tela com menos movimento do dedo
    }
}

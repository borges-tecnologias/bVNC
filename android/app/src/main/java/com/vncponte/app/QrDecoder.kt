package com.vncponte.app

import kotlin.math.abs
import kotlin.math.hypot

/**
 * Leitor de QR Code sem dependências, feito para os códigos do bVNC
 * (agent/qr.py): modo byte, correção de erro nível M, versões 1 a 10.
 * Outros QR Codes são ignorados (retorna null).
 *
 * Etapas: preto e branco -> três cantos -> versão (pela linha pontilhada) ->
 * quarto ponto (marca de alinhamento) -> leitura dos módulos -> correção de erro.
 */
object QrDecoder {
    private class Point(val x: Double, val y: Double)
    private class Finder(var x: Double, var y: Double, var size: Double, var hits: Int)

    /** Bytes de correção por bloco e tamanho dos blocos de dados, nível M (igual a qr.py). */
    private class Layout(val ecc: Int, vararg val blocks: Int)
    private val LAYOUTS = arrayOf(
        Layout(10, 16), Layout(16, 28), Layout(26, 44), Layout(18, 32, 32), Layout(24, 43, 43),
        Layout(16, 27, 27, 27, 27), Layout(18, 31, 31, 31, 31), Layout(22, 38, 38, 39, 39),
        Layout(22, 36, 36, 36, 37, 37), Layout(26, 43, 43, 43, 43, 44))
    private val ALIGN = arrayOf(
        intArrayOf(), intArrayOf(6, 18), intArrayOf(6, 22), intArrayOf(6, 26), intArrayOf(6, 30),
        intArrayOf(6, 34), intArrayOf(6, 22, 38), intArrayOf(6, 24, 42), intArrayOf(6, 26, 46), intArrayOf(6, 28, 50))

    /** luma: um byte por pixel (plano Y da câmera), linha a linha, sem folga entre as linhas. */
    fun decode(luma: ByteArray, width: Int, height: Int): String? {
        val img = Bits(luma, width, height)
        for (corners in cornerSets(findFinders(img))) {
            val (tl, tr, bl) = corners
            val versions = (1..10).sortedByDescending { timingScore(img, tl, tr, bl, it) }.take(3)
            for (version in versions) {
                for (map in mappings(img, tl, tr, bl, version)) {
                    read(img, map, version)?.let { return it }
                }
            }
        }
        return null
    }

    // ---------------------------------------------------------------- preto e branco
    /** Limiar local: cada pixel é comparado com a média da vizinhança (tolera sombra e reflexo). */
    private class Bits(luma: ByteArray, val w: Int, val h: Int) {
        private val dark = BooleanArray(w * h)

        init {
            val sum = IntArray((w + 1) * (h + 1))
            for (y in 0 until h) {
                var row = 0
                for (x in 0 until w) {
                    row += luma[y * w + x].toInt() and 0xFF
                    sum[(y + 1) * (w + 1) + x + 1] = sum[y * (w + 1) + x + 1] + row
                }
            }
            val r = maxOf(w, h) / 16
            for (y in 0 until h) {
                val y0 = maxOf(0, y - r); val y1 = minOf(h, y + r + 1)
                for (x in 0 until w) {
                    val x0 = maxOf(0, x - r); val x1 = minOf(w, x + r + 1)
                    val total = sum[y1 * (w + 1) + x1] - sum[y0 * (w + 1) + x1] - sum[y1 * (w + 1) + x0] + sum[y0 * (w + 1) + x0]
                    val area = (y1 - y0) * (x1 - x0)
                    dark[y * w + x] = (luma[y * w + x].toInt() and 0xFF) * area * 10L < total * 9L
                }
            }
        }

        operator fun get(x: Int, y: Int) = x in 0 until w && y in 0 until h && dark[y * w + x]
        fun at(p: Point) = get(Math.floor(p.x).toInt(), Math.floor(p.y).toInt())
    }

    // ---------------------------------------------------------------- cantos
    /** Proporção 1:1:3:1:1 (preto, branco, preto, branco, preto). */
    private fun looksLikeFinder(run: IntArray): Boolean {
        val total = run.sum()
        if (total < 7 || run.any { it == 0 }) return false
        val unit = total / 7.0
        val slack = maxOf(unit * 0.6, 1.0)
        return abs(run[0] - unit) <= slack && abs(run[1] - unit) <= slack && abs(run[2] - 3 * unit) <= 3 * slack &&
            abs(run[3] - unit) <= slack && abs(run[4] - unit) <= slack
    }

    /** Mede o padrão nos dois sentidos a partir de (x, y). Retorna (deslocamento do centro, tamanho). */
    private fun crossCheck(img: Bits, x: Int, y: Int, dx: Int, dy: Int, limit: Int): Pair<Double, Int>? {
        if (!img[x, y]) return null
        val run = IntArray(5)
        val ends = IntArray(2)
        for (side in 0..1) {
            val dir = if (side == 0) -1 else 1
            var i = if (side == 0) 0 else 1
            for (k in 0..2) {
                val want = k != 1
                var n = 0
                while (n <= limit && inside(img, x + dir * i * dx, y + dir * i * dy) &&
                    img[x + dir * i * dx, y + dir * i * dy] == want) { n++; i++ }
                run[2 + dir * k] += n
                if (k == 0) ends[side] = i
            }
        }
        if (!looksLikeFinder(run)) return null
        return Pair((ends[1] - ends[0]) / 2.0, run.sum())
    }

    private fun inside(img: Bits, x: Int, y: Int) = x in 0 until img.w && y in 0 until img.h

    private fun findFinders(img: Bits): List<Finder> {
        val found = ArrayList<Finder>()
        val step = maxOf(1, img.h / 480)
        for (y in 0 until img.h step step) {
            val run = IntArray(5)
            var x = 0
            var current = false
            var length = 0
            while (x <= img.w) {
                val v = x < img.w && img[x, y]
                if (v == current && x < img.w) { length++; x++; continue }
                for (i in 0..3) run[i] = run[i + 1]
                run[4] = length
                // current = cor da faixa que acabou; o padrão termina em preto
                if (current && looksLikeFinder(run)) addFinder(img, found, x - run[4] - run[3] - run[2] / 2 - 1, y, run.sum())
                current = v
                length = 1
                x++
            }
        }
        return found.filter { it.hits >= 2 }.sortedByDescending { it.hits }.take(10)
    }

    private fun addFinder(img: Bits, found: MutableList<Finder>, x: Int, y: Int, total: Int) {
        val (oy, sizeY) = crossCheck(img, x, y, 0, 1, total) ?: return
        val cy = y + oy
        val (ox, sizeX) = crossCheck(img, x, cy.toInt(), 1, 0, total) ?: return
        val cx = x + ox
        val size = (sizeX + sizeY) / 2.0
        for (f in found) {
            if (abs(f.x - cx) < size / 3 && abs(f.y - cy) < size / 3) {
                f.x = (f.x * f.hits + cx) / (f.hits + 1)
                f.y = (f.y * f.hits + cy) / (f.hits + 1)
                f.size = (f.size * f.hits + size) / (f.hits + 1)
                f.hits++
                return
            }
        }
        found += Finder(cx, cy, size, 1)
    }

    /** Trios que formam um "L", do mais para o menos provável: (cima-esquerda, cima-direita, baixo-esquerda). */
    private fun cornerSets(f: List<Finder>): List<Triple<Point, Point, Point>> {
        val out = ArrayList<Pair<Double, Triple<Point, Point, Point>>>()
        for (corner in f.indices) for (i in f.indices) for (j in i + 1 until f.size) {
            if (corner == i || corner == j) continue
            val c = f[corner]; val a = f[i]; val b = f[j]
            val biggest = maxOf(a.size, b.size, c.size)
            if (biggest > 2 * minOf(a.size, b.size, c.size)) continue
            val ax = a.x - c.x; val ay = a.y - c.y; val bx = b.x - c.x; val by = b.y - c.y
            val la = hypot(ax, ay); val lb = hypot(bx, by)
            if (minOf(la, lb) < biggest * 1.2) continue
            val cos = abs(ax * bx + ay * by) / (la * lb)
            val ratio = maxOf(la, lb) / minOf(la, lb)
            if (cos > 0.5 || ratio > 1.8) continue
            val right = ax * by - ay * bx > 0  // no sentido da imagem (y para baixo)
            val tr = if (right) a else b
            val bl = if (right) b else a
            out += Pair(cos + (ratio - 1) + (biggest / minOf(a.size, b.size, c.size) - 1),
                Triple(Point(c.x + 0.5, c.y + 0.5), Point(tr.x + 0.5, tr.y + 0.5), Point(bl.x + 0.5, bl.y + 0.5)))
        }
        return out.sortedBy { it.first }.take(6).map { it.second }
    }

    // ---------------------------------------------------------------- geometria
    /** Perspectiva: módulo (coluna, linha) -> pixel, a partir de quatro pontos correspondentes. */
    private class Mapping(src: Array<Point>, dst: Array<Point>) {
        private val h: DoubleArray

        init {
            val m = Array(8) { DoubleArray(9) }
            for (i in 0..3) {
                val s = src[i]; val d = dst[i]
                m[2 * i] = doubleArrayOf(s.x, s.y, 1.0, 0.0, 0.0, 0.0, -s.x * d.x, -s.y * d.x, d.x)
                m[2 * i + 1] = doubleArrayOf(0.0, 0.0, 0.0, s.x, s.y, 1.0, -s.x * d.y, -s.y * d.y, d.y)
            }
            for (c in 0..7) {
                var p = c
                for (r in c + 1..7) if (abs(m[r][c]) > abs(m[p][c])) p = r
                val t = m[c]; m[c] = m[p]; m[p] = t
                for (r in 0..7) {
                    if (r == c) continue
                    val f = m[r][c] / m[c][c]
                    for (k in c..8) m[r][k] -= f * m[c][k]
                }
            }
            h = DoubleArray(8) { m[it][8] / m[it][it] }
        }

        fun map(x: Double, y: Double): Point {
            val d = h[6] * x + h[7] * y + 1
            return Point((h[0] * x + h[1] * y + h[2]) / d, (h[3] * x + h[4] * y + h[5]) / d)
        }
    }

    private fun mapping(tl: Point, tr: Point, bl: Point, n: Int, at: Double, fourth: Point) = Mapping(
        arrayOf(Point(3.5, 3.5), Point(n - 3.5, 3.5), Point(3.5, n - 3.5), Point(at, at)),
        arrayOf(tl, tr, bl, fourth))

    private fun flat(tl: Point, tr: Point, bl: Point, n: Int) =
        mapping(tl, tr, bl, n, n - 3.5, Point(tr.x + bl.x - tl.x, tr.y + bl.y - tl.y))

    /** Quanto as linhas pontilhadas entre os cantos alternam como deveriam nessa versão (0 a 1). */
    private fun timingScore(img: Bits, tl: Point, tr: Point, bl: Point, version: Int): Double {
        val n = 17 + 4 * version
        val map = flat(tl, tr, bl, n)
        var ok = 0
        for (i in 8 until n - 8) {
            if (img.at(map.map(i + 0.5, 6.5)) == (i % 2 == 0)) ok++
            if (img.at(map.map(6.5, i + 0.5)) == (i % 2 == 0)) ok++
        }
        return ok / (2.0 * (n - 16))
    }

    private fun mappings(img: Bits, tl: Point, tr: Point, bl: Point, version: Int): List<Mapping> {
        val n = 17 + 4 * version
        val guess = flat(tl, tr, bl, n)
        if (version == 1) return listOf(guess)
        // Procura a marca de alinhamento (5x5) perto de onde ela estaria sem perspectiva.
        val at = n - 6.5
        var best = 0
        var hits = ArrayList<Point>()
        val reach = 5.0 + version / 2.0
        var dy = -reach
        while (dy <= reach) {
            var dx = -reach
            while (dx <= reach) {
                var score = 0
                for (r in -2..2) for (c in -2..2) {
                    val dark = maxOf(abs(r), abs(c)) != 1
                    if (img.at(guess.map(at + dx + c, at + dy + r)) == dark) score++
                }
                if (score > best) { best = score; hits = ArrayList() }
                if (score == best) hits.add(guess.map(at + dx, at + dy))
                dx += 0.25
            }
            dy += 0.25
        }
        val out = ArrayList<Mapping>()
        if (best >= 21) {
            // Junta os acertos vizinhos (a mesma marca) e usa o centro de cada grupo.
            val near = hypot(tr.x - tl.x, tr.y - tl.y) / (n - 7) * 2
            val groups = ArrayList<ArrayList<Point>>()
            for (p in hits) {
                val g = groups.firstOrNull { hypot(it[0].x - p.x, it[0].y - p.y) < near }
                if (g != null) g.add(p) else groups.add(arrayListOf(p))
            }
            for (g in groups.sortedByDescending { it.size }.take(3)) {
                val center = Point(mean(g) { it.x }, mean(g) { it.y })
                out += mapping(tl, tr, bl, n, at, center)
            }
        }
        out += guess
        return out
    }

    private fun mean(points: List<Point>, f: (Point) -> Double): Double {
        var s = 0.0
        for (p in points) s += f(p)
        return s / points.size
    }

    // ---------------------------------------------------------------- leitura
    private fun read(img: Bits, map: Mapping, version: Int): String? {
        val n = 17 + 4 * version
        val m = Array(n) { r -> BooleanArray(n) { c ->
            var votes = 0
            for (i in -1..1) for (j in -1..1) if (img.at(map.map(c + 0.5 + j * 0.2, r + 0.5 + i * 0.2))) votes++
            votes >= 5
        } }
        val mask = readMask(m, n) ?: return null
        val reserved = reserved(version, n)

        val layout = LAYOUTS[version - 1]
        val total = layout.blocks.sum() + layout.ecc * layout.blocks.size
        val words = IntArray(total)
        var bit = 0
        var col = n - 1
        var up = true
        while (col > 0) {
            if (col == 6) col--
            for (i in 0 until n) {
                val r = if (up) n - 1 - i else i
                for (c in intArrayOf(col, col - 1)) {
                    if (reserved[r][c] || bit >= total * 8) continue
                    if (m[r][c] != masked(mask, r, c)) words[bit / 8] = words[bit / 8] or (0x80 shr (bit % 8))
                    bit++
                }
            }
            col -= 2
            up = !up
        }

        // Desfaz o entrelaçamento e corrige cada bloco.
        val count = layout.blocks.size
        val blocks = Array(count) { IntArray(layout.blocks[it] + layout.ecc) }
        var k = 0
        for (i in 0 until layout.blocks[count - 1]) for (b in 0 until count) if (i < layout.blocks[b]) blocks[b][i] = words[k++]
        for (i in 0 until layout.ecc) for (b in 0 until count) blocks[b][layout.blocks[b] + i] = words[k++]
        val data = ArrayList<Int>()
        for (b in 0 until count) {
            if (!ReedSolomon.correct(blocks[b], layout.ecc)) return null
            for (i in 0 until layout.blocks[b]) data.add(blocks[b][i])
        }
        return text(data, version)
    }

    private fun text(data: List<Int>, version: Int): String? {
        var pos = 0
        fun take(bits: Int): Int {
            var v = 0
            for (i in 0 until bits) { v = v shl 1 or (data[pos / 8] shr (7 - pos % 8) and 1); pos++ }
            return v
        }
        if (take(4) != 4) return null  // só modo byte
        val length = take(if (version < 10) 8 else 16)
        if (pos + length * 8 > data.size * 8) return null
        return String(ByteArray(length) { take(8).toByte() }, Charsets.UTF_8)
    }

    /** Máscara (0 a 7) gravada no formato; aceita até 3 bits errados. Só nível M. */
    private fun readMask(m: Array<BooleanArray>, n: Int): Int? {
        var a = 0
        var b = 0
        for (c in intArrayOf(0, 1, 2, 3, 4, 5, 7, 8)) a = a shl 1 or (if (m[8][c]) 1 else 0)
        for (r in intArrayOf(7, 5, 4, 3, 2, 1, 0)) a = a shl 1 or (if (m[r][8]) 1 else 0)
        for (i in 0..6) b = b shl 1 or (if (m[n - 1 - i][8]) 1 else 0)
        for (i in 0..7) b = b shl 1 or (if (m[8][n - 8 + i]) 1 else 0)
        var best = 4
        var mask: Int? = null
        for (k in 0..7) {
            var rem = k shl 10
            for (i in 14 downTo 10) if (rem shr i and 1 == 1) rem = rem xor (0x537 shl (i - 10))
            val code = (k shl 10 or rem) xor 0x5412
            val d = minOf(Integer.bitCount(code xor a), Integer.bitCount(code xor b))
            if (d < best) { best = d; mask = k }
        }
        return mask
    }

    private fun masked(mask: Int, r: Int, c: Int) = when (mask) {
        0 -> (r + c) % 2 == 0
        1 -> r % 2 == 0
        2 -> c % 3 == 0
        3 -> (r + c) % 3 == 0
        4 -> (r / 2 + c / 3) % 2 == 0
        5 -> r * c % 2 + r * c % 3 == 0
        6 -> (r * c % 2 + r * c % 3) % 2 == 0
        else -> ((r + c) % 2 + r * c % 3) % 2 == 0
    }

    /** Módulos que não carregam dados: cantos, formato, pontilhados, alinhamento e versão. */
    private fun reserved(version: Int, n: Int): Array<BooleanArray> {
        val out = Array(n) { r -> BooleanArray(n) { c ->
            (r < 9 && c < 9) || (r < 9 && c >= n - 8) || (r >= n - 8 && c < 9) || r == 6 || c == 6 ||
                (version >= 7 && ((r < 6 && c >= n - 11) || (c < 6 && r >= n - 11)))
        } }
        val centers = ALIGN[version - 1]
        for (r in centers) for (c in centers) {
            if ((r == 6 && (c == 6 || c == n - 7)) || (r == n - 7 && c == 6)) continue  // sobre os cantos
            for (i in -2..2) for (j in -2..2) out[r + i][c + j] = true
        }
        return out
    }
}

/** Correção de erro Reed-Solomon em GF(256), polinômio 0x11D. */
internal object ReedSolomon {
    private val exp = IntArray(512)
    private val log = IntArray(256)

    init {
        var x = 1
        for (i in 0..254) {
            exp[i] = x
            log[x] = i
            x = x shl 1
            if (x > 255) x = x xor 0x11D
        }
        for (i in 255..511) exp[i] = exp[i - 255]
    }

    private fun mul(a: Int, b: Int) = if (a == 0 || b == 0) 0 else exp[log[a] + log[b]]
    private fun div(a: Int, b: Int) = if (a == 0) 0 else exp[log[a] + 255 - log[b]]

    /** Polinômio com o termo de menor grau primeiro, avaliado em x. */
    private fun eval(p: IntArray, x: Int): Int {
        var y = 0
        for (i in p.indices.reversed()) y = mul(y, x) xor p[i]
        return y
    }

    /** Corrige block (dados + correção) no lugar. false = erros demais. */
    fun correct(block: IntArray, ecc: Int): Boolean {
        val syndromes = IntArray(ecc) { i ->
            var y = 0
            for (v in block) y = mul(y, exp[i]) xor v
            y
        }
        if (syndromes.all { it == 0 }) return true

        // Berlekamp-Massey: polinômio cujas raízes indicam onde estão os erros.
        var sigma = IntArray(ecc + 1).also { it[0] = 1 }
        var prev = sigma.copyOf()
        var errors = 0
        var shift = 1
        var last = 1
        for (i in 0 until ecc) {
            var delta = syndromes[i]
            for (j in 1..errors) delta = delta xor mul(sigma[j], syndromes[i - j])
            if (delta == 0) { shift++; continue }
            val old = sigma.copyOf()
            val f = div(delta, last)
            for (j in shift..ecc) sigma[j] = sigma[j] xor mul(f, prev[j - shift])
            if (2 * errors <= i) {
                errors = i + 1 - errors
                prev = old
                last = delta
                shift = 1
            } else shift++
        }
        if (errors > ecc / 2) return false

        // Forney: valor de cada erro.
        val omega = IntArray(ecc)
        for (i in 0 until ecc) for (j in 0..i) omega[i] = omega[i] xor mul(syndromes[i - j], sigma[j])
        val derivative = IntArray(ecc) { if (it % 2 == 0) sigma[it + 1] else 0 }
        var fixed = 0
        for (pos in block.indices) {
            val power = block.size - 1 - pos
            val inverse = exp[(255 - power) % 255]
            if (eval(sigma, inverse) != 0) continue
            val d = eval(derivative, inverse)
            if (d == 0) return false
            block[pos] = block[pos] xor mul(exp[power], div(eval(omega, inverse), d))
            fixed++
        }
        return fixed == errors
    }
}

package com.vncponte.app

import org.json.JSONObject
import java.io.DataInputStream
import java.io.DataOutputStream
import java.io.IOException
import java.net.InetSocketAddress
import java.net.Socket
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec

const val T_JSON = 1
const val T_BIN = 2
const val SERVER_PORT = 22116
const val DIRECT_PORT = 22118
const val DISCOVERY_PORT = 22119
private const val MAX_LEN = 16 * 1024 * 1024

class WrongPasswordException : IOException("Senha incorreta")

/** Mensagem: [tipo:1][tamanho:4 big-endian][payload] — igual ao Python. */
class Message(val type: Int, val data: ByteArray) {
    val json: JSONObject get() = JSONObject(String(data, Charsets.UTF_8))
}

class Channel(val socket: Socket) {
    private val input = DataInputStream(socket.getInputStream().buffered(65536))
    private val output = DataOutputStream(socket.getOutputStream().buffered(8192))

    fun read(): Message {
        val type = input.readUnsignedByte()
        val len = input.readInt()
        if (len < 0 || len > MAX_LEN) throw IOException("tamanho inválido: $len")
        val buf = ByteArray(len)
        input.readFully(buf)
        return Message(type, buf)
    }

    @Synchronized
    fun send(obj: JSONObject) {
        val data = obj.toString().toByteArray(Charsets.UTF_8)
        output.writeByte(T_JSON)
        output.writeInt(data.size)
        output.write(data)
        output.flush()
    }

    fun close() = try { socket.close() } catch (_: IOException) {}
}

fun json(vararg pairs: Pair<String, Any?>) = JSONObject().apply { pairs.forEach { put(it.first, it.second) } }

fun hmacSha256Hex(key: String, msg: String): String {
    val mac = Mac.getInstance("HmacSHA256")
    mac.init(SecretKeySpec(key.toByteArray(), "HmacSHA256"))
    return mac.doFinal(msg.toByteArray()).joinToString("") { "%02x".format(it) }
}

fun openSocket(host: String, port: Int, timeoutMs: Int): Socket =
    Socket().apply {
        tcpNoDelay = true
        connect(InetSocketAddress(host, port), timeoutMs)
    }

/** "host:porta" -> Pair(host, porta). */
fun splitHostPort(s: String, defaultPort: Int): Pair<String, Int> {
    val t = s.trim()
    val i = t.lastIndexOf(':')
    return if (i > 0 && t.indexOf(':') == i) Pair(t.substring(0, i), t.substring(i + 1).toIntOrNull() ?: defaultPort)
    else Pair(t, defaultPort)
}

/**
 * Descobre como chegar no computador e devolve o canal já conectado.
 * Ordem: IP digitado -> (por ID) IPs da LAN -> IP público -> repetidor.
 */
object Connector {
    class Result(val channel: Channel, val mode: String)

    fun connect(target: String, server: String, log: (String) -> Unit): Result {
        val clean = target.replace(" ", "")
        if (!clean.all { it.isDigit() }) {
            val (host, port) = splitHostPort(clean, DIRECT_PORT)
            log("Conectando direto em $host:$port…")
            return Result(Channel(openSocket(host, port, 5000)), "direto")
        }
        if (server.isBlank()) throw IOException("Informe o servidor de ID para conectar pela ID")
        val (sHost, sPort) = splitHostPort(server, SERVER_PORT)

        log("Consultando ID no servidor…")
        val info = Channel(openSocket(sHost, sPort, 5000)).let { ch ->
            try {
                ch.send(json("t" to "lookup", "id" to clean))
                ch.read().json
            } finally { ch.close() }
        }
        when (info.optString("t")) {
            "info" -> {}
            "challenge" -> throw IOException(
                "$sHost:$sPort é um computador (agente), não o servidor de ID. " +
                "No campo do servidor use a porta $SERVER_PORT, ou deixe sem porta.")
            else -> throw IOException("Resposta inesperada do servidor: ${info.optString("t")}")
        }
        if (!info.optBoolean("found")) throw IOException("ID não encontrada no servidor. O agente foi iniciado com --server?")
        if (!info.optBoolean("online")) throw IOException("Computador offline")

        val port = info.optInt("port", DIRECT_PORT)
        val candidates = mutableListOf<String>()
        info.optJSONArray("lan")?.let { arr -> for (i in 0 until arr.length()) candidates += arr.getString(i) }
        info.optString("public_ip").takeIf { it.isNotEmpty() }?.let { candidates += it }

        for (ip in candidates) {
            log("Tentando direto $ip…")
            try {
                return Result(Channel(openSocket(ip, port, 1500)), "direto ($ip)")
            } catch (_: IOException) { }
        }

        log("Usando repetidor…")
        val ch = Channel(openSocket(sHost, sPort, 5000))
        ch.send(json("t" to "relay", "id" to clean))
        val r = ch.read().json
        if (r.optString("t") != "relay_ok") {
            ch.close()
            throw IOException("Repetidor falhou: ${r.optString("reason")}")
        }
        return Result(ch, "repetidor")
    }

    /** Desafio-resposta: a senha nunca trafega pela rede. Devolve o JSON "hello". */
    fun authenticate(ch: Channel, password: String): JSONObject {
        ch.socket.soTimeout = 15000
        val challenge = ch.read().json
        ch.send(json("t" to "auth", "mac" to hmacSha256Hex(password, challenge.getString("nonce"))))
        val hello = ch.read().json
        if (hello.optString("t") != "hello") throw WrongPasswordException()
        ch.socket.soTimeout = 0
        return hello
    }
}

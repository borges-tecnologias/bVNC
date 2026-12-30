package com.vncponte.app

import java.net.URLDecoder

/** Dados do QR Code mostrado pelo computador. O texto é montado em agent/prefs.py (qr_text). */
class ConnectionCode(val id: String, val target: String, val password: String, val server: String) {
    companion object {
        private const val PREFIX = "vncponte://conectar?"

        /** null se o texto não for um QR Code do bVNC. */
        fun parse(text: String): ConnectionCode? {
            if (!text.startsWith(PREFIX)) return null
            val fields = HashMap<String, String>()
            for (part in text.substring(PREFIX.length).split("&")) {
                val i = part.indexOf('=')
                if (i <= 0) continue
                fields[part.substring(0, i)] = try {
                    URLDecoder.decode(part.substring(i + 1), "UTF-8")
                } catch (_: IllegalArgumentException) {
                    return null
                }
            }
            // Sem servidor de ID, o computador manda o IP dele no lugar.
            val target = (fields["ip"] ?: fields["id"]).orEmpty()
            val password = fields["senha"].orEmpty()
            if (target.isEmpty() || password.isEmpty()) return null
            return ConnectionCode(fields["id"].orEmpty(), target, password, fields["servidor"].orEmpty())
        }
    }
}

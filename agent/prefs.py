"""Ajustes comuns às janelas do Ubuntu e do Windows: aparência, senha fixa e dados do QR Code."""
import string
from urllib.parse import quote

THEMES = [("dark", "Escuro"), ("light", "Claro"), ("system", "Igual ao sistema")]
ACCENTS = [("#1c71d8", "Azul"), ("#2ec27e", "Verde"), ("#9141ac", "Roxo"),
           ("#e66100", "Laranja"), ("#d6336c", "Rosa")]
DEFAULT_THEME = THEMES[0][0]
DEFAULT_ACCENT = ACCENTS[0][0]

MIN_PASSWORD, MAX_PASSWORD = 8, 32
_ALLOWED = set(string.ascii_letters + string.digits + string.punctuation)


def theme(cfg):
    value = cfg.get("theme")
    return value if value in dict(THEMES) else DEFAULT_THEME


def accent(cfg):
    value = str(cfg.get("accent", "")).lower()
    ok = len(value) == 7 and value[0] == "#" and all(c in string.hexdigits for c in value[1:])
    return value if ok else DEFAULT_ACCENT


def text_on(color):
    """Preto ou branco: o que tiver mais contraste sobre a cor (fórmula da WCAG)."""
    def linear(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (linear(int(color[i:i + 2], 16)) for i in (1, 3, 5))
    lum = 0.2126 * r + 0.7152 * g + 0.0722 * b
    return "#ffffff" if 1.05 / (lum + 0.05) >= (lum + 0.05) / 0.05 else "#000000"


def password_error(password):
    """Mensagem para o usuário, ou None se a senha fixa puder ser usada."""
    if len(password) < MIN_PASSWORD:
        return f"A senha precisa ter pelo menos {MIN_PASSWORD} caracteres"
    if len(password) > MAX_PASSWORD:
        return f"A senha pode ter no máximo {MAX_PASSWORD} caracteres"
    if not set(password) <= _ALLOWED:
        return "Use só letras sem acento, números e símbolos, sem espaços"
    return None


def qr_text(cfg, server, ips):
    """Conteúdo do QR Code. O app lê em ConnectionCode.kt; mudou aqui, mude lá."""
    fields = [("id", cfg["id"]), ("senha", cfg["password"])]
    if server:
        fields.append(("servidor", server))
    elif ips:  # sem servidor, a ID não resolve: o app conecta pelo IP
        fields.append(("ip", ips[0]))
    return "vncponte://conectar?" + "&".join(f"{k}={quote(v, safe='')}" for k, v in fields)

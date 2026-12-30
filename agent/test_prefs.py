"""Testes do QR Code e dos ajustes (rodam em qualquer sistema):  python agent/test_prefs.py"""
import prefs
import qr

# Exemplo publicado do cálculo de correção de erro ("HELLO WORLD", versão 1-M)
data = [32, 91, 11, 120, 209, 114, 220, 77, 67, 64, 236, 17, 236, 17, 236, 17]
assert qr._ecc(data, 10) == [196, 35, 39, 119, 235, 215, 231, 226, 93, 23]
assert qr._bch(7, 0x1F25, 12) == 0b000111110010010100          # versão 7
assert qr._bch(0, 0x537, 10) ^ 0x5412 == 0b101010000010010     # formato M, máscara 0
for size, version in ((14, 1), (15, 2), (62, 4), (63, 5), (213, 10)):
    assert len(qr.encode("a" * size)) == 17 + 4 * version
try:
    qr.encode("a" * 214)
    raise SystemExit("deveria recusar")
except ValueError:
    pass
side, rgb = qr.to_rgb(qr.encode("oi"), 300)
assert len(rgb) == side * side * 3 and rgb[:3] == b"\xff\xff\xff"

cfg = {"id": "123456789", "password": "a&b=c#1%"}
assert prefs.qr_text(cfg, "x.com:1", []) == \
    "vncponte://conectar?id=123456789&senha=a%26b%3Dc%231%25&servidor=x.com%3A1"
assert prefs.qr_text(cfg, "", ["10.0.0.2"]).endswith("&ip=10.0.0.2")
qr.encode(prefs.qr_text({"id": "1" * 9, "password": "%" * 32}, "s" * 60, []))  # maior caso real cabe

assert prefs.password_error("1234567") and prefs.password_error("senha com espaço")
assert prefs.password_error("Minha-Senha_9") is None
assert prefs.theme({}) == "dark" and prefs.theme({"theme": "?"}) == "dark"
assert prefs.accent({"accent": "vermelho"}) == prefs.DEFAULT_ACCENT
assert prefs.accent({"accent": "#AABBCC"}) == "#aabbcc"
assert prefs.text_on("#ffffff") == "#000000" and prefs.text_on("#000080") == "#ffffff"
print("ok")

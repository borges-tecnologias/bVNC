"""Teste do tradutor log -> estado da janela:  python3 agent/test_gui.py"""
from events import parse_event

assert parse_event("INFO portal: tela compartilhada: node=84 3440x1440") == ("screen", "Compartilhada")
assert parse_event("INFO agent: registrado no servidor x (IP público visto: 1.2.3.4)") == ("server", "Conectado")
assert parse_event("WARNING agent: sem conexão com o servidor (refused)") == ("server", "Sem conexão (tentando de novo)")
assert parse_event("INFO agent: visualizador conectado: ('1.2.3.4', 5) via direto") == ("viewer", 1)
assert parse_event("INFO agent: visualizador desconectado: ('1.2.3.4', 5)") == ("viewer", -1)
assert parse_event("Erro: [errno 98] address already in use")[0] == "error"
assert parse_event("OSError: [WinError 10048] Normalmente é permitida apenas uma utilização")[0] == "error"
assert parse_event("DEBUG asyncio: Using selector") is None
print("ok")

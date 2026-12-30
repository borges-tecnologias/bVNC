"""Tradução do log do agente para o estado da janela (Ubuntu e Windows)."""


def parse_event(line):
    """Linha do log do agente -> (campo, valor) para a interface, ou None."""
    rules = [
        ("tela compartilhada", ("screen", "Compartilhada")),
        ("Aguardando permissão", ("screen", "Aguardando permissão do GNOME…")),
        ("Não foi possível compartilhar", ("error", line.split(": ", 1)[-1])),
        ("Address already in use", ("error", "Porta 22118 em uso: já existe um agente rodando.")),
        ("10048", ("error", "Porta 22118 em uso: já existe um agente rodando.")),  # Windows (texto traduzido)
        ("registrado no servidor", ("server", "Conectado")),
        ("sem conexão com o servidor", ("server", "Sem conexão (tentando de novo)")),
        ("ID já usada", ("reload", None)),
        ("visualizador conectado", ("viewer", +1)),
        ("visualizador desconectado", ("viewer", -1)),
        ("senha errada", ("event", "Tentativa com senha errada")),
        ("sessão de compartilhamento encerrada", ("screen", "Encerrada pelo sistema")),
    ]
    for needle, ev in rules:
        if needle.lower() in line.lower():
            return ev
    return None

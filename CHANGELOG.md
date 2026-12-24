# Changelog

Formato baseado em [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/).

## [Não lançado]

### Adicionado
- **Modo touchpad** no app (padrão): arrastar o dedo em qualquer ponto move a seta do mouse,
  e o toque clica onde a seta está. Um anel azul mostra a posição da seta, a imagem acompanha a
  seta com zoom, e dois dedos movem a imagem. O botão "🖱 Touchpad" alterna para o toque direto,
  e a escolha fica salva.

### Planejado
- TLS ponta a ponta (agente ↔ app), com confirmação da impressão digital do certificado.
- *Hole punching* UDP para conexão direta entre redes diferentes sem repetidor.
- Vídeo H.264 (`x264enc` / `vaapih264enc` no Ubuntu, `MediaCodec` no Android).
- Agente para Windows com janela: especificação em `Windows/CLAUDE.md` e build em `Windows/build-windows.bat`.
- Vários monitores, área de transferência e áudio.

## [0.1.0] - 2026-12-24

Primeira versão.

### Adicionado
- **Servidor de ID e repetidor** (`server/server.py`): registro de ID → IPs em SQLite,
  consulta, relay quando a conexão direta falha, proteção contra tomada de ID por chave secreta.
- **Agente Ubuntu** (`agent/agent.py`, `agent/portal.py`): captura de tela no Wayland pelo
  xdg-desktop-portal + PipeWire, controle de mouse e teclado, ID e senha gerados
  automaticamente, permissão lembrada entre execuções, busca na rede local por UDP.
- **Janela GTK4/libadwaita** (`agent/gui.py`): ID, senha (mostrar, copiar, gerar nova),
  liga/desliga, servidor editável e estado ao vivo (tela, servidor, conexões).
- **App Android** (`android/`): conexão por ID ou IP com fallback para o repetidor,
  busca na rede local, zoom de até 8x, gestos de clique, clique direito e arraste, teclado,
  rolagem, senha salva por computador (criptografada com Android Keystore).
- Instaladores em `dist/`: `.deb` para Ubuntu e `.apk` para Android (`scripts/build-dist.sh`).
- Scripts do Windows para compilar o APK e rodar o servidor (`Windows/`).

### Corrigido durante o desenvolvimento
- App travava ao listar computadores encontrados na rede (adapter da lista).
- Porta do agente (22118) digitada no campo do servidor agora gera erro claro e é corrigida sozinha.
- Agente encerrava em silêncio a aceitação de conexões quando a porta já estava em uso.
- Fechar a janela pelo Ctrl+Q deixava o agente rodando.

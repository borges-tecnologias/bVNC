# Changelog

Formato baseado em [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/).

## [Não lançado]

### Planejado
- TLS ponta a ponta (agente ↔ app), com confirmação da impressão digital do certificado.
- *Hole punching* UDP para conexão direta entre redes diferentes sem repetidor.
- Vídeo H.264 (`x264enc` / `vaapih264enc` no Ubuntu, `MediaCodec` no Android).
- Vários monitores, área de transferência e áudio.

## [0.3.2] - 2026-12-30

### Corrigido
- Windows: a janela abre sempre no centro da tela. Antes, o Windows a colocava cada vez mais para a direita e para baixo.

## [0.3.1] - 2026-12-29

### Alterado
- Janelas do Ubuntu e do Windows: o botão de atualização saiu do topo e foi para **Ajustes › Atualização**.
  A faixa que avisa sobre versão nova continua no topo. No app Android, nada mudou.

## [0.3.0] - 2026-12-29

### Adicionado
- Botão **Atualização** no topo esquerdo do app e das janelas do Ubuntu e do Windows: compara a versão
  instalada com a última Release do GitHub, mostra as duas e, se houver versão nova, o botão **Atualizar**
  baixa, confere o SHA-256 e instala. No PC, o programa reabre sozinho.
- Ao abrir, todos verificam sozinhos: faixa no topo da janela no PC e aviso no app, uma vez por versão.

### Alterado
- O aplicativo agora se chama **bVNC** (antes, VNC Ponte), e os instaladores, `bvnc*`.
- Ubuntu: o pacote é `bvnc`, que substitui o `vncponte` sozinho, e os comandos são `bvnc`, `bvnc-agent` e
  `bvnc-server`. Se você inicia `vncponte-agent` ou `vncponte-server` por conta própria (systemd, scripts),
  troque o nome. O GNOME pode pedir a permissão de compartilhar a tela mais uma vez.
- A pasta de configuração e o identificador do app Android continuam iguais, para não perder ID, senhas e ajustes.

## [0.2.0] - 2026-12-24

### Adicionado
- **QR Code** nas janelas do Windows e do Ubuntu e botão **Ler QR Code** no app: preenche ID, senha e servidor.
- **Mostrar senha** (olhinho) ao lado do campo de senha no app.
- **Ajustes** nas janelas do Windows e do Ubuntu: tema (escuro, claro ou do sistema), cor e **senha fixa**.
- Tema escuro como padrão nas duas janelas.
- **Modo touchpad** no app (padrão): arrastar o dedo em qualquer ponto move a seta do mouse,
  e o toque clica onde a seta está. Um anel azul mostra a posição da seta, a imagem acompanha a
  seta com zoom, e dois dedos movem a imagem. O botão "🖱 Touchpad" alterna para o toque direto,
  e a escolha fica salva.
- **Agente para Windows 10/11** com janela (`agent/winscreen.py`, `agent/gui_win.py`), em
  `dist/vncponte-windows-0.2.0.exe`. O protocolo, o servidor e o app Android não mudaram.

### Corrigido
- App: a senha lida do QR Code não some mais ao escolher o mesmo computador em **Buscar na rede** nem quando a conexão falha.

### Limitações conhecidas (Windows)
- Sem elevação, não controla janelas de programas rodando como administrador, nem a tela de UAC ou de login.
- Só o monitor principal.
- A seta do mouse não aparece na imagem; no app, o anel azul do modo touchpad mostra a posição.
- `ImageGrab` é mais lento que DXGI Desktop Duplication.

### Corrigido
- O agente podia regravar uma cópia antiga da configuração e desfazer o que a janela mudou.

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

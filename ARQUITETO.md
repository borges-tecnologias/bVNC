# Arquitetura do VNC Ponte

## Visão geral

```
 ┌──────────────┐  registra ID+IPs   ┌───────────────────┐   consulta ID    ┌──────────────┐
 │ agent/       │ ─────────────────▶ │ server/           │ ◀─────────────── │ android/     │
 │ Ubuntu       │ ◀── pede relay ─── │ ID + repetidor    │ ── relay_ok ───▶ │ App Kotlin   │
 │ (Wayland)    │                    │ SQLite            │                  │ zoom, toque  │
 └──────┬───────┘                    └───────────────────┘                  └──────┬───────┘
        │              conexão direta (LAN ou IP público) quando possível          │
        └──────────────────────────────────────────────────────────────────────────┘
```

| Peça | Arquivo | Porta | Responsabilidade |
|---|---|---|---|
| Servidor de ID | `server/server.py` | 22116/tcp | Guarda ID → IP público, IPs da LAN, porta, último contato (SQLite). Faz o relay quando a conexão direta falha. |
| Agente | `agent/agent.py` | 22118/tcp | Autentica o visualizador, envia quadros JPEG, recebe mouse e teclado. |
| Descoberta | `agent/agent.py` | 22119/udp | Responde a `VNCP?` com ID, nome e porta. |
| Captura | `agent/portal.py` | — | xdg-desktop-portal (RemoteDesktop + ScreenCast) → PipeWire → GStreamer → JPEG. |
| Janela | `agent/gui.py` | — | GTK4/libadwaita; roda `agent.py` como processo filho e lê o log dele. |
| App | `android/` | — | Conexão, busca na LAN, zoom, gestos, senhas no Keystore. |

Tudo usa só a biblioteca padrão (Python) ou o SDK do Android, sem dependências de terceiros.

## Ordem de conexão do app

1. Digitou um **IP**: conecta direto em `IP:22118`.
2. Digitou uma **ID**: `lookup` no servidor e tenta, em ordem:
   IPs da LAN (1,5 s cada) → IP público → **repetidor** (`relay`).
3. Depois de conectado, o caminho não importa: o protocolo é o mesmo.

## Protocolo

Toda mensagem: `[tipo: 1 byte][tamanho: 4 bytes big-endian][dados]`. Tipo 1 = JSON (UTF-8), tipo 2 = JPEG.

### Servidor de ID (porta 22116)

```
agente  → servidor  {"t":"register","id","key","name","lan":[…],"port"}
servidor → agente   {"t":"registered","public_ip"} | {"t":"error","reason":"id_em_uso"}
agente  → servidor  {"t":"ping"} a cada 20 s           (desconecta após 60 s sem ping)

cliente → servidor  {"t":"lookup","id"}
servidor → cliente  {"t":"info","found","online","public_ip","lan","port","name"}

cliente → servidor  {"t":"relay","id"}
servidor → agente   {"t":"relay_request","session"}
agente  → servidor  (nova conexão) {"t":"relay_accept","session"}
servidor → cliente  {"t":"relay_ok"}  → a partir daqui o servidor só repassa bytes
```

`key` é um segredo aleatório de cada máquina: impede que outra máquina tome uma ID já registrada.

### Sessão de visualização (porta 22118 ou via relay)

```
agente  → cliente  {"t":"challenge","nonce","id"}
cliente → agente   {"t":"auth","mac": HMAC-SHA256(senha, nonce)}
agente  → cliente  {"t":"hello","w","h","name","id"}  ou  {"t":"denied"}
agente  → cliente  [JPEG] [JPEG] …   (no máximo 2 sem confirmação)
cliente → agente   {"t":"ack"}
                   {"t":"click","x","y","b":"left|right|middle","n"}
                   {"t":"button","x","y","b","down"} | {"t":"move","x","y"}
                   {"t":"scroll","steps"} | {"t":"key","keysym"} | {"t":"text","text"}
```

Coordenadas normalizadas de 0 a 1. Teclas usam *keysyms* do X11 (Enter = `0xff0d`).

## Decisões

| Decisão | Por quê |
|---|---|
| Captura pelo **xdg-desktop-portal** | No Wayland, nenhum programa lê a tela diretamente. O portal é a única via suportada pelo GNOME e dá também o controle de mouse e teclado. |
| **restore_token** salvo | O GNOME pergunta só na primeira vez. |
| **JPEG** por quadro + `ack` | É simples de decodificar no Android (`BitmapFactory`). O `ack` evita encher a fila em redes lentas. |
| **TCP com tamanho prefixado**, sem WebSocket | Zero dependências nos dois lados e fácil de ler. |
| **Desafio-resposta HMAC** | A senha nunca passa pela rede, nem pelo repetidor. |
| Janela roda o agente como **processo filho** | O portal roda um loop GLib próprio em outra thread. Juntar com o loop do GTK no mesmo processo daria conflito. |
| Portas **2211x** | Na máquina de desenvolvimento, as 2111x já são usadas pelo RustDesk (hbbs/hbbr). |
| Buffer duplo de bitmaps no Android | Reaproveita memória (`inBitmap`) sem rasgar a imagem durante o desenho. |

## Arquivos de configuração

| Onde | O quê |
|---|---|
| `~/.config/vncponte/config.json` (Ubuntu, 0600) | `id`, `password`, `key`, `name`, `restore_token`, `server` |
| `server/devices.db` | Banco do servidor de ID |
| Android: `shared_prefs/cfg.xml` | Último alvo e servidor |
| Android: `shared_prefs/senhas.xml` | Senhas cifradas com AES-GCM; a chave fica no Android Keystore |

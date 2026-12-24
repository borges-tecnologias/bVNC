# VNC Ponte

Acesso remoto feito do zero: o **Ubuntu (Wayland/GNOME)** compartilha a tela e o
**Android** visualiza e controla, com zoom. Você conecta pela **ID** do computador,
sem precisar saber o IP, ou pelo IP, ou achando o PC na mesma rede.

> Projeto de aprendizado. **A imagem da tela ainda trafega sem criptografia**
> (a senha não trafega). Veja [Segurança](#segurança).

## Instalar

Os instaladores ficam em [`dist/`](dist/):

| Arquivo | Onde |
|---|---|
| `vncponte_0.1.0_all.deb` | Ubuntu 24.04+ com GNOME (Wayland) |
| `vncponte-0.1.0.apk` | Android 11+ |

**Ubuntu:**
```bash
sudo apt install ./dist/vncponte_0.1.0_all.deb
```
Isso instala três comandos:

| Comando | O que é |
|---|---|
| `vncponte` | Janela: mostra ID e senha e liga/desliga o acesso (também no menu de aplicativos) |
| `vncponte-agent` | O mesmo agente, pelo terminal |
| `vncponte-server` | Servidor de ID e repetidor |

**Android:** copie o `.apk` para o celular e abra, ou `adb install dist/vncponte-0.1.0.apk`.
O APK é assinado com chave de *debug*, então o Android pede para permitir instalar de fonte desconhecida.

## Usar

1. No Ubuntu, abra **VNC Ponte**, ligue **Permitir acesso a este computador** e aceite o
   diálogo do GNOME. Ele aparece só na primeira vez.
2. No celular, digite a **ID** e a **senha** que a janela mostra e toque em **Conectar**.
   Na mesma rede, também dá para tocar em **Buscar** e escolher o PC.

### Gestos

**Modo touchpad** (padrão, botão "🖱 Touchpad"), como o de um notebook:

| Gesto | Ação |
|---|---|
| Arrastar 1 dedo (em qualquer lugar) | Move a seta do mouse (o anel azul mostra onde ela está) |
| Toque / toque duplo / toque longo | Clique / clique duplo / clique direito **onde a seta está** |
| Arrastar 2 dedos | Move a imagem quando há zoom |
| Pinça | Zoom (até 8x); a imagem acompanha a seta |

**Modo toque direto** ("🖱 Touchpad: não"): tocar num ponto clica ali e arrastar move a imagem.

| Gesto | Ação |
|---|---|
| Pinça | Zoom (até 8x) |
| Arrastar 1 dedo | Move a imagem (ou arrasta no PC com "Arrastar: sim") |
| Toque / toque duplo | Clique / clique duplo |
| Toque longo | Clique direito |
| ▲ ▼ | Rolar |
| ⌨ | Teclado do celular |

## Servidor de ID (para entrar pela ID de fora de casa)

Rode numa máquina com IP público, que pode ser o próprio PC com a porta encaminhada no roteador:
```bash
vncponte-server --db ~/vncponte.db      # ou: python3 server/server.py
```
Depois coloque o endereço dele na janela do Ubuntu e no app.

## Portas

| Porta | Expor na internet? | Para quê |
|---|---|---|
| **22116/TCP** | **Sim** (no servidor) | Consulta de ID e repetidor |
| 22118/TCP | Não | Conexão direta. Se estiver fechada, o app usa o repetidor sozinho |
| 22119/UDP | Não | Busca na mesma rede |

Firewall do Ubuntu, para o celular alcançar o PC na rede local:
```bash
sudo ufw allow 22118/tcp && sudo ufw allow 22119/udp
sudo ufw allow 22116/tcp          # só onde o servidor de ID roda
```

## Compilar

| O quê | Linux | Windows |
|---|---|---|
| Os dois instaladores | `scripts/build-dist.sh` | — |
| Versão Windows com janela | — | `Windows\build-windows.bat` (1ª vez: abre o Claude Code para implementar) |
| Só o APK | `cd android && ./gradlew assembleDebug` | `Windows\build-android.bat` |
| Servidor de ID | `python3 server/server.py` | `Windows\run-server.bat` |

Requisitos: JDK 17+ (`JAVA_HOME`) e Android SDK para o APK; `dpkg-deb` para o `.deb`.
Sem instalar, rode direto do código: `python3 agent/gui.py`.

Teste sem celular:
```bash
python3 tools/test_client.py --discover
python3 tools/test_client.py 192.168.0.10 --password SENHA
python3 tools/test_client.py 123456789 --server SEU_SERVIDOR --password SENHA --force-relay
python3 agent/test_gui.py
```

## Segurança

- A senha é verificada por desafio-resposta (HMAC-SHA256) e nunca trafega pela rede.
- O app guarda as senhas criptografadas com o Android Keystore.
- **A imagem e os comandos não são criptografados.** Fora da rede local, use uma VPN e
  deixe só a porta 22116 exposta. Adicionar TLS é o próximo passo; veja o [CHANGELOG](CHANGELOG.md).

## Documentação

- [ARQUITETO.md](ARQUITETO.md): arquitetura, protocolo e decisões
- [CHANGELOG.md](CHANGELOG.md): histórico de versões
- [CLAUDE.md](CLAUDE.md): guia para desenvolver (inclusive no Windows)
# bVNC

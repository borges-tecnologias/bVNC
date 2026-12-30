# CLAUDE.md

Guia para desenvolver o bVNC (humanos e agentes). Arquitetura e protocolo: [ARQUITETO.md](ARQUITETO.md).

## Estrutura

```
agent/      Comum: agent.py (rede), events.py (log → estado da janela), prefs.py (tema, cor, senha fixa,
            conteúdo do QR Code), qr.py (gerador de QR Code), update.py (atualização pelo GitHub),
            test_gui.py, test_prefs.py, test_update.py
            Ubuntu: portal.py (captura/entrada Wayland), gui.py (janela)
            Windows: winscreen.py (captura/entrada), gui_win.py (janela), test_winscreen.py
server/     server.py: servidor de ID e repetidor (só biblioteca padrão)
android/    App Kotlin, sem androidx: Protocol.kt, MainActivity.kt, ViewerActivity.kt, RemoteView.kt, PasswordStore.kt,
            ScanActivity.kt (câmera), QrDecoder.kt (leitor de QR Code), ConnectionCode.kt (dados do QR Code),
            Updater.kt (atualização pelo GitHub)
tools/      test_client.py: cliente de teste com a mesma lógica de conexão do app
scripts/    build-dist.sh: gera dist/*.apk e dist/*.deb
Windows/    build-windows.bat (agente Windows + janela → .exe), build-android.bat, run-server.bat, CLAUDE.md (especificação do agente Windows)
dist/       instaladores gerados (versionados para download direto pelo GitHub)
```

## Regras do projeto

- **Sem dependências de terceiros.** Python usa só a biblioteca padrão e os pacotes do sistema
  (PyGObject, dbus-python, GStreamer). O Android usa só o SDK. Exceção: o agente Windows usa
  Pillow (captura) e PyInstaller (empacotar), fixados em `Windows/requirements.txt`.
- **O protocolo tem duas implementações** (`agent/agent.py` + `server/server.py` em Python e
  `android/.../Protocol.kt` em Kotlin), além de `tools/test_client.py`. Mudou um lado, mude todos
  e atualize o ARQUITETO.md.
- **QR Code:** `prefs.qr_text` (Python) monta o texto e `ConnectionCode.kt` lê. `QrDecoder.kt` só entende o que
  `qr.py` gera (nível M, versões 1 a 10). Mudou um lado, mude o outro e o ARQUITETO.md.
- **config.json** é escrito pela janela e pelo agente: grave com `agent.update_config`, nunca a cópia inteira.
- Portas: 22116 (servidor), 22118 (agente), 22119/udp (busca). Ficam definidas em `agent/agent.py`,
  `server/server.py`, `tools/test_client.py` e `Protocol.kt`.
- **Atualização:** `agent/update.py` (PC) e `Updater.kt` (app) seguem a mesma regra e os mesmos textos. Mudou um, mude o outro.
- **Nome:** bVNC (pacote e comandos: `bvnc`). Os identificadores internos `vncponte` (applicationId, pasta de
  configuração, prefixo do QR Code) não mudam: trocá-los quebra a atualização e apaga ID e senhas.
- Textos para o usuário em português.
- **Nunca** versionar `~/.config/vncponte/config.json`, `server/devices.db`, logs ou `local.properties`.
- O servidor padrão `ip.israelborges.com.br` está em `agent/gui.py` e `agent/gui_win.py` (`DEFAULT_SERVER`) e em
  `android/app/src/main/res/values/strings.xml` (`default_server`).
- **Versão:** a fonte é `VERSION` em `agent/agent.py`. A janela do Ubuntu, o `.deb` e os `.bat`
  do Windows leem dali. No Android, atualize junto `versionName` (e incremente `versionCode`) em
  `android/app/build.gradle.kts`; o `build-dist.sh` falha se os dois divergirem. Depois atualize
  o CHANGELOG.md e os nomes de arquivo no README.md.
- **Lançar:** publique uma Release com a tag `vX.Y.Z` e os instaladores; sem ela, ninguém é avisado. O GitHub anexa o
  código-fonte da tag. O `.apk` precisa sair sempre da mesma máquina (ou com o mesmo `~/.android/debug.keystore`):
  com outra chave, o Android recusa a atualização.
  `gh release create vX.Y.Z dist/bvnc*X.Y.Z* --target main --title "bVNC X.Y.Z" --notes-file notas.md`
  O `.exe` entra sozinho alguns minutos depois: `.github/workflows/windows.yml` compila, testa e anexa.

## Compilar e testar no Linux (Ubuntu 24.04+)

```bash
export JAVA_HOME=/caminho/do/jdk-17-ou-mais-novo
scripts/build-dist.sh                       # dist/bvnc-<v>.apk + dist/bvnc_<v>_all.deb
python3 agent/test_gui.py                   # teste do tradutor de log da janela
python3 agent/test_prefs.py                 # testes do QR Code e dos ajustes
python3 agent/test_update.py                # testes da atualização (sem internet)
python3 server/server.py --db /tmp/d.db &   # servidor local
python3 agent/agent.py --server 127.0.0.1   # agente (aceite o diálogo do GNOME na 1ª vez)
python3 tools/test_client.py 127.0.0.1 --password "$(python3 agent/agent.py --show | awk '/Senha/{print $2}')"
```

Celular por USB sem Wi-Fi: `adb reverse tcp:22118 tcp:22118` e conecte em `127.0.0.1`.
Emulador: o PC é `10.0.2.2`.

Cuidado: injetar cliques ou teclas durante um teste atua na área de trabalho **real** de quem
está usando o PC. Peça antes.

## Compilar no Windows

| Quer | Rode |
|---|---|
| Versão Windows com janela (`.exe`) | `Windows\build-windows.bat` (a especificação está em **[Windows/CLAUDE.md](Windows/CLAUDE.md)**) |
| App Android (`.apk`) | `Windows\build-android.bat` |
| Servidor de ID | `Windows\run-server.bat` |

O `build-windows.bat` cria o ambiente Python, roda os testes e gera o `.exe`. Agente do Claude:
ao trabalhar no Windows, siga **Windows/CLAUDE.md**.

### Requisitos
1. **Android Studio**, que já traz o JDK (`jbr`) e o Android SDK. Abra uma vez e instale o
   SDK Platform 36 pelo SDK Manager.
2. **Python 3.10+** (python.org ou `winget install Python.Python.3.12`), para o `.exe` e o servidor.
3. Git para Windows. O `.gitattributes` mantém `*.bat` com CRLF e `gradlew` com LF.

### APK
```bat
Windows\build-android.bat
```
O script acha o JDK do Android Studio (ou usa `JAVA_HOME`) e o SDK em
`%LOCALAPPDATA%\Android\Sdk` (ou `ANDROID_HOME`), escreve `android\local.properties`, compila
e copia para `dist\bvnc-<versão>.apk`. Instale com
`%LOCALAPPDATA%\Android\Sdk\platform-tools\adb install -r dist\bvnc-0.3.1.apk`.

Pelo Android Studio: *File → Open → pasta `android`* e depois *Build → Build APK(s)*.

### Servidor de ID
```bat
Windows\run-server.bat
```
Libere a porta no firewall (PowerShell como administrador):
```powershell
New-NetFirewallRule -DisplayName "bVNC servidor" -Direction Inbound -Protocol TCP -LocalPort 22116 -Action Allow
```

O `.deb` não se gera no Windows; use Linux ou WSL (`wsl bash scripts/build-dist.sh`).

## Agente para Windows

Especificação completa, arquivos, testes e critérios de aceitação: **[Windows/CLAUDE.md](Windows/CLAUDE.md)**.

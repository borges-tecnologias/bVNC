# CLAUDE.md

Guia para desenvolver o VNC Ponte (humanos e agentes). Arquitetura e protocolo: [ARQUITETO.md](ARQUITETO.md).

## Estrutura

```
agent/      Ubuntu: agent.py (rede), portal.py (captura/entrada Wayland), gui.py (janela), test_gui.py
server/     server.py: servidor de ID e repetidor (só biblioteca padrão)
android/    App Kotlin, sem androidx: Protocol.kt, MainActivity.kt, ViewerActivity.kt, RemoteView.kt, PasswordStore.kt
tools/      test_client.py: cliente de teste com a mesma lógica de conexão do app
scripts/    build-dist.sh: gera dist/*.apk e dist/*.deb
Windows/    build-windows.bat (agente Windows + janela → .exe), build-android.bat, run-server.bat, CLAUDE.md (especificação do agente Windows)
dist/       instaladores gerados (versionados para download direto pelo GitHub)
```

## Regras do projeto

- **Sem dependências de terceiros.** Python usa só a biblioteca padrão e os pacotes do sistema
  (PyGObject, dbus-python, GStreamer). O Android usa só o SDK.
- **O protocolo tem duas implementações** (`agent/agent.py` + `server/server.py` em Python e
  `android/.../Protocol.kt` em Kotlin), além de `tools/test_client.py`. Mudou um lado, mude todos
  e atualize o ARQUITETO.md.
- Portas: 22116 (servidor), 22118 (agente), 22119/udp (busca). Ficam definidas em `agent/agent.py`,
  `server/server.py`, `tools/test_client.py` e `Protocol.kt`.
- Textos para o usuário em português.
- **Nunca** versionar `~/.config/vncponte/config.json`, `server/devices.db`, logs ou `local.properties`.
- O servidor padrão `ip.israelborges.com.br` está em `agent/gui.py` (`DEFAULT_SERVER`) e em
  `android/app/src/main/res/values/strings.xml` (`default_server`).
- **Versão:** a fonte é `VERSION` em `agent/agent.py`. A janela do Ubuntu, o `.deb` e os `.bat`
  do Windows leem dali. No Android, atualize junto `versionName` (e incremente `versionCode`) em
  `android/app/build.gradle.kts`; o `build-dist.sh` falha se os dois divergirem. Depois atualize
  o CHANGELOG.md e os nomes de arquivo no README.md.

## Compilar e testar no Linux (Ubuntu 24.04+)

```bash
export JAVA_HOME=/caminho/do/jdk-17-ou-mais-novo
scripts/build-dist.sh                       # dist/vncponte-<v>.apk + dist/vncponte_<v>_all.deb
python3 agent/test_gui.py                   # teste do tradutor de log da janela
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

Na primeira execução, o `build-windows.bat` abre o Claude Code com a tarefa de implementar o
agente Windows. Nas seguintes, ele só compila. Agente do Claude: ao trabalhar no Windows,
siga **Windows/CLAUDE.md**.

### Requisitos
1. **Android Studio**, que já traz o JDK (`jbr`) e o Android SDK. Abra uma vez e instale o
   SDK Platform 36 pelo SDK Manager.
2. **Python 3.10+** (python.org ou `winget install Python.Python.3.12`), só para o servidor.
3. Git para Windows. O `.gitattributes` mantém `*.bat` com CRLF e `gradlew` com LF.

### APK
```bat
Windows\build-android.bat
```
O script acha o JDK do Android Studio (ou usa `JAVA_HOME`) e o SDK em
`%LOCALAPPDATA%\Android\Sdk` (ou `ANDROID_HOME`), escreve `android\local.properties`, compila
e copia para `dist\vncponte-<versão>.apk`. Instale com
`%LOCALAPPDATA%\Android\Sdk\platform-tools\adb install -r dist\vncponte-0.1.0.apk`.

Pelo Android Studio: *File → Open → pasta `android`* e depois *Build → Build APK(s)*.

### Servidor de ID
```bat
Windows\run-server.bat
```
Libere a porta no firewall (PowerShell como administrador):
```powershell
New-NetFirewallRule -DisplayName "VNC Ponte servidor" -Direction Inbound -Protocol TCP -LocalPort 22116 -Action Allow
```

O `.deb` não se gera no Windows; use Linux ou WSL (`wsl bash scripts/build-dist.sh`).

## Agente para Windows

Especificação completa, arquivos, testes e critérios de aceitação: **[Windows/CLAUDE.md](Windows/CLAUDE.md)**.

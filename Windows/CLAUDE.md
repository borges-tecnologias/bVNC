# Windows/CLAUDE.md: agente Windows com janela

Instruções para o Claude Code no Windows. Leia também o `CLAUDE.md` da raiz e o `ARQUITETO.md`.

**Objetivo:** permitir que o app Android controle um PC com **Windows 10/11**, com uma janela
igual à do Ubuntu (`agent/gui.py`), empacotada em `dist\vncponte-windows-<versão>.exe` por
`Windows\build-windows.bat`.

**Regra principal:** o protocolo, o servidor e o app Android **não mudam**. Só a captura, a
entrada e a janela ganham versão Windows. Toda a rede (`agent/agent.py`: autenticação, quadros,
descoberta, `server_link`, relay) é reaproveitada sem cópia.

## Arquivos a criar ou alterar

| Arquivo | O quê |
|---|---|
| `agent/events.py` (novo) | Mova `parse_event` de `agent/gui.py` para cá, sem nenhum import de `gi`. `gui.py` e `test_gui.py` passam a importar daqui. |
| `agent/agent.py` | Troque `from portal import ScreenSession, PortalError` por import condicional: em `sys.platform == "win32"` use `from winscreen import ScreenSession, PortalError`; senão `portal`. No Windows, `CONFIG_DIR` = `%APPDATA%\vncponte`. Pule o `chmod` no Windows. Nada mais muda. |
| `agent/winscreen.py` (novo) | `ScreenSession` para Windows (especificação abaixo). |
| `agent/gui_win.py` (novo) | Janela tkinter (especificação abaixo). |
| `agent/test_winscreen.py` (novo) | Testes com `assert` da conversão de coordenadas e do mapa de teclas; rodam em qualquer sistema. |
| `Windows/requirements.txt` (novo) | `pillow` e `pyinstaller`, com versões fixas. |

Depois rode `python agent/test_gui.py` e `python agent/test_winscreen.py`. Os dois precisam passar,
e o agente do Ubuntu tem de continuar funcionando: não quebre `portal.py` nem `gui.py`.

## `agent/winscreen.py`: mesma interface de `portal.ScreenSession`

```python
class PortalError(RuntimeError): ...

class ScreenSession:
    def __init__(self, restore_token=None, max_width=1920, fps=15, quality=70): ...
    width: int; height: int          # tamanho real do monitor principal, em pixels
    restore_token = None             # não usado no Windows
    on_closed = None                 # callback; no Windows nunca é chamado
    def start(self, timeout=120)     # inicia a thread de captura; PortalError se falhar
    def wait_frame(self, after_seq, timeout=1.0) -> (seq, jpeg_bytes) | None
    def pointer_move(self, nx, ny)   # nx, ny de 0 a 1
    def pointer_button(self, button, pressed)   # "left" | "right" | "middle"
    def scroll(self, steps)          # steps > 0 = rolar para baixo
    def key(self, keysym, pressed)   # keysym X11
    def type_text(self, text)
    def stop(self)
```

- **DPI:** chame `ctypes.windll.shcore.SetProcessDpiAwareness(2)` antes de tudo. Sem isso,
  telas com escala de 125% ou 150% capturam e clicam no lugar errado.
- **Captura:** só a biblioteca padrão + Pillow. `PIL.ImageGrab.grab()` numa thread, até `fps`
  vezes por segundo. Reduza para `max_width` mantendo a proporção e salve como JPEG com
  `quality`. Só incremente `seq` quando os bytes mudarem (compare um hash). Reenvie o último
  quadro a cada 1 s, como o `keepalive-time` do Linux, para quem acabou de conectar. Use
  `threading.Condition` como em `portal.py`. Monitor principal apenas.
- **Mouse:** `SendInput` via `ctypes`, com `MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE`. As
  coordenadas vão de 0 a 65535: `round(nx * 65535)`. Botões: `LEFTDOWN/LEFTUP`,
  `RIGHTDOWN/RIGHTUP`, `MIDDLEDOWN/MIDDLEUP`.
- **Rolagem:** `MOUSEEVENTF_WHEEL` com `mouseData = -120 * steps`. No Windows, positivo rola para cima.
- **Teclado:**
  - Teclas especiais pelo mapa keysym → VK: `0xff0d` Enter→`VK_RETURN`, `0xff08` BackSpace→`VK_BACK`,
    `0xff09` Tab→`VK_TAB`, `0xff1b` Esc→`VK_ESCAPE`, `0xff51..0xff54` setas→`VK_LEFT/UP/RIGHT/DOWN`,
    `0xffff` Delete→`VK_DELETE`, `0xff50` Home, `0xff57` End.
  - Qualquer outro keysym: converta para caractere (`< 0x100` é Latin-1;
    `0x01000000 + cp` é Unicode) e envie com `KEYEVENTF_UNICODE` (`wScan` = código UTF-16).
  - `type_text` usa `KEYEVENTF_UNICODE` caractere por caractere e `\n` vira Enter.
    Caracteres fora do BMP vão como par substituto.
- Declare as estruturas `INPUT`/`MOUSEINPUT`/`KEYBDINPUT` corretamente para 64 bits
  (`ULONG_PTR` = `ctypes.c_size_t`). Um erro aqui faz o `SendInput` retornar 0 em silêncio:
  verifique o retorno e registre no log.

## `agent/gui_win.py`: janela tkinter

Mesmas funções de `agent/gui.py`, com o mesmo texto em português:
- **Este computador:** ID (`123 456 789`), botão Copiar; senha oculta com Mostrar, Copiar e
  Nova senha; IP da rede local (`agent.lan_ips()`).
- **Acesso remoto:** caixa de seleção "Permitir acesso a este computador"; campo "Servidor de ID
  (vazio = só rede local)", com padrão `ip.israelborges.com.br`, salvo em `cfg["server"]`.
- **Estado:** Tela, Servidor de ID, Conexões ativas, Último evento. Atualizados por
  `events.parse_event` lendo o log do agente.
- O agente roda como **processo filho**: `subprocess.Popen` com `stdout=PIPE, stderr=STDOUT`,
  `creationflags=CREATE_NO_WINDOW`, e uma thread lê as linhas e repassa à janela com `root.after`.
- **Executável único:** quando empacotado (`getattr(sys, "frozen", False)`), o processo filho é
  `[sys.executable, "--agent", ...]`, e `gui_win.py` precisa tratar `--agent` chamando
  `agent.main()` com os argumentos restantes. Rodando do código-fonte, o filho é
  `[sys.executable, "-u", "agent/agent.py", ...]`.
- Defina `PYTHONUNBUFFERED=1` no ambiente do filho, para o log chegar na hora.
- Para parar o agente: `proc.terminate()`. Ao fechar a janela, pare o agente sempre (não deixe órfão).
- Trocar a senha ou o servidor reinicia o agente.
- **Versão visível:** título da janela `VNC Ponte <versão>` e uma linha "versão <versão>" abaixo
  do título, ambos com `agent.VERSION`. Nunca escreva o número à mão.
- Acessibilidade: todos os controles alcançáveis por Tab, com rótulos de texto.

## Compilar e testar

```bat
Windows\build-windows.bat
```
Ele cria `build\win-venv`, instala `Windows\requirements.txt`, roda os testes e gera
`dist\vncponte-windows-<versão>.exe` com
`pyinstaller --onefile --windowed --name vncponte-windows-<versão> --paths agent agent\gui_win.py`.

Teste manual de aceitação:
1. Abra o `.exe`. Na primeira vez em que o agente escutar na porta, o Windows Defender pergunta: permita em "Redes privadas".
2. Ligue "Permitir acesso". O estado "Tela" deve ficar "Compartilhada".
3. De outra máquina: `python tools/test_client.py IP_DO_PC --password SENHA` recebe quadros.
4. No app Android, toque em **Buscar**: o PC aparece; conecte, clique, digite "olá" e use as setas.
5. Com escala de tela em 150%, um toque no app clica exatamente no ponto tocado.
6. Feche a janela: nenhum `vncponte-windows*.exe` continua no Gerenciador de Tarefas.

## Limitações conhecidas (documente no CHANGELOG)

- Sem elevação, o `SendInput` não controla janelas de programas rodando como administrador
  (UIPI), nem a tela de UAC ou de login.
- Só o monitor principal.
- `ImageGrab` é mais lento que DXGI Desktop Duplication. Se faltar desempenho, troque por `dxcam`
  mantendo a mesma interface.

"""
Janela do bVNC para o Windows (tkinter).

Mesmas funções de gui.py (Ubuntu). O agente roda como processo filho e o estado
vem do log dele. No executável único, o filho é o próprio .exe com "--agent".
"""
import ctypes
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
import traceback
from pathlib import Path
from tkinter import colorchooser, ttk

from PIL import Image, ImageDraw, ImageTk

import agent
import prefs
import qr
import update
from agent import VERSION, gen_password, lan_ips, load_config, update_config
from events import parse_event

DEFAULT_SERVER = "ip.israelborges.com.br"
FROZEN = getattr(sys, "frozen", False)
PALETTES = {
    "dark": dict(bg="#14181f", card="#1e242d", field="#12161c", line="#363f4b", button="#2b333e",
                 hover="#38424f", text="#f2f4f7", dim="#a3adb9", error="#ff8a80"),
    "light": dict(bg="#eef1f5", card="#ffffff", field="#ffffff", line="#c5ccd6", button="#e6eaf0",
                  hover="#d7dde6", text="#1a1f26", dim="#56606d", error="#b3261e"),
}


# ---------------------------------------------------------------- processo do agente
def run_agent(argv):
    """Modo --agent: roda o agente e encerra quando a janela fecha o stdin dele."""
    for stream in (sys.stdout, sys.stderr):
        if stream:  # o executável ignora PYTHONUTF8/PYTHONUNBUFFERED
            stream.reconfigure(encoding="utf-8", errors="replace", line_buffering=True)

    def watch_parent():
        # Fim do stdin = a janela fechou ou morreu: o agente nunca fica órfão.
        try:
            while os.read(0, 1024):
                pass
        except OSError:
            pass
        os._exit(0)

    if "--child" in argv:
        argv = [a for a in argv if a != "--child"]
        threading.Thread(target=watch_parent, daemon=True).start()
    sys.argv = ["bvnc-agent", *argv]
    code = 0
    try:
        agent.main()
    except SystemExit as e:
        code = e.code
        if isinstance(code, str):
            print(code, file=sys.stderr)
            code = 1
    except BaseException:
        traceback.print_exc()  # vai para o log que a janela lê, sem caixa de erro
        code = 1
    if sys.stderr:
        sys.stderr.flush()
    os._exit(code or 0)


def agent_command(server):
    base = [sys.executable] if FROZEN else [sys.executable, "-u", str(Path(__file__).resolve())]
    cmd = base + ["--agent", "--child"]
    return cmd + ["--server", server] if server else cmd


class AgentProcess:
    """Processo filho. As linhas do log vão para a fila; None = terminou."""

    def __init__(self, server, events):
        env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONIOENCODING="utf-8")
        self.proc = subprocess.Popen(
            agent_command(server), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.events = events
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for raw in self.proc.stdout:
            self.events.put((self, raw.decode("utf-8", "replace").rstrip()))
        self.proc.wait()
        self.events.put((self, None))

    def stop(self, timeout=3):
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout)
        except subprocess.TimeoutExpired:
            self.proc.terminate()
            self.proc.wait(timeout)


# ---------------------------------------------------------------- aparência
def system_is_light():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return bool(winreg.QueryValueEx(key, "AppsUseLightTheme")[0])
    except (ImportError, OSError):
        return False


def mix(a, b, t):
    """Cor entre a e b (t = 0 dá a; t = 1 dá b)."""
    return "#" + "".join(f"{round(int(a[i:i + 2], 16) * (1 - t) + int(b[i:i + 2], 16) * t):02x}" for i in (1, 3, 5))


def dark_title_bar(window, dark):
    """Pinta a barra de título junto com o tema (Windows 10 20H1 ou mais novo)."""
    try:
        window.update_idletasks()
        hwnd = ctypes.c_void_p(int(window.wm_frame(), 16))
        value = ctypes.c_int(int(dark))
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(value), ctypes.sizeof(value))
    except (AttributeError, OSError, ValueError):
        pass


# ---------------------------------------------------------------- janela
class Window:
    def __init__(self, root):
        self.root = root
        self.cfg = load_config()
        self.agent = None
        self.viewers = 0
        self.events = queue.Queue()
        self.pw_visible = False
        self.notice_job = None
        self.release = None  # (versão, instalador) da última Release
        self.updating = False
        self.px = max(1.0, root.winfo_fpixels("1i") / 96)  # escala da tela
        self.style = ttk.Style(root)
        self.style.theme_use("clam")  # o tema nativo não aceita cores

        # As variáveis sobrevivem à troca de tema, que recria os controles.
        self.id_var, self.pw_var = tk.StringVar(), tk.StringVar()
        self.ip_var = tk.StringVar(value=", ".join(lan_ips()) or "?")
        self.enabled = tk.BooleanVar(value=False)
        self.server_var = tk.StringVar(value=self.cfg.get("server", DEFAULT_SERVER))
        self.screen_var = tk.StringVar(value="Desligado")
        self.srv_var = tk.StringVar(value="Desligado")
        self.view_var = tk.StringVar(value="0")
        self.event_var = tk.StringVar(value="—")
        self.notice_var = tk.StringVar()

        root.title(f"bVNC {VERSION}")
        root.resizable(False, False)
        self.main = None
        root.withdraw()  # só aparece pronta e no lugar certo
        self._build()
        self._center()
        root.deiconify()
        dark_title_bar(root, self.dark)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.after(100, self._poll)
        if FROZEN:
            update.remove_old_exe(sys.executable)
        self.check_updates(asked=False)

    def _center(self):
        """Sem posição definida, o Windows abre cada vez mais para a direita e para baixo."""
        self.root.update_idletasks()
        x = (self.root.winfo_screenwidth() - self.root.winfo_reqwidth()) // 2
        y = (self.root.winfo_screenheight() - self.root.winfo_reqheight()) // 2 - self.p(40)  # barra de tarefas
        self.root.geometry(f"+{max(0, x)}+{max(0, y)}")

    # ------------------------------------------------------------ tema
    def p(self, n):
        return round(n * self.px)

    def _apply_style(self):
        name = prefs.theme(self.cfg)
        if name == "system":
            name = "light" if system_is_light() else "dark"
        self.dark = name == "dark"
        c = self.colors = dict(PALETTES[name], accent=prefs.accent(self.cfg))
        on = c["on"] = prefs.text_on(c["accent"])
        st = self.style
        st.configure(".", background=c["card"], foreground=c["text"], font=("Segoe UI", 10),
                     bordercolor=c["line"], lightcolor=c["card"], darkcolor=c["card"],
                     troughcolor=c["bg"], focuscolor=c["accent"], insertcolor=c["text"],
                     selectbackground=c["accent"], selectforeground=on)
        st.configure("Page.TFrame", background=c["bg"])
        st.configure("Card.TFrame", background=c["card"], bordercolor=c["line"], relief="solid", borderwidth=1)
        st.configure("Title.TLabel", background=c["bg"], font=("Segoe UI", 17, "bold"))
        st.configure("Page.TLabel", background=c["bg"], foreground=c["dim"], font=("Segoe UI", 9))
        st.configure("Head.TLabel", font=("Segoe UI", 11, "bold"))
        st.configure("Dim.TLabel", foreground=c["dim"], font=("Segoe UI", 9))
        st.configure("Error.TLabel", foreground=c["error"], font=("Segoe UI", 9))
        st.configure("Value.TLabel", font=("Segoe UI", 11))
        pad = (self.p(10), self.p(5))
        for style, bg, hover, fg in (("TButton", c["button"], c["hover"], c["text"]),
                                     ("Accent.TButton", c["accent"], mix(c["accent"], on, 0.15), on)):
            st.configure(style, background=bg, foreground=fg, bordercolor=c["line"], lightcolor=bg,
                         darkcolor=bg, relief="flat", padding=pad, focuscolor=fg)
            st.map(style, background=[("disabled", c["card"]), ("active", hover)],
                   foreground=[("disabled", c["dim"])], lightcolor=[("active", hover)],
                   darkcolor=[("active", hover)], bordercolor=[("focus", c["accent"])])
        st.configure("TEntry", fieldbackground=c["field"], foreground=c["text"], padding=self.p(5),
                     bordercolor=c["line"], lightcolor=c["field"], darkcolor=c["field"])
        st.map("TEntry", bordercolor=[("focus", c["accent"])], lightcolor=[("focus", c["accent"])])

        # Caixas e botões de opção desenhados aqui: os do tema ficam pequenos em telas ampliadas.
        self.marks = {(kind, on_): self._mark(kind, on_) for kind in ("switch", "radio") for on_ in (False, True)}
        for kind, style in (("switch", "Switch.TCheckbutton"), ("radio", "Radio.TRadiobutton")):
            element = f"{kind}{id(self.marks)}.mark"  # nome novo a cada tema
            st.element_create(element, "image", self.marks[kind, False], ("selected", self.marks[kind, True]))
            st.layout(style, [("Checkbutton.padding", {"sticky": "nswe", "children": [
                (element, {"side": "left", "sticky": ""}),
                ("Checkbutton.focus", {"side": "left", "sticky": "", "children": [
                    ("Checkbutton.label", {"sticky": "nswe"})]})]})])
            st.configure(style, padding=self.p(2))
            st.map(style, background=[("active", c["card"])])

    def _mark(self, kind, selected):
        c, k = self.colors, 4  # desenha 4x maior e reduz, para suavizar as bordas
        w, h = (self.p(38), self.p(20)) if kind == "switch" else (self.p(16), self.p(16))
        gap = self.p(8)
        img = Image.new("RGB", ((w + gap) * k, h * k), c["card"])
        d = ImageDraw.Draw(img)
        box = (0, 0, w * k - 1, h * k - 1)
        if kind == "switch":
            d.rounded_rectangle(box, h * k // 2, fill=c["accent"] if selected else c["dim"])
            m = self.p(3) * k
            x = (w - h) * k if selected else 0
            d.ellipse((x + m, m, x + h * k - m - 1, h * k - m - 1), fill=c["on"] if selected else c["card"])
        else:
            d.ellipse(box, fill=c["field"], outline=c["accent"] if selected else c["dim"], width=self.p(2) * k)
            if selected:
                m = self.p(4) * k
                d.ellipse((m, m, w * k - m - 1, h * k - m - 1), fill=c["accent"])
        return ImageTk.PhotoImage(img.resize((w + gap, h), Image.Resampling.LANCZOS))

    # ------------------------------------------------------------ montagem
    def _build(self):
        """Monta (ou remonta, ao trocar o tema) a janela principal."""
        old_marks = getattr(self, "marks", None)  # vivo até os controles antigos sumirem
        if self.main:
            self.main.destroy()
        self._apply_style()
        del old_marks
        self.root.configure(bg=self.colors["bg"])
        main = self.main = ttk.Frame(self.root, style="Page.TFrame", padding=self.p(16))
        main.grid(sticky="nsew")
        main.columnconfigure(0, weight=1)

        head = ttk.Frame(main, style="Page.TFrame")
        head.grid(sticky="ew")
        head.columnconfigure(0, weight=1)
        ttk.Label(head, text="bVNC", style="Title.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(head, text=f"versão {VERSION}", style="Page.TLabel").grid(row=1, column=0, sticky="w")
        ttk.Button(head, text="Ajustes", command=lambda: Settings(self)).grid(row=0, column=1, rowspan=2)
        if self.release and update.is_newer(self.release[0]):
            box = ttk.Frame(main, style="Card.TFrame", padding=self.p(12))
            box.grid(sticky="ew", pady=(self.p(12), 0))
            box.columnconfigure(0, weight=1)
            ttk.Label(box, text=update.message(self.release[0])).grid(row=0, column=0, sticky="w")
            if self.can_update():
                ttk.Button(box, text="Atualizar", style="Accent.TButton", command=self.update_program).grid(
                    row=0, column=1)

        # --- identidade
        box = self._card(main, "Este computador", "Leia o QR Code com o app do celular ou digite a ID e a senha.")
        self._row(box, 2, "ID", self.id_var)
        self._buttons(box, 2, ("Copiar ID", lambda: self._copy(self.cfg["id"])))
        self._row(box, 3, "Senha", self.pw_var)
        self.eye, _, self.new_btn = self._buttons(
            box, 3, ("Mostrar", self._toggle_pw), ("Copiar senha", lambda: self._copy(self.cfg["password"])),
            ("Nova senha", self._new_password))
        self._row(box, 4, "IP na rede local", self.ip_var)
        ttk.Button(box, text="Mostrar QR Code", style="Accent.TButton", command=lambda: QrDialog(self)).grid(
            row=5, columnspan=3, sticky="ew", pady=(self.p(8), 0))

        # --- compartilhamento
        box = self._card(main, "Acesso remoto")
        ttk.Checkbutton(box, text="Permitir acesso a este computador", variable=self.enabled,
                        style="Switch.TCheckbutton", command=self._on_toggle).grid(
            row=2, columnspan=2, sticky="w", pady=(0, self.p(8)))
        ttk.Label(box, text="Servidor de ID (vazio = só rede local)").grid(row=3, columnspan=2, sticky="w")
        entry = ttk.Entry(box, textvariable=self.server_var, width=44, font=("Segoe UI", 10))
        entry.grid(row=4, column=0, sticky="ew", padx=(0, self.p(6)), pady=(self.p(3), 0))
        entry.bind("<Return>", lambda _e: self._save_server())
        ttk.Button(box, text="Salvar servidor", command=self._save_server).grid(row=4, column=1, pady=(self.p(3), 0))
        box.columnconfigure(0, weight=1)

        # --- estado
        box = self._card(main, "Estado")
        for i, (title, var) in enumerate((("Tela", self.screen_var), ("Servidor de ID", self.srv_var),
                                          ("Conexões ativas", self.view_var), ("Último evento", self.event_var))):
            self._row(box, i + 2, title, var, width=46)

        ttk.Label(main, textvariable=self.notice_var, style="Page.TLabel").grid(sticky="w", pady=(self.p(8), 0))
        self._refresh_identity()
        dark_title_bar(self.root, self.dark)

    def _card(self, parent, title, hint=None):
        box = ttk.Frame(parent, style="Card.TFrame", padding=self.p(12))
        box.grid(sticky="ew", pady=(self.p(12), 0))
        ttk.Label(box, text=title, style="Head.TLabel").grid(row=0, columnspan=3, sticky="w", pady=(0, self.p(4)))
        if hint:
            ttk.Label(box, text=hint, style="Dim.TLabel").grid(row=1, columnspan=3, sticky="w", pady=(0, self.p(6)))
        return box

    def _row(self, box, row, title, var, width=22):
        ttk.Label(box, text=title).grid(row=row, column=0, sticky="w", padx=(0, self.p(12)), pady=self.p(3))
        ttk.Label(box, textvariable=var, style="Value.TLabel", width=width, wraplength=self.p(9 * width)).grid(
            row=row, column=1, sticky="w")

    def _buttons(self, box, row, *specs):
        frame = ttk.Frame(box)
        frame.grid(row=row, column=2, sticky="w", pady=self.p(2))
        out = []
        for text, cb in specs:
            b = ttk.Button(frame, text=text, command=cb)
            b.pack(side="left", padx=(0, self.p(4)))
            out.append(b)
        return out

    def _notify(self, text):
        self.notice_var.set(text)
        if self.notice_job:
            self.root.after_cancel(self.notice_job)
        self.notice_job = self.root.after(3000, lambda: self.notice_var.set(""))

    def _copy(self, text):
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self._notify("Copiado")

    # ------------------------------------------------------------ identidade e ajustes
    def _refresh_identity(self):
        i = self.cfg["id"]
        self.id_var.set(f"{i[:3]} {i[3:6]} {i[6:]}")
        self.pw_var.set(self.cfg["password"] if self.pw_visible else "••••••••")
        self.eye.config(text="Ocultar" if self.pw_visible else "Mostrar")
        # Com senha fixa, ela só muda nos Ajustes.
        self.new_btn.state(["disabled" if self.cfg.get("password_fixed") else "!disabled"])

    def _toggle_pw(self):
        self.pw_visible = not self.pw_visible
        self._refresh_identity()

    def _new_password(self):
        self.set_password(gen_password(), fixed=False)
        self._notify("Nova senha gerada")

    def set_password(self, password, fixed):
        update_config(self.cfg, password=password, password_fixed=fixed)
        self._refresh_identity()
        self._restart()  # o agente lê a senha só ao iniciar

    def set_appearance(self, **changes):
        update_config(self.cfg, **changes)
        self._build()

    def server(self):
        return self.cfg.get("server", DEFAULT_SERVER).strip()

    def _save_server(self):
        update_config(self.cfg, server=self.server_var.get().strip())
        self._restart()
        self._notify("Servidor salvo")

    # ------------------------------------------------------------ atualização
    def _background(self, work, done):
        """Roda work() fora da thread da janela; _poll chama done(resultado, erro) nela."""
        def run():
            result = error = None
            try:
                result = work()
            except update.UpdateError as e:
                error = str(e)
            self.events.put((lambda: done(result, error), None))
        threading.Thread(target=run, daemon=True).start()

    def check_updates(self, asked):
        """Ao abrir (asked=False), só a faixa avisa. Pelo botão, a resposta sempre aparece."""
        def done(release, error):
            if release and release != self.release:
                self.release = release
                self._build()
            if asked:
                self.notice_var.set("")
                UpdateDialog(self, error or update.message(release[0]))

        if self.updating:
            return
        if asked:
            self._notify("Verificando atualizações…")
        self._background(update.published_version, done)

    def can_update(self):
        # Rodando do código-fonte não há .exe para trocar.
        return bool(FROZEN and self.release and self.release[1] and update.is_newer(self.release[0]))

    def update_program(self):
        if self.updating:
            return
        self.updating = True
        version, installer = self.release

        def done(_result, error):
            self.updating = False
            self.notice_var.set("")
            if error:
                UpdateDialog(self, error)
                return
            self._stop()  # libera a porta antes de abrir a versão nova
            # Sem isso, o PyInstaller trataria o novo processo como filho deste.
            subprocess.Popen([sys.executable], env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"))
            self.close()

        if self.notice_job:
            self.root.after_cancel(self.notice_job)
            self.notice_job = None
        self.notice_var.set(f"Baixando e instalando a versão {version}…")
        self._background(lambda: update.install_exe(installer, sys.executable), done)

    # ------------------------------------------------------------ agente
    def _on_toggle(self):
        self._start() if self.enabled.get() else self._stop()

    def _restart(self):
        if self.agent:
            self._stop()
            self._start()

    def _start(self):
        server = self.server()
        self._set_viewers(0)
        self.screen_var.set("Iniciando…")
        self.srv_var.set("Conectando…" if server else "Não usado (só rede local)")
        try:
            self.agent = AgentProcess(server, self.events)
        except OSError as e:
            self._stopped()
            self.enabled.set(False)
            self.event_var.set(f"Não foi possível iniciar: {e}")

    def _stop(self):
        proc, self.agent = self.agent, None
        if proc:
            proc.stop()
        self._stopped()

    def _stopped(self):
        self.screen_var.set("Desligado")
        self.srv_var.set("Desligado")
        self._set_viewers(0)

    def _set_viewers(self, n):
        self.viewers = n
        self.view_var.set(str(n))

    def _poll(self):
        # O tkinter só pode ser usado nesta thread; a de leitura só enche a fila.
        try:
            while True:
                proc, line = self.events.get_nowait()
                if callable(proc):  # resultado de _background
                    proc()
                    continue
                if proc is not self.agent:
                    continue  # sobra de um agente já parado
                if line is None:  # o agente parou sozinho (erro)
                    self.agent = None
                    self._stopped()
                    self.enabled.set(False)
                else:
                    self._on_line(line)
        except queue.Empty:
            pass
        self.root.after(100, self._poll)

    def _on_line(self, line):
        ev = parse_event(line)
        if not ev:
            return
        kind, val = ev
        if kind == "screen":
            self.screen_var.set("Iniciando…" if "GNOME" in val else val)
        elif kind == "server":
            self.srv_var.set(val)
        elif kind == "viewer":
            self._set_viewers(max(0, self.viewers + val))
            self.event_var.set("Celular conectou" if val > 0 else "Celular desconectou")
        elif kind in ("event", "error"):
            self.event_var.set(val)
        elif kind == "reload":
            self.cfg = load_config()
            self._refresh_identity()

    def close(self):
        self.root.withdraw()
        self._stop()
        self.root.destroy()


# ---------------------------------------------------------------- janelas secundárias
class Dialog:
    def __init__(self, win, title):
        self.win = win
        self.top = tk.Toplevel(win.root)
        self.top.withdraw()
        self.top.title(title)
        self.top.resizable(False, False)
        self.top.transient(win.root)
        self.body = None
        self.build()
        x, y = win.root.winfo_rootx() + win.p(40), win.root.winfo_rooty() + win.p(30)
        self.top.geometry(f"+{x}+{y}")
        self.top.deiconify()
        dark_title_bar(self.top, win.dark)
        self.top.bind("<Escape>", lambda _e: self.top.destroy())
        self.top.grab_set()
        self.top.focus_set()

    def build(self):
        if self.body:
            self.body.destroy()
        self.top.configure(bg=self.win.colors["bg"])
        self.body = ttk.Frame(self.top, style="Page.TFrame", padding=self.win.p(16))
        self.body.grid(sticky="nsew")
        self.body.columnconfigure(0, weight=1)
        self.fill()

    def close_button(self):
        ttk.Button(self.body, text="Fechar", command=self.top.destroy).grid(sticky="e", pady=(self.win.p(12), 0))


class QrDialog(Dialog):
    def __init__(self, win):
        super().__init__(win, "QR Code de acesso")

    def fill(self):
        win = self.win
        try:
            side, rgb = qr.to_rgb(qr.encode(prefs.qr_text(win.cfg, win.server(), lan_ips())), win.p(320))
        except ValueError:
            ttk.Label(self.body, text="O endereço do servidor é longo demais para o QR Code.",
                      style="Page.TLabel").grid()
            self.close_button()
            return
        self.image = ImageTk.PhotoImage(Image.frombytes("RGB", (side, side), rgb))
        ttk.Label(self.body, image=self.image, background="#ffffff").grid()
        ttk.Label(self.body, style="Page.TLabel", justify="left", wraplength=win.p(320), text=(
            "No app do celular, toque em “Ler QR Code” e aponte a câmera. A ID, a senha e o servidor "
            "são preenchidos sozinhos.\n\nQuem fotografar este código pode controlar este computador."
        )).grid(sticky="w", pady=(win.p(10), 0))
        self.close_button()


class UpdateDialog(Dialog):
    def __init__(self, win, text):
        self.text = text
        super().__init__(win, "Atualização")

    def fill(self):
        win = self.win
        text = self.text
        if win.can_update():
            text += ("\n\nO bVNC baixa, instala e abre de novo sozinho. "
                     "O acesso remoto é desligado; ligue de novo depois.")
        ttk.Label(self.body, text=text, style="Page.TLabel", justify="left", wraplength=win.p(320)).grid(sticky="w")
        if win.can_update():
            ttk.Button(self.body, text="Atualizar", style="Accent.TButton", command=self._update).grid(
                sticky="e", pady=(win.p(12), 0))
        self.close_button()

    def _update(self):
        self.top.destroy()
        self.win.update_program()


class Settings(Dialog):
    def __init__(self, win):
        self.theme = tk.StringVar(value=prefs.theme(win.cfg))
        self.accent = tk.StringVar(value=prefs.accent(win.cfg))
        self.password = tk.StringVar(value=win.cfg["password"] if win.cfg.get("password_fixed") else "")
        self.visible = False
        super().__init__(win, "Ajustes")

    def fill(self):
        win, p = self.win, self.win.p
        box = win._card(self.body, "Aparência")
        ttk.Label(box, text="Tema").grid(row=2, column=0, sticky="w", padx=(0, p(12)))
        line = ttk.Frame(box)
        line.grid(row=2, column=1, sticky="w", pady=p(3))
        self.radios = {}
        for value, name in prefs.THEMES:
            b = self.radios[value] = ttk.Radiobutton(
                line, text=name, value=value, variable=self.theme, style="Radio.TRadiobutton",
                command=lambda: self._apply(self.theme))
            b.pack(side="left", padx=(0, p(14)))
        ttk.Label(box, text="Cor").grid(row=3, column=0, sticky="nw", pady=p(4))
        line = ttk.Frame(box)
        line.grid(row=3, column=1, sticky="w", pady=p(3))
        self.swatches = []
        colors = list(prefs.ACCENTS)
        if self.accent.get() not in dict(colors):
            colors.append((self.accent.get(), "Personalizada"))
        for i, (color, name) in enumerate(colors):
            img = Image.new("RGB", (p(64), p(64)), win.colors["card"])
            ImageDraw.Draw(img).ellipse((0, 0, p(64) - 1, p(64) - 1), fill=color)
            self.swatches.append(ImageTk.PhotoImage(img.resize((p(16), p(16)), Image.Resampling.LANCZOS)))
            b = self.radios[color] = ttk.Radiobutton(
                line, text=name, value=color, variable=self.accent, style="Radio.TRadiobutton",
                image=self.swatches[-1], compound="left", command=lambda: self._apply(self.accent))
            b.grid(row=i // 3, column=i % 3, sticky="w", padx=(0, p(14)), pady=p(2))
        ttk.Button(box, text="Escolher outra cor…", command=self._pick).grid(
            row=4, column=1, sticky="w", pady=(p(6), 0))

        box = win._card(self.body, "Senha fixa", "Fica valendo para sempre, até você mudar aqui.")
        entry = ttk.Entry(box, textvariable=self.password, width=30, show="" if self.visible else "•",
                          font=("Segoe UI", 10))
        entry.grid(row=2, column=0, sticky="ew", padx=(0, p(6)))
        entry.bind("<Return>", lambda _e: self._save_password())
        eye = ttk.Button(box, text="Ocultar" if self.visible else "Mostrar", command=lambda: self._toggle(entry, eye))
        eye.grid(row=2, column=1, padx=(0, p(6)))
        ttk.Button(box, text="Salvar senha", style="Accent.TButton", command=self._save_password).grid(row=2, column=2)
        self.message = ttk.Label(box, style="Dim.TLabel", wraplength=p(400), text=(
            f"De {prefs.MIN_PASSWORD} a {prefs.MAX_PASSWORD} caracteres. "
            "Deixe vazio e salve para voltar à senha gerada automaticamente."))
        self.message.grid(row=3, columnspan=3, sticky="w", pady=(p(6), 0))
        box.columnconfigure(0, weight=1)

        box = win._card(self.body, "Atualização")
        ttk.Label(box, text=f"Versão {VERSION}").grid(row=2, column=0, sticky="w")
        ttk.Button(box, text="Verificar atualizações", command=self._check_updates).grid(row=2, column=1)
        box.columnconfigure(0, weight=1)
        self.close_button()

    def _check_updates(self):
        self.top.destroy()  # a resposta e o andamento aparecem na janela principal
        self.win.check_updates(asked=True)

    def _apply(self, changed):
        self.win.set_appearance(theme=self.theme.get(), accent=self.accent.get())
        self.build()
        dark_title_bar(self.top, self.win.dark)
        self.radios[changed.get()].focus_set()  # os controles são novos: devolve o foco do teclado

    def _pick(self):
        color = colorchooser.askcolor(self.accent.get(), parent=self.top, title="Escolha a cor")[1]
        if color:
            self.accent.set(color.lower())
            self._apply(self.accent)

    def _toggle(self, entry, eye):
        self.visible = not self.visible
        entry.config(show="" if self.visible else "•")
        eye.config(text="Ocultar" if self.visible else "Mostrar")

    def _save_password(self):
        password = self.password.get()
        if not password:
            if self.win.cfg.get("password_fixed"):
                self.win.set_password(gen_password(), fixed=False)
            text = "Senha fixa desligada. Uma senha automática está valendo."
        else:
            error = prefs.password_error(password)
            if error:
                self.message.config(text=error, style="Error.TLabel")
                return
            self.win.set_password(password, fixed=True)
            text = "Senha fixa salva."
        self.message.config(text=text, style="Dim.TLabel")


def main():
    if "--agent" in sys.argv[1:2]:
        run_agent(sys.argv[2:])
    root = tk.Tk()
    Window(root)
    root.mainloop()


if __name__ == "__main__":
    main()

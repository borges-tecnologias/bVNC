#!/usr/bin/env python3
"""
Janela do VNC Ponte para o Ubuntu (GTK4 + libadwaita).

Mostra ID e senha, liga/desliga o compartilhamento e exibe o estado.
O agente roda como processo filho (agent.py) e o estado vem do log dele:
assim o loop GLib da janela não disputa com o loop do portal, que roda em
outra thread dentro do agente.
"""
import sys
from pathlib import Path

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

from agent import VERSION, gen_password, lan_ips, load_config, save_config  # noqa: E402

AGENT = str(Path(__file__).with_name("agent.py"))
DEFAULT_SERVER = "ip.israelborges.com.br"


def parse_event(line):
    """Linha do log do agente -> (campo, valor) para a interface, ou None."""
    rules = [
        ("tela compartilhada", ("screen", "Compartilhada")),
        ("Aguardando permissão", ("screen", "Aguardando permissão do GNOME…")),
        ("Não foi possível compartilhar", ("error", line.split(": ", 1)[-1])),
        ("Address already in use", ("error", "Porta 22118 em uso: já existe um agente rodando.")),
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


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="VNC Ponte", default_width=440)
        self.cfg = load_config()
        self.proc = None
        self.viewers = 0
        self.restarting = False

        page = Adw.PreferencesPage()

        # --- identidade
        ident = Adw.PreferencesGroup(title="Este computador",
                                     description="Informe a ID e a senha no app do celular.")
        self.id_row = Adw.ActionRow(title="ID", subtitle_selectable=True)
        self.id_row.add_css_class("property")
        self.id_row.add_suffix(self._icon_button("edit-copy-symbolic", "Copiar ID",
                                                 lambda *_: self._copy(self.cfg["id"])))
        self.pw_row = Adw.ActionRow(title="Senha", subtitle_selectable=True)
        self.pw_row.add_css_class("property")
        self.pw_visible = False
        self.eye = self._icon_button("view-reveal-symbolic", "Mostrar senha", self._toggle_pw)
        self.pw_row.add_suffix(self.eye)
        self.pw_row.add_suffix(self._icon_button("edit-copy-symbolic", "Copiar senha",
                                                 lambda *_: self._copy(self.cfg["password"])))
        self.pw_row.add_suffix(self._icon_button("view-refresh-symbolic", "Gerar nova senha",
                                                 self._new_password))
        ip_row = Adw.ActionRow(title="IP na rede local", subtitle=", ".join(lan_ips()) or "?")
        ip_row.add_css_class("property")
        for r in (self.id_row, self.pw_row, ip_row):
            ident.add(r)
        page.add(ident)

        # --- compartilhamento
        share = Adw.PreferencesGroup(title="Acesso remoto")
        self.switch_row = Adw.SwitchRow(title="Permitir acesso a este computador")
        self.switch_row.connect("notify::active", self._on_switch)
        self.server_row = Adw.EntryRow(title="Servidor de ID (vazio = só rede local)")
        self.server_row.set_text(self.cfg.get("server", DEFAULT_SERVER))
        self.server_row.set_show_apply_button(True)
        self.server_row.connect("apply", self._on_server_apply)
        share.add(self.switch_row)
        share.add(self.server_row)
        page.add(share)

        # --- estado
        state = Adw.PreferencesGroup(title="Estado")
        self.screen_row = self._state_row("Tela", "Desligado")
        self.srv_row = self._state_row("Servidor de ID", "Desligado")
        self.view_row = self._state_row("Conexões ativas", "0")
        self.event_row = self._state_row("Último evento", "—")
        for r in (self.screen_row, self.srv_row, self.view_row, self.event_row):
            state.add(r)
        page.add(state)

        view = Adw.ToolbarView()
        view.add_top_bar(Adw.HeaderBar(title_widget=Adw.WindowTitle(title="VNC Ponte", subtitle=f"versão {VERSION}")))
        self.toasts = Adw.ToastOverlay(child=page)
        view.set_content(self.toasts)
        self.set_content(view)
        self._refresh_identity()
        self.connect("close-request", lambda *_: self._stop() or False)

    # ------------------------------------------------------------ helpers de UI
    def _icon_button(self, icon, tip, cb):
        b = Gtk.Button(icon_name=icon, tooltip_text=tip, valign=Gtk.Align.CENTER)
        b.add_css_class("flat")
        b.update_property([Gtk.AccessibleProperty.LABEL], [tip])
        b.connect("clicked", cb)
        return b

    def _state_row(self, title, value):
        r = Adw.ActionRow(title=title, subtitle=value)
        r.add_css_class("property")
        return r

    def _toast(self, text):
        self.toasts.add_toast(Adw.Toast(title=text, timeout=3))

    def _copy(self, text):
        Gdk.Display.get_default().get_clipboard().set(text)
        self._toast("Copiado")

    def _refresh_identity(self):
        i = self.cfg["id"]
        self.id_row.set_subtitle(f"{i[:3]} {i[3:6]} {i[6:]}")
        self.pw_row.set_subtitle(self.cfg["password"] if self.pw_visible else "••••••••")

    def _toggle_pw(self, *_):
        self.pw_visible = not self.pw_visible
        self.eye.set_icon_name("view-conceal-symbolic" if self.pw_visible else "view-reveal-symbolic")
        self._refresh_identity()

    def _new_password(self, *_):
        self.cfg = load_config()  # o agente pode ter trocado a ID
        self.cfg["password"] = gen_password()
        save_config(self.cfg)
        self._refresh_identity()
        self._toast("Nova senha gerada")
        self._restart()  # o agente lê a senha só ao iniciar

    def _on_server_apply(self, row):
        self.cfg = load_config()
        self.cfg["server"] = row.get_text().strip()
        save_config(self.cfg)
        self._toast("Servidor salvo")
        self._restart()

    # ------------------------------------------------------------ processo do agente
    def _on_switch(self, row, _pspec):
        self._start() if row.get_active() else self._stop()

    def _restart(self):
        if self.proc:
            self.restarting = True
            self._stop()

    def _start(self):
        argv = [sys.executable, "-u", AGENT]
        server = self.cfg.get("server", DEFAULT_SERVER).strip()
        if server:
            argv += ["--server", server]
        self.viewers = 0
        self.view_row.set_subtitle("0")
        self.screen_row.set_subtitle("Iniciando…")
        self.srv_row.set_subtitle("Conectando…" if server else "Não usado (só rede local)")
        self.proc = Gio.Subprocess.new(argv, Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_MERGE)
        stream = Gio.DataInputStream.new(self.proc.get_stdout_pipe())
        stream.read_line_async(GLib.PRIORITY_DEFAULT, None, self._on_line, self.proc)
        self.proc.wait_async(None, self._on_exit)

    def _stop(self):
        if self.proc:
            self.proc.send_signal(2)  # SIGINT: o agente fecha a sessão do portal

    def _on_line(self, stream, result, proc):
        try:
            line, _ = stream.read_line_finish_utf8(result)
        except GLib.Error:
            return
        if line is None:
            return
        ev = parse_event(line)
        if ev and proc is self.proc:
            kind, val = ev
            if kind == "screen":
                self.screen_row.set_subtitle(val)
            elif kind == "server":
                self.srv_row.set_subtitle(val)
            elif kind == "viewer":
                self.viewers = max(0, self.viewers + val)
                self.view_row.set_subtitle(str(self.viewers))
                self.event_row.set_subtitle("Celular conectou" if val > 0 else "Celular desconectou")
            elif kind == "event":
                self.event_row.set_subtitle(val)
                self._toast(val)
            elif kind == "error":
                self.event_row.set_subtitle(val)
                self._toast(val)
            elif kind == "reload":
                self.cfg = load_config()
                self._refresh_identity()
        stream.read_line_async(GLib.PRIORITY_DEFAULT, None, self._on_line, proc)

    def _on_exit(self, proc, _result):
        if proc is not self.proc:
            return
        self.proc = None
        self.screen_row.set_subtitle("Desligado")
        self.srv_row.set_subtitle("Desligado")
        self.viewers = 0
        self.view_row.set_subtitle("0")
        if self.restarting:
            self.restarting = False
            self._start()
        elif self.switch_row.get_active():
            self.switch_row.set_active(False)  # o agente parou sozinho (erro ou negado)


def main():
    app = Adw.Application(application_id="com.vncponte.Agent")
    app.connect("activate", lambda a: (a.get_active_window() or Window(a)).present())
    # Cobre saídas sem fechar a janela (Ctrl+Q, app.quit): não deixa o agente órfão.
    app.connect("shutdown", lambda a: [w._stop() for w in a.get_windows()])
    app.run(None)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""
Janela do bVNC para o Ubuntu (GTK4 + libadwaita).

Mostra ID e senha, liga/desliga o compartilhamento e exibe o estado.
O agente roda como processo filho (agent.py) e o estado vem do log dele:
assim o loop GLib da janela não disputa com o loop do portal, que roda em
outra thread dentro do agente.
"""
import os
import sys
import threading
from pathlib import Path

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk  # noqa: E402

import prefs  # noqa: E402
import qr  # noqa: E402
import update  # noqa: E402
from agent import VERSION, gen_password, lan_ips, load_config, update_config  # noqa: E402
from events import parse_event  # noqa: E402

AGENT = str(Path(__file__).with_name("agent.py"))
DEFAULT_SERVER = "ip.israelborges.com.br"


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="bVNC", default_width=440)
        self.cfg = load_config()
        self.proc = None
        self.viewers = 0
        self.restarting = False
        self.release = None  # (versão, instalador) da última Release
        self.updating = False

        page = Adw.PreferencesPage()

        # --- identidade
        ident = Adw.PreferencesGroup(title="Este computador",
                                     description="Leia o QR Code com o app do celular ou digite a ID e a senha.")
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
        self.new_btn = self._icon_button("view-refresh-symbolic", "Gerar nova senha", self._new_password)
        self.pw_row.add_suffix(self.new_btn)
        ip_row = Adw.ActionRow(title="IP na rede local", subtitle=", ".join(lan_ips()) or "?")
        ip_row.add_css_class("property")
        qr_btn = Gtk.Button(label="Mostrar QR Code", margin_top=12)
        qr_btn.add_css_class("suggested-action")
        qr_btn.connect("clicked", self._show_qr)
        for r in (self.id_row, self.pw_row, ip_row, qr_btn):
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
        header = Adw.HeaderBar(title_widget=Adw.WindowTitle(title="bVNC", subtitle=f"versão {VERSION}"))
        header.pack_end(self._icon_button("emblem-system-symbolic", "Ajustes", self._show_settings))
        view.add_top_bar(header)
        self.banner = Adw.Banner(button_label="Atualizar")
        self.banner.connect("button-clicked", lambda *_: self._update())
        view.add_top_bar(self.banner)
        self.toasts = Adw.ToastOverlay(child=page)
        view.set_content(self.toasts)
        self.set_content(view)
        self.css = Gtk.CssProvider()
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), self.css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        self._apply_appearance()
        self._refresh_identity()
        self.connect("close-request", lambda *_: self._stop() or False)
        self._check_updates(asked=False)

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
        # Com senha fixa, ela só muda nos Ajustes.
        self.new_btn.set_sensitive(not self.cfg.get("password_fixed"))

    def _toggle_pw(self, *_):
        self.pw_visible = not self.pw_visible
        self.eye.set_icon_name("view-conceal-symbolic" if self.pw_visible else "view-reveal-symbolic")
        self._refresh_identity()

    def _new_password(self, *_):
        self._set_password(gen_password(), fixed=False)
        self._toast("Nova senha gerada")

    def _set_password(self, password, fixed):
        update_config(self.cfg, password=password, password_fixed=fixed)
        self._refresh_identity()
        self._restart()  # o agente lê a senha só ao iniciar

    def _on_server_apply(self, row):
        update_config(self.cfg, server=row.get_text().strip())
        self._toast("Servidor salvo")
        self._restart()

    def _server(self):
        return self.cfg.get("server", DEFAULT_SERVER).strip()

    # ------------------------------------------------------------ QR Code
    def _show_qr(self, *_):
        try:
            side, rgb = qr.to_rgb(qr.encode(prefs.qr_text(self.cfg, self._server(), lan_ips())), 320)
        except ValueError:
            self._toast("Endereço do servidor longo demais para o QR Code")
            return
        texture = Gdk.MemoryTexture.new(side, side, Gdk.MemoryFormat.R8G8B8, GLib.Bytes.new(rgb), side * 3)
        picture = Gtk.Picture(paintable=texture, can_shrink=False, halign=Gtk.Align.CENTER,
                              alternative_text="QR Code com a ID, a senha e o servidor")
        text = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER, max_width_chars=38, label=(
            "No app do celular, toque em “Ler QR Code” e aponte a câmera. A ID, a senha e o servidor "
            "são preenchidos sozinhos.\n\nQuem fotografar este código pode controlar este computador."))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18,
                      margin_top=12, margin_bottom=24, margin_start=24, margin_end=24)
        box.append(picture)
        box.append(text)
        view = Adw.ToolbarView(content=box)
        view.add_top_bar(Adw.HeaderBar())
        Adw.Dialog(title="QR Code de acesso", child=view).present(self)

    # ------------------------------------------------------------ atualização
    def _background(self, work, done):
        """Roda work() fora da thread da janela e chama done(resultado, erro) nela."""
        def run():
            result = error = None
            try:
                result = work()
            except update.UpdateError as e:
                error = str(e)
            GLib.idle_add(done, result, error)
        threading.Thread(target=run, daemon=True).start()

    def _check_updates(self, asked):
        """Ao abrir (asked=False), só a faixa avisa. Pelo botão, a resposta sempre aparece."""
        def done(release, error):
            if release:
                self.release = release
                self._refresh_banner()
            if asked:
                self._show_update(error or update.message(release[0]))

        if self.updating:
            return
        if asked:
            self._toast("Verificando atualizações…")
        self._background(update.published_version, done)

    def _can_update(self):
        return bool(self.release and self.release[1] and update.is_newer(self.release[0]))

    def _refresh_banner(self):
        self.banner.set_title(update.message(self.release[0]))
        self.banner.set_button_label("Atualizar" if self._can_update() else None)
        self.banner.set_revealed(update.is_newer(self.release[0]))

    def _show_update(self, text):
        dialog = Adw.AlertDialog(heading="Atualização", body=text)
        dialog.add_response("close", "Fechar")
        if self._can_update():
            dialog.set_body(f"{text}\n\nO bVNC baixa, instala e abre de novo sozinho. "
                            "O acesso remoto é desligado; ligue de novo depois.")
            dialog.add_response("update", "Atualizar")
            dialog.set_response_appearance("update", Adw.ResponseAppearance.SUGGESTED)
            dialog.connect("response::update", lambda *_: self._update())
        dialog.present(self)

    def _update(self):
        if self.updating:
            return
        self.updating = True
        version, installer = self.release

        def done(_result, error):
            self.updating = False
            if error:
                self._refresh_banner()
                self._show_update(error)
                return
            app = self.get_application()
            app.reopen = True
            app.quit()

        self.banner.set_title(f"Baixando e instalando a versão {version}…")
        self.banner.set_button_label(None)
        self.banner.set_revealed(True)
        self._background(lambda: update.install_deb(installer), done)

    # ------------------------------------------------------------ ajustes
    def _apply_appearance(self):
        scheme = {"dark": Adw.ColorScheme.FORCE_DARK, "light": Adw.ColorScheme.FORCE_LIGHT,
                  "system": Adw.ColorScheme.DEFAULT}[prefs.theme(self.cfg)]
        Adw.StyleManager.get_default().set_color_scheme(scheme)
        bg = prefs.accent(self.cfg)
        fg = prefs.text_on(bg)
        css = (f"@define-color accent_bg_color {bg};\n@define-color accent_fg_color {fg};\n"
               f"@define-color accent_color {bg};\n")
        if (Adw.get_major_version(), Adw.get_minor_version()) >= (1, 6):  # passou a usar variáveis CSS
            css += f":root {{ --accent-bg-color: {bg}; --accent-fg-color: {fg}; }}\n"
        self.css.load_from_data(css, -1)

    def _show_settings(self, *_):
        page = Adw.PreferencesPage()
        look = Adw.PreferencesGroup(title="Aparência")
        themes = [value for value, _ in prefs.THEMES]
        theme_row = Adw.ComboRow(title="Tema", model=Gtk.StringList.new([name for _, name in prefs.THEMES]))
        theme_row.set_selected(themes.index(prefs.theme(self.cfg)))

        def set_look(**changes):
            update_config(self.cfg, **changes)
            self._apply_appearance()

        theme_row.connect("notify::selected", lambda r, _p: set_look(theme=themes[r.get_selected()]))
        look.add(theme_row)

        colors = [value for value, _ in prefs.ACCENTS]
        names = [name for _, name in prefs.ACCENTS] + ["Personalizada"]
        color_row = Adw.ComboRow(title="Cor", model=Gtk.StringList.new(names))
        rgba = Gdk.RGBA()
        rgba.parse(prefs.accent(self.cfg))
        picker = Gtk.ColorDialogButton(dialog=Gtk.ColorDialog(title="Escolha a cor", with_alpha=False),
                                       rgba=rgba, valign=Gtk.Align.CENTER, tooltip_text="Escolher outra cor")

        def index_of(color):
            return colors.index(color) if color in colors else len(colors)

        def on_preset(row, _pspec):
            i = row.get_selected()
            if i < len(colors) and colors[i] != prefs.accent(self.cfg):
                new = Gdk.RGBA()
                new.parse(colors[i])
                picker.set_rgba(new)  # on_pick grava

        def on_pick(button, _pspec):
            c = button.get_rgba()
            color = "#" + "".join(f"{round(v * 255):02x}" for v in (c.red, c.green, c.blue))
            set_look(accent=color)
            color_row.set_selected(index_of(color))

        color_row.set_selected(index_of(prefs.accent(self.cfg)))
        color_row.connect("notify::selected", on_preset)
        picker.connect("notify::rgba", on_pick)
        pick_row = Adw.ActionRow(title="Escolher outra cor", activatable_widget=picker)
        pick_row.add_suffix(picker)
        look.add(color_row)
        look.add(pick_row)
        page.add(look)

        hint = (f"Fica valendo para sempre, até você mudar aqui. De {prefs.MIN_PASSWORD} a "
                f"{prefs.MAX_PASSWORD} caracteres. Deixe vazio para voltar à senha automática.")
        safety = Adw.PreferencesGroup(title="Senha fixa", description=hint)
        pw_row = Adw.PasswordEntryRow(title="Senha fixa", show_apply_button=True)
        if self.cfg.get("password_fixed"):
            pw_row.set_text(self.cfg["password"])
        dialog = Adw.PreferencesDialog(title="Ajustes")

        def on_password(row):
            password = row.get_text()
            error = prefs.password_error(password) if password else None
            if error:
                row.add_css_class("error")
                dialog.add_toast(Adw.Toast(title=error, timeout=4))
                return
            row.remove_css_class("error")
            if password:
                self._set_password(password, fixed=True)
                dialog.add_toast(Adw.Toast(title="Senha fixa salva", timeout=3))
            else:
                if self.cfg.get("password_fixed"):
                    self._set_password(gen_password(), fixed=False)
                dialog.add_toast(Adw.Toast(title="Senha automática ligada", timeout=3))

        pw_row.connect("apply", on_password)
        safety.add(pw_row)
        page.add(safety)

        def on_check(*_):
            dialog.close()  # a resposta e o andamento aparecem na janela principal
            self._check_updates(asked=True)

        updates = Adw.PreferencesGroup(title="Atualização")
        check_btn = Gtk.Button(label="Verificar atualizações", valign=Gtk.Align.CENTER)
        check_btn.connect("clicked", on_check)
        version_row = Adw.ActionRow(title="Versão", subtitle=VERSION, activatable_widget=check_btn)
        version_row.add_suffix(check_btn)
        updates.add(version_row)
        page.add(updates)
        dialog.add(page)
        dialog.present(self)

    # ------------------------------------------------------------ processo do agente
    def _on_switch(self, row, _pspec):
        self._start() if row.get_active() else self._stop()

    def _restart(self):
        if self.proc:
            self.restarting = True
            self._stop()

    def _start(self):
        argv = [sys.executable, "-u", AGENT]
        server = self._server()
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
    app.reopen = False
    app.run(None)
    if app.reopen:  # atualizado: abre a versão que acabou de ser instalada
        os.execv("/usr/bin/bvnc", ["bvnc"])


if __name__ == "__main__":
    main()

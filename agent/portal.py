"""
Captura de tela e injeção de mouse/teclado no Wayland (GNOME) usando o
xdg-desktop-portal:

  org.freedesktop.portal.RemoteDesktop  -> controle de mouse e teclado
  org.freedesktop.portal.ScreenCast     -> stream PipeWire da tela

Na primeira execução o GNOME mostra um diálogo pedindo permissão. O portal
devolve um "restore_token" que salvamos; nas próximas vezes a sessão é
restaurada sem perguntar de novo.

Tudo o que é D-Bus/GStreamer roda em uma thread com o GLib MainLoop. O resto
do agente (asyncio) chama os métodos públicos, que repassam para essa thread
via GLib.idle_add (dbus-python não é thread-safe).
"""
import logging
import secrets
import threading

import dbus
from dbus.mainloop.glib import DBusGMainLoop

import gi
gi.require_version("Gst", "1.0")
from gi.repository import GLib, Gst  # noqa: E402

log = logging.getLogger("portal")

BUS_NAME = "org.freedesktop.portal.Desktop"
OBJ_PATH = "/org/freedesktop/portal/desktop"
RD_IFACE = "org.freedesktop.portal.RemoteDesktop"
SC_IFACE = "org.freedesktop.portal.ScreenCast"
REQ_IFACE = "org.freedesktop.portal.Request"
SESSION_IFACE = "org.freedesktop.portal.Session"

DEV_KEYBOARD = 1
DEV_POINTER = 2
SRC_MONITOR = 1
CURSOR_EMBEDDED = 2
PERSIST_PERMANENT = 2

BTN_CODES = {"left": 0x110, "right": 0x111, "middle": 0x112}  # códigos evdev


class PortalError(RuntimeError):
    pass


class ScreenSession:
    def __init__(self, restore_token=None, max_width=1920, fps=15, quality=70):
        self.restore_token = restore_token
        self.max_width = max_width
        self.fps = fps
        self.quality = quality

        self.width = 0          # tamanho lógico do stream (coordenadas do mouse)
        self.height = 0
        self.node_id = None
        self.session = None

        self.frame = None       # último JPEG
        self.frame_seq = 0
        self.frame_cond = threading.Condition()

        self.on_closed = None   # callback quando o usuário encerra o compartilhamento
        self._ready = threading.Event()
        self._error = None
        self._thread = None
        self._loop = None

    # ------------------------------------------------------------ início
    def start(self, timeout=120):
        """Bloqueia até a sessão estar pronta (ou o usuário negar)."""
        self._thread = threading.Thread(target=self._run, name="glib", daemon=True)
        self._thread.start()
        if not self._ready.wait(timeout):
            raise PortalError("tempo esgotado esperando permissão de compartilhamento")
        if self._error:
            raise PortalError(self._error)

    def _run(self):
        DBusGMainLoop(set_as_default=True)
        Gst.init(None)
        self.bus = dbus.SessionBus()
        self.portal = self.bus.get_object(BUS_NAME, OBJ_PATH)
        self.rd = dbus.Interface(self.portal, RD_IFACE)
        self.sc = dbus.Interface(self.portal, SC_IFACE)
        self._loop = GLib.MainLoop()
        GLib.idle_add(self._create_session)
        self._loop.run()

    def _fail(self, msg):
        self._error = msg
        self._ready.set()

    # ------------------------------------------------------------ helpers de Request
    def _request_path(self, token):
        sender = self.bus.get_unique_name()[1:].replace(".", "_")
        return f"/org/freedesktop/portal/desktop/request/{sender}/{token}"

    def _call(self, method, *args, options, callback):
        """Chama um método do portal que responde via sinal Request.Response."""
        token = "vncp" + secrets.token_hex(6)
        options["handle_token"] = token
        path = self._request_path(token)

        def on_response(response, results):
            match.remove()
            if response != 0:
                reason = {1: "cancelado pelo usuário", 2: "erro"}.get(int(response), str(response))
                self._fail(f"{method}: {reason}")
                return
            callback(results)

        # Inscreve no sinal ANTES da chamada para não perder a resposta.
        match = self.bus.add_signal_receiver(
            on_response, signal_name="Response", dbus_interface=REQ_IFACE,
            bus_name=BUS_NAME, path=path,
        )
        iface = self.sc if method in ("SelectSources",) else self.rd
        try:
            getattr(iface, method)(*args, dbus.Dictionary(options, signature="sv"))
        except dbus.DBusException as e:
            match.remove()
            self._fail(f"{method}: {e.get_dbus_message()}")

    # ------------------------------------------------------------ fluxo do portal
    def _create_session(self):
        self._call("CreateSession", options={
            "session_handle_token": "vncp" + secrets.token_hex(6),
        }, callback=self._on_session)
        return False

    def _on_session(self, results):
        self.session = str(results["session_handle"])
        self.bus.add_signal_receiver(
            self._on_session_closed, signal_name="Closed",
            dbus_interface=SESSION_IFACE, bus_name=BUS_NAME, path=self.session,
        )
        opts = {
            "types": dbus.UInt32(DEV_KEYBOARD | DEV_POINTER),
            "persist_mode": dbus.UInt32(PERSIST_PERMANENT),
        }
        if self.restore_token:
            opts["restore_token"] = self.restore_token
        self._call("SelectDevices", self.session, options=opts, callback=self._on_devices)

    def _on_devices(self, _results):
        cursor_modes = int(self.portal.Get(SC_IFACE, "AvailableCursorModes",
                                           dbus_interface=dbus.PROPERTIES_IFACE))
        opts = {"types": dbus.UInt32(SRC_MONITOR), "multiple": False}
        if cursor_modes & CURSOR_EMBEDDED:
            opts["cursor_mode"] = dbus.UInt32(CURSOR_EMBEDDED)
        self._call("SelectSources", self.session, options=opts, callback=self._on_sources)

    def _on_sources(self, _results):
        self._call("Start", self.session, "", options={}, callback=self._on_started)

    def _on_started(self, results):
        streams = results.get("streams", [])
        if not streams:
            self._fail("o portal não retornou nenhuma tela")
            return
        node_id, props = streams[0]
        self.node_id = int(node_id)
        size = props.get("size")
        if size:
            self.width, self.height = int(size[0]), int(size[1])
        if "restore_token" in results:
            self.restore_token = str(results["restore_token"])
        devices = int(results.get("devices", 0))
        if not devices & DEV_POINTER:
            log.warning("permissão de mouse não concedida; só visualização")

        fd = self.sc.OpenPipeWireRemote(self.session, dbus.Dictionary({}, signature="sv"))
        self._start_pipeline(fd.take())
        log.info("tela compartilhada: node=%d %dx%d", self.node_id, self.width, self.height)
        self._ready.set()

    def _on_session_closed(self, *_):
        log.warning("sessão de compartilhamento encerrada pelo sistema/usuário")
        if self.on_closed:
            self.on_closed()

    # ------------------------------------------------------------ GStreamer
    def _start_pipeline(self, fd):
        w = self.width or 1920
        h = self.height or 1080
        if w > self.max_width:
            h = int(h * self.max_width / w) // 2 * 2
            w = self.max_width
        desc = (
            f"pipewiresrc fd={fd} path={self.node_id} always-copy=true keepalive-time=1000 "
            f"! videoconvert ! videoscale ! video/x-raw,width={w},height={h} "
            f"! videorate max-rate={self.fps} drop-only=true "
            f"! jpegenc quality={self.quality} "
            f"! appsink name=sink emit-signals=true max-buffers=1 drop=true sync=false"
        )
        log.debug("pipeline: %s", desc)
        self.pipeline = Gst.parse_launch(desc)
        sink = self.pipeline.get_by_name("sink")
        sink.connect("new-sample", self._on_sample)
        bus = self.pipeline.get_bus()
        bus.add_signal_watch()
        bus.connect("message::error", self._on_gst_error)
        self.pipeline.set_state(Gst.State.PLAYING)

    def _on_sample(self, sink):
        sample = sink.emit("pull-sample")
        buf = sample.get_buffer()
        ok, info = buf.map(Gst.MapFlags.READ)
        if ok:
            data = bytes(info.data)
            buf.unmap(info)
            with self.frame_cond:
                self.frame = data
                self.frame_seq += 1
                self.frame_cond.notify_all()
        return Gst.FlowReturn.OK

    def _on_gst_error(self, _bus, msg):
        err, dbg = msg.parse_error()
        log.error("GStreamer: %s (%s)", err.message, dbg)

    def wait_frame(self, after_seq, timeout=1.0):
        """Espera um quadro mais novo que after_seq. Retorna (seq, jpeg) ou None."""
        with self.frame_cond:
            if self.frame_seq <= after_seq:
                self.frame_cond.wait(timeout)
            if self.frame_seq > after_seq and self.frame:
                return self.frame_seq, self.frame
        return None

    # ------------------------------------------------------------ entrada (thread-safe)
    def _dispatch(self, fn, *args):
        def run():
            try:
                fn(self.session, dbus.Dictionary({}, signature="sv"), *args)
            except dbus.DBusException as e:
                log.debug("entrada falhou: %s", e.get_dbus_message())
            return False
        GLib.idle_add(run)

    def pointer_move(self, nx, ny):
        """nx, ny normalizados de 0 a 1."""
        x = max(0.0, min(1.0, nx)) * (self.width - 1)
        y = max(0.0, min(1.0, ny)) * (self.height - 1)
        self._dispatch(self.rd.NotifyPointerMotionAbsolute,
                       dbus.UInt32(self.node_id), dbus.Double(x), dbus.Double(y))

    def pointer_button(self, button, pressed):
        code = BTN_CODES.get(button)
        if code:
            self._dispatch(self.rd.NotifyPointerButton,
                           dbus.Int32(code), dbus.UInt32(1 if pressed else 0))

    def scroll(self, steps):
        """steps > 0 rola para baixo."""
        self._dispatch(self.rd.NotifyPointerAxisDiscrete, dbus.UInt32(0), dbus.Int32(steps))

    def key(self, keysym, pressed):
        self._dispatch(self.rd.NotifyKeyboardKeysym,
                       dbus.Int32(keysym), dbus.UInt32(1 if pressed else 0))

    def type_text(self, text):
        for ch in text:
            cp = ord(ch)
            if ch == "\n":
                ks = 0xFF0D
            elif 0x20 <= cp <= 0x7E or 0xA0 <= cp <= 0xFF:
                ks = cp
            else:
                ks = 0x01000000 + cp   # keysym unicode
            self.key(ks, True)
            self.key(ks, False)

    def stop(self):
        def run():
            if getattr(self, "pipeline", None):
                self.pipeline.set_state(Gst.State.NULL)
            if self.session:
                try:
                    self.bus.get_object(BUS_NAME, self.session).Close(dbus_interface=SESSION_IFACE)
                except dbus.DBusException:
                    pass
            self._loop.quit()
            return False
        if self._loop:
            GLib.idle_add(run)

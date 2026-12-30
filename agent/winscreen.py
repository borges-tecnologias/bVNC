"""
Captura de tela e injeção de mouse/teclado no Windows 10/11.

Mesma interface de portal.ScreenSession (Ubuntu):
  captura  -> PIL.ImageGrab numa thread, monitor principal, JPEG
  entrada  -> SendInput via ctypes

As funções de conversão (coordenadas, teclas) não dependem do Windows e são
testadas por test_winscreen.py em qualquer sistema.
"""
import ctypes
import io
import logging
import sys
import threading
import time

log = logging.getLogger("winscreen")

if sys.platform == "win32":
    # Antes de qualquer captura ou janela: sem isso, com a tela em 125% ou 150%,
    # o Windows informa tamanhos falsos e o clique cai no lugar errado.
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (OSError, AttributeError):
        pass  # já definido
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
else:
    _user32 = None

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_ABSOLUTE = 0x8000
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
WHEEL_DELTA = 120

BUTTONS = {"left": (0x0002, 0x0004), "right": (0x0008, 0x0010), "middle": (0x0020, 0x0040)}

VK_RETURN = 0x0D
KEYSYM_TO_VK = {
    0xFF0D: VK_RETURN,
    0xFF08: 0x08,  # BackSpace
    0xFF09: 0x09,  # Tab
    0xFF1B: 0x1B,  # Esc
    0xFF51: 0x25, 0xFF52: 0x26, 0xFF53: 0x27, 0xFF54: 0x28,  # esquerda, cima, direita, baixo
    0xFFFF: 0x2E,  # Delete
    0xFF50: 0x24,  # Home
    0xFF57: 0x23,  # End
}
# Teclas "estendidas": sem a marca, o Windows as trata como as do teclado numérico.
EXTENDED_VKS = {0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2E}

KEEPALIVE = 1.0   # reenvia o último quadro para quem acabou de conectar
IDLE_AFTER = 5.0  # sem ninguém pedindo quadros, para de capturar


# ---------------------------------------------------------------- estruturas do SendInput
# Tipos de tamanho fixo (não wintypes): o teste confere o layout também fora do Windows.
class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", ctypes.c_int32), ("dy", ctypes.c_int32), ("mouseData", ctypes.c_uint32),
                ("dwFlags", ctypes.c_uint32), ("time", ctypes.c_uint32), ("dwExtraInfo", ctypes.c_size_t)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", ctypes.c_uint16), ("wScan", ctypes.c_uint16), ("dwFlags", ctypes.c_uint32),
                ("time", ctypes.c_uint32), ("dwExtraInfo", ctypes.c_size_t)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", ctypes.c_uint32), ("u", _INPUTUNION)]


if _user32:
    _user32.SendInput.argtypes = (ctypes.c_uint, ctypes.POINTER(INPUT), ctypes.c_int)
    _user32.SendInput.restype = ctypes.c_uint
    _user32.MapVirtualKeyW.argtypes = (ctypes.c_uint, ctypes.c_uint)
    _user32.MapVirtualKeyW.restype = ctypes.c_uint


# ---------------------------------------------------------------- conversões (puras)
def to_absolute(n):
    """0..1 -> 0..65535, a escala do MOUSEEVENTF_ABSOLUTE."""
    return round(max(0.0, min(1.0, n)) * 65535)


def scaled_size(w, h, max_width):
    if w <= max_width:
        return w, h
    return max_width, max(1, round(h * max_width / w))


def keysym_to_char(keysym):
    """keysym X11 -> caractere, ou None se não for um caractere."""
    if 0x20 <= keysym <= 0x7E or 0xA0 <= keysym <= 0xFF:
        return chr(keysym)
    cp = keysym - 0x01000000
    if 0x20 <= cp <= 0x10FFFF and not 0xD800 <= cp <= 0xDFFF:
        return chr(cp)
    return None


def utf16_units(ch):
    """Códigos UTF-16 do caractere (dois, se estiver fora do BMP)."""
    data = ch.encode("utf-16-le", "ignore")
    return [int.from_bytes(data[i:i + 2], "little") for i in range(0, len(data), 2)]


def mouse_input(flags, dx=0, dy=0, data=0):
    ev = INPUT(type=INPUT_MOUSE)
    ev.mi = MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, 0)
    return ev


def vk_input(vk, pressed):
    flags = (0 if pressed else KEYEVENTF_KEYUP) | (KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0)
    scan = _user32.MapVirtualKeyW(vk, 0) if _user32 else 0
    ev = INPUT(type=INPUT_KEYBOARD)
    ev.ki = KEYBDINPUT(vk, scan, flags, 0, 0)
    return ev


def unicode_inputs(ch, pressed):
    flags = KEYEVENTF_UNICODE | (0 if pressed else KEYEVENTF_KEYUP)
    out = []
    for unit in utf16_units(ch):
        ev = INPUT(type=INPUT_KEYBOARD)
        ev.ki = KEYBDINPUT(0, unit, flags, 0, 0)
        out.append(ev)
    return out


def key_inputs(keysym, pressed):
    vk = KEYSYM_TO_VK.get(keysym)
    if vk:
        return [vk_input(vk, pressed)]
    ch = keysym_to_char(keysym)
    return unicode_inputs(ch, pressed) if ch else []


def text_inputs(text):
    out = []
    for ch in text.replace("\r\n", "\n"):
        if ch in "\n\t":
            vk = VK_RETURN if ch == "\n" else 0x09
            out += [vk_input(vk, True), vk_input(vk, False)]
        elif ch >= " ":
            out += unicode_inputs(ch, True) + unicode_inputs(ch, False)
    return out


# ---------------------------------------------------------------- sessão
class PortalError(RuntimeError):
    pass


class ScreenSession:
    def __init__(self, restore_token=None, max_width=1920, fps=15, quality=70):
        self.restore_token = None   # não usado no Windows
        self.max_width = max_width
        self.fps = max(1, fps)
        self.quality = quality

        self.width = 0              # tamanho real do monitor principal, em pixels
        self.height = 0

        self.frame = None           # último JPEG
        self.frame_seq = 0
        self.frame_cond = threading.Condition()

        self.on_closed = None       # no Windows nunca é chamado
        self._ready = threading.Event()
        self._stop = threading.Event()
        self._error = None
        self._wanted = threading.Event()   # alguém está pedindo quadros
        self._last_request = 0.0
        self._input_failed = False

    # ------------------------------------------------------------ captura
    def start(self, timeout=120):
        threading.Thread(target=self._run, name="captura", daemon=True).start()
        if not self._ready.wait(timeout):
            raise PortalError("tempo esgotado ao capturar a tela")
        if self._error:
            raise PortalError(self._error)

    def _grab(self):
        from PIL import Image, ImageGrab
        img = ImageGrab.grab()
        self.width, self.height = img.size   # acompanha mudanças de resolução
        size = scaled_size(*img.size, self.max_width)
        if size != img.size:
            img = img.resize(size, Image.Resampling.BILINEAR)
        buf = io.BytesIO()
        img.convert("RGB").save(buf, "JPEG", quality=self.quality)
        return buf.getvalue()

    def _run(self):
        try:
            jpeg = self._grab()
        except Exception as e:  # sem tela, não há o que compartilhar
            self._error = f"falha na captura: {e}"
            self._ready.set()
            return
        self._publish(jpeg)
        published = time.monotonic()
        log.info("tela compartilhada: %dx%d", self.width, self.height)
        self._last_request = published
        self._wanted.set()
        self._ready.set()

        failing = False
        while not self._stop.is_set():
            t0 = time.monotonic()
            if t0 - self._last_request > IDLE_AFTER:
                # Ninguém assistindo: não gasta CPU nem guarda imagem velha da tela.
                self._wanted.clear()
                with self.frame_cond:
                    self.frame = None
                self._wanted.wait()
                continue
            try:
                jpeg = self._grab()
                if failing:
                    log.info("captura voltou a funcionar")
                failing = False
            except Exception as e:  # UAC, tela bloqueada, troca de resolução
                if not failing:
                    log.warning("captura indisponível no momento: %s", e)
                failing = True
                self._stop.wait(0.5)
                continue
            now = time.monotonic()
            if jpeg != self.frame or now - published >= KEEPALIVE:
                self._publish(jpeg)
                published = now
            self._stop.wait(max(0.001, 1 / self.fps - (now - t0)))

    def _publish(self, jpeg):
        with self.frame_cond:
            self.frame = jpeg
            self.frame_seq += 1
            self.frame_cond.notify_all()

    def wait_frame(self, after_seq, timeout=1.0):
        """Espera um quadro mais novo que after_seq. Retorna (seq, jpeg) ou None."""
        self._last_request = time.monotonic()
        self._wanted.set()
        with self.frame_cond:
            self.frame_cond.wait_for(lambda: self.frame and self.frame_seq > after_seq, timeout)
            if self.frame and self.frame_seq > after_seq:
                return self.frame_seq, self.frame
        return None

    # ------------------------------------------------------------ entrada
    def _send(self, events):
        if not events:
            return
        arr = (INPUT * len(events))(*events)
        sent = _user32.SendInput(len(events), arr, ctypes.sizeof(INPUT))
        if sent != len(events):
            if not self._input_failed:  # uma vez só, para não encher o log a cada movimento
                log.warning("o Windows recusou a entrada (%d de %d, erro %d): janela de administrador?",
                            sent, len(events), ctypes.get_last_error())
            self._input_failed = True
        else:
            self._input_failed = False

    def pointer_move(self, nx, ny):
        """nx, ny normalizados de 0 a 1."""
        self._send([mouse_input(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE, to_absolute(nx), to_absolute(ny))])

    def pointer_button(self, button, pressed):
        flags = BUTTONS.get(button)
        if flags:
            self._send([mouse_input(flags[0 if pressed else 1])])

    def scroll(self, steps):
        """steps > 0 rola para baixo (no Windows, positivo rola para cima)."""
        self._send([mouse_input(MOUSEEVENTF_WHEEL, data=-WHEEL_DELTA * steps)])

    def key(self, keysym, pressed):
        self._send(key_inputs(keysym, pressed))

    def type_text(self, text):
        self._send(text_inputs(text))

    def stop(self):
        self._stop.set()
        self._wanted.set()

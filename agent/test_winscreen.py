"""Testes das conversões do agente Windows (rodam em qualquer sistema):  python agent/test_winscreen.py"""
import ctypes

import winscreen as w

# Layout do SendInput: tamanho errado faz a chamada retornar 0 em silêncio.
if ctypes.sizeof(ctypes.c_void_p) == 8:
    assert ctypes.sizeof(w.INPUT) == 40
    assert w.INPUT.u.offset == 8

# Coordenadas
assert [w.to_absolute(n) for n in (0, 0.5, 1, -3, 7)] == [0, 32768, 65535, 0, 65535]
assert w.scaled_size(3840, 2160, 1920) == (1920, 1080)
assert w.scaled_size(1366, 768, 1920) == (1366, 768)

# Rolagem: para baixo é negativo no Windows
assert w.mouse_input(w.MOUSEEVENTF_WHEEL, data=-120 * 3).mi.mouseData == 0x100000000 - 360


def keys(events):
    return [(e.ki.wVk, e.ki.wScan if not e.ki.wVk else None, e.ki.dwFlags) for e in events]


# Teclas especiais (setas, Home, End e Delete levam a marca de estendida)
for keysym, vk, ext in ((0xFF0D, 0x0D, 0), (0xFF08, 0x08, 0), (0xFF09, 0x09, 0), (0xFF1B, 0x1B, 0),
                        (0xFF51, 0x25, 1), (0xFF52, 0x26, 1), (0xFF53, 0x27, 1), (0xFF54, 0x28, 1),
                        (0xFFFF, 0x2E, 1), (0xFF50, 0x24, 1), (0xFF57, 0x23, 1)):
    assert keys(w.key_inputs(keysym, True)) == [(vk, None, ext)]
    assert keys(w.key_inputs(keysym, False)) == [(vk, None, ext | 2)]

# Caracteres
assert keys(w.key_inputs(ord("a"), True)) == [(0, 0x61, 4)]
assert keys(w.key_inputs(0xE1, False)) == [(0, 0xE1, 6)]                       # á (Latin-1)
assert keys(w.key_inputs(0x01000000 + 0x20AC, True)) == [(0, 0x20AC, 4)]       # €
assert w.key_inputs(0xFFE1, True) == []                                        # Shift não é caractere
assert w.utf16_units("😀") == [0xD83D, 0xDE00]

# Texto
assert keys(w.text_inputs("á\n")) == [(0, 0xE1, 4), (0, 0xE1, 6), (0x0D, None, 0), (0x0D, None, 2)]
assert keys(w.text_inputs("😀")) == [(0, 0xD83D, 4), (0, 0xDE00, 4), (0, 0xD83D, 6), (0, 0xDE00, 6)]
assert w.text_inputs("\x00\ud800") == []
print("ok")

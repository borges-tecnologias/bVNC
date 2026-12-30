"""
Gerador de QR Code só com a biblioteca padrão.

Cobre o que o app precisa: modo byte (UTF-8), correção de erro nível M e
versões 1 a 10 (até 213 bytes). O leitor equivalente é o QrDecoder.kt do Android.
"""

# versão -> (bytes de correção por bloco, tamanhos dos blocos de dados), nível M
BLOCKS = {
    1: (10, [16]), 2: (16, [28]), 3: (26, [44]), 4: (18, [32] * 2), 5: (24, [43] * 2),
    6: (16, [27] * 4), 7: (18, [31] * 4), 8: (22, [38] * 2 + [39] * 2),
    9: (22, [36] * 3 + [37] * 2), 10: (26, [43] * 4 + [44]),
}
ALIGN = {1: [], 2: [6, 18], 3: [6, 22], 4: [6, 26], 5: [6, 30], 6: [6, 34],
         7: [6, 22, 38], 8: [6, 24, 42], 9: [6, 26, 46], 10: [6, 28, 50]}
MASKS = [
    lambda r, c: (r + c) % 2 == 0,
    lambda r, c: r % 2 == 0,
    lambda r, c: c % 3 == 0,
    lambda r, c: (r + c) % 3 == 0,
    lambda r, c: (r // 2 + c // 3) % 2 == 0,
    lambda r, c: r * c % 2 + r * c % 3 == 0,
    lambda r, c: (r * c % 2 + r * c % 3) % 2 == 0,
    lambda r, c: ((r + c) % 2 + r * c % 3) % 2 == 0,
]

# ---------------------------------------------------------------- Reed-Solomon em GF(256)
EXP, LOG = [0] * 512, [0] * 256
_x = 1
for _i in range(255):
    EXP[_i] = _x
    LOG[_x] = _i
    _x = _x << 1 ^ (0x11D if _x & 0x80 else 0)
for _i in range(255, 512):
    EXP[_i] = EXP[_i - 255]


def _mul(a, b):
    return EXP[LOG[a] + LOG[b]] if a and b else 0


def _ecc(data, n):
    gen = [1]
    for i in range(n):
        gen = [a ^ _mul(b, EXP[i]) for a, b in zip(gen + [0], [0] + gen)]
    rem = [0] * n
    for byte in data:
        f = byte ^ rem[0]
        rem = [a ^ _mul(g, f) for a, g in zip(rem[1:] + [0], gen[1:])]
    return rem


def _bch(value, poly, bits):
    rem = value << bits
    while rem.bit_length() > bits:
        rem ^= poly << rem.bit_length() - poly.bit_length()
    return value << bits | rem


# ---------------------------------------------------------------- montagem
def _codewords(data):
    for version, (n_ec, sizes) in BLOCKS.items():
        count_bits = 8 if version < 10 else 16
        if 4 + count_bits + 8 * len(data) <= 8 * sum(sizes):
            break
    else:
        raise ValueError("dados longos demais para o QR Code")
    capacity = sum(sizes)
    bits = "0100" + format(len(data), f"0{count_bits}b") + "".join(format(b, "08b") for b in data)
    bits += "0" * min(4, 8 * capacity - len(bits))
    bits += "0" * (-len(bits) % 8)
    words = [int(bits[i:i + 8], 2) for i in range(0, len(bits), 8)]
    words += [(0xEC, 0x11)[i % 2] for i in range(capacity - len(words))]
    blocks, pos = [], 0
    for size in sizes:
        blocks.append(words[pos:pos + size])
        pos += size
    out = [b[i] for i in range(max(sizes)) for b in blocks if i < len(b)]
    eccs = [_ecc(b, n_ec) for b in blocks]
    return version, out + [e[i] for i in range(n_ec) for e in eccs]


def _penalty(m):
    n = len(m)
    score = 0
    for lines in (m, list(zip(*m))):
        for line in lines:
            text = "".join("1" if v else "0" for v in line)
            run = 1
            for a, b in zip(text, text[1:] + "x"):
                if a == b:
                    run += 1
                else:
                    score += run - 2 if run >= 5 else 0
                    run = 1
            for pattern in ("10111010000", "00001011101"):
                score += 40 * sum(text.startswith(pattern, i) for i in range(n - 10))
    score += 3 * sum(m[r][c] == m[r][c + 1] == m[r + 1][c] == m[r + 1][c + 1]
                     for r in range(n - 1) for c in range(n - 1))
    dark = sum(map(sum, m)) * 100 / (n * n)
    return score + 10 * int(abs(dark - 50) / 5)


def encode(text):
    """Texto -> matriz de bool (True = módulo escuro), sem a margem branca."""
    version, words = _codewords(text.encode("utf-8"))
    n = 17 + 4 * version
    base = [[None] * n for _ in range(n)]

    def finder(r0, c0):
        for r in range(-1, 8):
            for c in range(-1, 8):
                if 0 <= r0 + r < n and 0 <= c0 + c < n:
                    ring = max(abs(r - 3), abs(c - 3))
                    base[r0 + r][c0 + c] = ring in (0, 1, 3)
    finder(0, 0), finder(0, n - 7), finder(n - 7, 0)
    for r in ALIGN[version]:
        for c in ALIGN[version]:
            if base[r][c] is None:  # pula os que caem sobre os cantos
                for i in range(-2, 3):
                    for j in range(-2, 3):
                        base[r + i][c + j] = max(abs(i), abs(j)) != 1
    for i in range(8, n - 8):
        base[6][i] = base[i][6] = i % 2 == 0
    base[n - 8][8] = True

    # posições do formato (duas cópias) e da versão
    fmt = [[(8, c) for c in (0, 1, 2, 3, 4, 5, 7, 8)] + [(r, 8) for r in (7, 5, 4, 3, 2, 1, 0)],
           [(n - 1 - i, 8) for i in range(7)] + [(8, n - 8 + i) for i in range(8)]]
    for copy in fmt:
        for r, c in copy:
            base[r][c] = False
    if version >= 7:
        info = _bch(version, 0x1F25, 12)
        for i in range(18):
            bit = bool(info >> i & 1)
            base[i // 3][n - 11 + i % 3] = base[n - 11 + i % 3][i // 3] = bit

    bits = iter("".join(format(w, "08b") for w in words))
    free = []
    col, up = n - 1, True
    while col > 0:
        if col == 6:
            col -= 1
        for r in (range(n - 1, -1, -1) if up else range(n)):
            for c in (col, col - 1):
                if base[r][c] is None:
                    free.append((r, c, next(bits, "0") == "1"))
        col, up = col - 2, not up

    best = None
    for k, mask in enumerate(MASKS):
        m = [row[:] for row in base]
        for r, c, v in free:
            m[r][c] = v ^ mask(r, c)
        info = _bch(k, 0x537, 10) ^ 0x5412  # nível M = 00
        for copy in fmt:
            for i, (r, c) in enumerate(copy):
                m[r][c] = bool(info >> 14 - i & 1)
        score = _penalty(m)
        if best is None or score < best[0]:
            best = score, m
    return best[1]


def to_rgb(matrix, size=300, border=4):
    """Matriz -> (lado em pixels, bytes RGB). Sempre preto no branco, para qualquer câmera ler."""
    n = len(matrix) + 2 * border
    scale = max(1, size // n)
    white = b"\xff" * 3 * scale
    rows = [white * n] * border
    for row in matrix:
        rows.append(white * border + b"".join(b"\0" * 3 * scale if v else white for v in row) + white * border)
    rows += [white * n] * border
    return n * scale, b"".join(r * scale for r in rows)

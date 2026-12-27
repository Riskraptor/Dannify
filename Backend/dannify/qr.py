"""QR codes, drawn here as SVG: the code for adding a device to one's
devices (devices.py), shown without the code ever going to a third party's
QR service. A copy of the owner's control site's control/qr.py.

A plain implementation of ISO/IEC 18004 (Model 2) in byte mode, versions 1
to 15, error correction M (15 % of the code can be damaged and it still
reads), with the mask chosen by the standard's penalty rules.
"""

from __future__ import annotations

from collections import deque
from typing import Optional

# Error correction level M only: codewords per block and blocks, versions 1..15.
_ECC_PER_BLOCK = (0, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26, 30, 22, 22, 24, 24)
_BLOCKS = (0, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5, 5, 8, 9, 9, 10)
_FORMAT_M = 0  # the two format bits of level M
MAX_VERSION = 15


def _raw_modules(version: int) -> int:
    """Modules left for data and error correction in a code of *version*."""

    result = (16 * version + 128) * version + 64
    if version >= 2:
        align = version // 7 + 2
        result -= (25 * align - 10) * align - 55
        if version >= 7:
            result -= 36
    return result


def _data_codewords(version: int) -> int:
    return _raw_modules(version) // 8 - _ECC_PER_BLOCK[version] * _BLOCKS[version]


def _gf_mul(x: int, y: int) -> int:
    z = 0
    for i in reversed(range(8)):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z


def _rs_divisor(degree: int) -> list[int]:
    result = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(degree):
            result[j] = _gf_mul(result[j], root)
            if j + 1 < degree:
                result[j] ^= result[j + 1]
        root = _gf_mul(root, 0x02)
    return result


def _rs_remainder(data: list[int], divisor: list[int]) -> list[int]:
    result = [0] * len(divisor)
    for byte in data:
        factor = byte ^ result.pop(0)
        result.append(0)
        for i, coef in enumerate(divisor):
            result[i] ^= _gf_mul(coef, factor)
    return result


def _alignment_positions(version: int) -> list[int]:
    if version == 1:
        return []
    count = version // 7 + 2
    step = (version * 8 + count * 3 + 5) // (count * 4 - 4) * 2
    size = version * 4 + 17
    return list(reversed([size - 7 - i * step for i in range(count - 1)] + [6]))


_MASKS = (
    lambda x, y: (x + y) % 2,
    lambda x, y: y % 2,
    lambda x, y: x % 3,
    lambda x, y: (x + y) % 3,
    lambda x, y: (x // 3 + y // 2) % 2,
    lambda x, y: x * y % 2 + x * y % 3,
    lambda x, y: (x * y % 2 + x * y % 3) % 2,
    lambda x, y: ((x + y) % 2 + x * y % 3) % 2,
)


class _Code:
    def __init__(self, version: int) -> None:
        self.version = version
        self.size = version * 4 + 17
        self.dark = [[False] * self.size for _ in range(self.size)]
        self.fixed = [[False] * self.size for _ in range(self.size)]

    def put(self, x: int, y: int, dark: bool) -> None:
        self.dark[y][x] = dark
        self.fixed[y][x] = True

    # --- The patterns every code has ------------------------------------------

    def functions(self) -> None:
        size = self.size
        for i in range(size):
            self.put(6, i, i % 2 == 0)
            self.put(i, 6, i % 2 == 0)
        for x, y in ((3, 3), (size - 4, 3), (3, size - 4)):
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    xx, yy = x + dx, y + dy
                    if 0 <= xx < size and 0 <= yy < size:
                        self.put(xx, yy, max(abs(dx), abs(dy)) not in (2, 4))
        positions = _alignment_positions(self.version)
        last = len(positions) - 1
        for i, x in enumerate(positions):
            for j, y in enumerate(positions):
                if (i, j) in ((0, 0), (0, last), (last, 0)):
                    continue
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        self.put(x + dx, y + dy, max(abs(dx), abs(dy)) != 1)
        self.format_bits(0)
        self.version_bits()

    def format_bits(self, mask: int) -> None:
        data = _FORMAT_M << 3 | mask
        rem = data
        for _ in range(10):
            rem = (rem << 1) ^ ((rem >> 9) * 0x537)
        bits = (data << 10 | rem) ^ 0x5412
        bit = lambda i: (bits >> i) & 1 != 0  # noqa: E731
        size = self.size
        for i in range(0, 6):
            self.put(8, i, bit(i))
        self.put(8, 7, bit(6))
        self.put(8, 8, bit(7))
        self.put(7, 8, bit(8))
        for i in range(9, 15):
            self.put(14 - i, 8, bit(i))
        for i in range(0, 8):
            self.put(size - 1 - i, 8, bit(i))
        for i in range(8, 15):
            self.put(8, size - 15 + i, bit(i))
        self.put(8, size - 8, True)

    def version_bits(self) -> None:
        if self.version < 7:
            return
        rem = self.version
        for _ in range(12):
            rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
        bits = self.version << 12 | rem
        for i in range(18):
            dark = (bits >> i) & 1 != 0
            a, b = self.size - 11 + i % 3, i // 3
            self.put(a, b, dark)
            self.put(b, a, dark)

    # --- The data ---------------------------------------------------------------

    def codewords(self, data: list[int]) -> None:
        i = 0
        size = self.size
        right = size - 1
        while right >= 1:
            if right == 6:
                right = 5
            for vert in range(size):
                for j in range(2):
                    x = right - j
                    upward = (right + 1) & 2 == 0
                    y = size - 1 - vert if upward else vert
                    if not self.fixed[y][x] and i < len(data) * 8:
                        self.dark[y][x] = (data[i >> 3] >> (7 - (i & 7))) & 1 != 0
                        i += 1
            right -= 2

    def apply_mask(self, mask: int) -> None:
        test = _MASKS[mask]
        for y in range(self.size):
            for x in range(self.size):
                if not self.fixed[y][x] and test(x, y) == 0:
                    self.dark[y][x] = not self.dark[y][x]

    # --- The penalty that picks the mask ---------------------------------------

    def _history_add(self, run: int, history: deque) -> None:
        if history[0] == 0:
            run += self.size
        history.appendleft(run)

    def _finder_like(self, history: deque) -> int:
        n = history[1]
        core = n > 0 and history[2] == history[4] == history[5] == n and history[3] == n * 3
        return (1 if core and history[0] >= n * 4 and history[6] >= n else 0) + \
               (1 if core and history[6] >= n * 4 and history[0] >= n else 0)

    def _line_penalty(self, line: list[bool]) -> int:
        result = 0
        color = False
        run = 0
        history: deque = deque([0] * 7, 7)
        for cell in line:
            if cell == color:
                run += 1
                if run == 5:
                    result += 3
                elif run > 5:
                    result += 1
            else:
                self._history_add(run, history)
                if not color:
                    result += self._finder_like(history) * 40
                color = cell
                run = 1
        if color:
            self._history_add(run, history)
            run = 0
        run += self.size
        self._history_add(run, history)
        return result + self._finder_like(history) * 40

    def penalty(self) -> int:
        size = self.size
        dark = self.dark
        result = sum(self._line_penalty(row) for row in dark)
        result += sum(self._line_penalty([dark[y][x] for y in range(size)]) for x in range(size))
        for y in range(size - 1):
            for x in range(size - 1):
                if dark[y][x] == dark[y][x + 1] == dark[y + 1][x] == dark[y + 1][x + 1]:
                    result += 3
        black = sum(sum(row) for row in dark)
        total = size * size
        k = (abs(black * 20 - total * 10) + total - 1) // total - 1
        return result + k * 10


def _with_error_correction(data: list[int], version: int) -> list[int]:
    blocks_count = _BLOCKS[version]
    ecc_len = _ECC_PER_BLOCK[version]
    raw = _raw_modules(version) // 8
    short_count = blocks_count - raw % blocks_count
    short_len = raw // blocks_count
    divisor = _rs_divisor(ecc_len)
    blocks = []
    k = 0
    for i in range(blocks_count):
        part = data[k:k + short_len - ecc_len + (0 if i < short_count else 1)]
        k += len(part)
        ecc = _rs_remainder(part, divisor)
        if i < short_count:
            part = part + [0]
        blocks.append(part + ecc)
    out = []
    for i in range(len(blocks[0])):
        for j, block in enumerate(blocks):
            if i != short_len - ecc_len or j >= short_count:
                out.append(block[i])
    return out


def matrix(text: str, *, version: Optional[int] = None, mask: Optional[int] = None) -> list[list[bool]]:
    """The modules of a QR code for *text* (True is dark), without the
    quiet zone. ValueError when it is too long."""

    payload = text.encode('utf-8')
    chosen = None
    for v in range(version or 1, (version or MAX_VERSION) + 1):
        count_bits = 8 if v <= 9 else 16
        if 4 + count_bits + 8 * len(payload) <= _data_codewords(v) * 8 and len(payload) < (1 << count_bits):
            chosen = v
            break
    if chosen is None:
        raise ValueError('too long for a QR code here')
    count_bits = 8 if chosen <= 9 else 16
    bits: list[int] = []

    def push(value: int, length: int) -> None:
        bits.extend((value >> i) & 1 for i in reversed(range(length)))

    push(0b0100, 4)
    push(len(payload), count_bits)
    for byte in payload:
        push(byte, 8)
    capacity = _data_codewords(chosen) * 8
    push(0, min(4, capacity - len(bits)))
    push(0, -len(bits) % 8)
    pad = 0xEC
    while len(bits) < capacity:
        push(pad, 8)
        pad ^= 0xEC ^ 0x11
    data = [int(''.join(map(str, bits[i:i + 8])), 2) for i in range(0, len(bits), 8)]

    code = _Code(chosen)
    code.functions()
    code.codewords(_with_error_correction(data, chosen))
    if mask is None:
        best, best_score = 0, None
        for m in range(8):
            code.apply_mask(m)
            code.format_bits(m)
            score = code.penalty()
            if best_score is None or score < best_score:
                best, best_score = m, score
            code.apply_mask(m)  # undo
        mask = best
    code.apply_mask(mask)
    code.format_bits(mask)
    return code.dark


def svg(text: str, *, label: str = 'QR code', border: int = 4) -> str:
    """An SVG of the code, dark on white, one path, crisp at any size."""

    modules = matrix(text)
    size = len(modules) + border * 2
    parts = []
    for y, row in enumerate(modules):
        x = 0
        while x < len(row):
            if row[x]:
                start = x
                while x < len(row) and row[x]:
                    x += 1
                parts.append(f'M{start + border} {y + border}h{x - start}v1h-{x - start}z')
            else:
                x += 1
    from html import escape

    return (
        f'<svg class="qr" xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size} {size}" role="img" '
        f'aria-label="{escape(label, quote=True)}" shape-rendering="crispEdges">'
        f'<rect width="{size}" height="{size}" fill="#ffffff"/>'
        f'<path fill="#05130b" d="{"".join(parts)}"/></svg>'
    )

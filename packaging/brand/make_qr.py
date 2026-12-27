"""The "scan to get Dannify for Android" QR code, drawn once.

It points at the page that hands a phone the newest APK
(docs/android/index.html, served at riskraptor.github.io/Dannify/android/):
a release's APK has its version in its name, so the page finds it, and the
code never goes stale. The address never changes, so neither does the
picture: this writes it as an SVG for the app and the page, and there is no
QR library in the app.

    python packaging/brand/make_qr.py

The encoder is QR Code Model 2, byte mode, the standard's own steps
(Reed-Solomon over GF(256), the eight masks scored, the lowest kept), checked
against a known encoder when it was written. Error correction is High: the
Dannify mark sits in the middle, over modules the code can do without.
"""

from __future__ import annotations

import pathlib

ROOT = pathlib.Path(__file__).resolve().parents[2]
URL = 'https://riskraptor.github.io/Dannify/android/'

# Error correction codewords per block, and blocks, for versions 1 to 10
# (index 0 unused), by level.
ECC_PER_BLOCK = {
    'L': (-1, 7, 10, 15, 20, 26, 18, 20, 24, 30, 18),
    'M': (-1, 10, 16, 26, 18, 24, 16, 18, 22, 22, 26),
    'Q': (-1, 13, 22, 18, 26, 18, 24, 18, 22, 20, 24),
    'H': (-1, 17, 28, 22, 16, 22, 28, 26, 26, 24, 28),
}
BLOCKS = {
    'L': (-1, 1, 1, 1, 1, 1, 2, 2, 2, 2, 4),
    'M': (-1, 1, 1, 1, 2, 2, 4, 4, 4, 5, 5),
    'Q': (-1, 1, 1, 2, 2, 4, 4, 6, 6, 8, 8),
    'H': (-1, 1, 1, 2, 4, 4, 4, 5, 6, 8, 8),
}
FORMAT_LEVEL = {'L': 1, 'M': 0, 'Q': 3, 'H': 2}


def _bit(x, i):
    return (x >> i) & 1 != 0


# --- Reed-Solomon over GF(2^8), polynomial 0x11D ------------------------------

def _mul(x, y):
    z = 0
    for i in reversed(range(8)):
        z = (z << 1) ^ ((z >> 7) * 0x11D)
        z ^= ((y >> i) & 1) * x
    return z


def _divisor(degree):
    result = [0] * (degree - 1) + [1]
    root = 1
    for _ in range(degree):
        for j in range(degree):
            result[j] = _mul(result[j], root)
            if j + 1 < degree:
                result[j] ^= result[j + 1]
        root = _mul(root, 0x02)
    return result


def _remainder(data, divisor):
    result = [0] * len(divisor)
    for b in data:
        factor = b ^ result.pop(0)
        result.append(0)
        for i, coef in enumerate(divisor):
            result[i] ^= _mul(coef, factor)
    return result


# --- Sizes -------------------------------------------------------------------------

def _raw_modules(ver):
    result = (16 * ver + 128) * ver + 64
    if ver >= 2:
        n = ver // 7 + 2
        result -= (25 * n - 10) * n - 55
        if ver >= 7:
            result -= 36
    return result


def _data_codewords(ver, level):
    return _raw_modules(ver) // 8 - ECC_PER_BLOCK[level][ver] * BLOCKS[level][ver]


def _alignment(ver):
    if ver == 1:
        return []
    n = ver // 7 + 2
    step = (ver * 8 + n * 3 + 5) // (n * 4 - 4) * 2
    size = ver * 4 + 17
    return list(reversed([size - 7 - i * step for i in range(n - 1)] + [6]))


# --- The code -----------------------------------------------------------------------

class QR:
    def __init__(self, text: str, level: str = 'H', mask: int | None = None, version: int | None = None):
        data = text.encode('utf-8')
        self.level = level
        for ver in range(1, 11):
            if version and ver != version:
                continue
            if 4 + (8 if ver < 10 else 16) + len(data) * 8 <= _data_codewords(ver, level) * 8:
                break
        else:
            raise ValueError('too long for versions 1 to 10')
        self.version = ver
        self.size = ver * 4 + 17
        codewords = self._codewords(data)
        self.modules = [[False] * self.size for _ in range(self.size)]
        self.is_function = [[False] * self.size for _ in range(self.size)]
        self._function_patterns()
        self._place(codewords)
        if mask is None:
            best = None
            for m in range(8):
                self._mask(m)
                self._format(m)
                score = self._penalty()
                if best is None or score < best[0]:
                    best = (score, m)
                self._mask(m)
            mask = best[1]
        self.mask = mask
        self._mask(mask)
        self._format(mask)

    # The data: mode, length, bytes, end, padding; then error correction,
    # blocks interleaved.
    def _codewords(self, data):
        ver, level = self.version, self.level
        bits = [0, 1, 0, 0]
        count_bits = 8 if ver < 10 else 16
        bits += [_bit(len(data), i) for i in reversed(range(count_bits))]
        for b in data:
            bits += [_bit(b, i) for i in reversed(range(8))]
        capacity = _data_codewords(ver, level) * 8
        bits += [0] * min(4, capacity - len(bits))
        bits += [0] * (-len(bits) % 8)
        pad = 0xEC
        while len(bits) < capacity:
            bits += [_bit(pad, i) for i in reversed(range(8))]
            pad ^= 0xEC ^ 0x11
        words = [sum(int(b) << (7 - i) for i, b in enumerate(bits[k:k + 8])) for k in range(0, len(bits), 8)]

        blocks_n = BLOCKS[level][ver]
        ecc_len = ECC_PER_BLOCK[level][ver]
        raw = _raw_modules(ver) // 8
        short_n = blocks_n - raw % blocks_n
        short_len = raw // blocks_n
        divisor = _divisor(ecc_len)
        blocks, k = [], 0
        for i in range(blocks_n):
            take = short_len - ecc_len + (0 if i < short_n else 1)
            dat = words[k:k + take]
            k += take
            ecc = _remainder(dat, divisor)
            if i < short_n:
                dat = dat + [0]
            blocks.append(dat + ecc)
        out = []
        for i in range(len(blocks[0])):
            for j, block in enumerate(blocks):
                if i != short_len - ecc_len or j >= short_n:
                    out.append(block[i])
        return out

    def _set(self, x, y, dark):
        self.modules[y][x] = dark
        self.is_function[y][x] = True

    def _function_patterns(self):
        size = self.size
        for i in range(size):
            self._set(6, i, i % 2 == 0)
            self._set(i, 6, i % 2 == 0)
        for cx, cy in ((3, 3), (size - 4, 3), (3, size - 4)):
            for dy in range(-4, 5):
                for dx in range(-4, 5):
                    x, y = cx + dx, cy + dy
                    if 0 <= x < size and 0 <= y < size:
                        self._set(x, y, max(abs(dx), abs(dy)) not in (2, 4))
        pos = _alignment(self.version)
        n = len(pos)
        for i in range(n):
            for j in range(n):
                if (i, j) in ((0, 0), (0, n - 1), (n - 1, 0)):
                    continue
                for dy in range(-2, 3):
                    for dx in range(-2, 3):
                        self._set(pos[i] + dx, pos[j] + dy, max(abs(dx), abs(dy)) != 1)
        self._format(0)
        if self.version >= 7:
            rem = self.version
            for _ in range(12):
                rem = (rem << 1) ^ ((rem >> 11) * 0x1F25)
            bits = self.version << 12 | rem
            for i in range(18):
                bit = _bit(bits, i)
                a, b = size - 11 + i % 3, i // 3
                self._set(a, b, bit)
                self._set(b, a, bit)

    def _format(self, mask):
        size = self.size
        data = FORMAT_LEVEL[self.level] << 3 | mask
        rem = data
        for _ in range(10):
            rem = (rem << 1) ^ ((rem >> 9) * 0x537)
        bits = (data << 10 | rem) ^ 0x5412
        for i in range(6):
            self._set(8, i, _bit(bits, i))
        self._set(8, 7, _bit(bits, 6))
        self._set(8, 8, _bit(bits, 7))
        self._set(7, 8, _bit(bits, 8))
        for i in range(9, 15):
            self._set(14 - i, 8, _bit(bits, i))
        for i in range(8):
            self._set(size - 1 - i, 8, _bit(bits, i))
        for i in range(8, 15):
            self._set(8, size - 15 + i, _bit(bits, i))
        self._set(8, size - 8, True)

    def _place(self, codewords):
        size, i = self.size, 0
        total = len(codewords) * 8
        right = size - 1
        while right >= 1:
            if right == 6:
                right = 5
            for vert in range(size):
                for j in range(2):
                    x = right - j
                    upward = ((right + 1) & 2) == 0
                    y = size - 1 - vert if upward else vert
                    if not self.is_function[y][x] and i < total:
                        self.modules[y][x] = _bit(codewords[i >> 3], 7 - (i & 7))
                        i += 1
            right -= 2

    MASKS = (
        lambda x, y: (x + y) % 2 == 0,
        lambda x, y: y % 2 == 0,
        lambda x, y: x % 3 == 0,
        lambda x, y: (x + y) % 3 == 0,
        lambda x, y: (x // 3 + y // 2) % 2 == 0,
        lambda x, y: x * y % 2 + x * y % 3 == 0,
        lambda x, y: (x * y % 2 + x * y % 3) % 2 == 0,
        lambda x, y: ((x + y) % 2 + x * y % 3) % 2 == 0,
    )

    def _mask(self, m):
        test = self.MASKS[m]
        for y in range(self.size):
            for x in range(self.size):
                if not self.is_function[y][x] and test(x, y):
                    self.modules[y][x] = not self.modules[y][x]

    def _penalty(self):
        size, grid = self.size, self.modules
        score = 0
        lines = [row[:] for row in grid] + [[grid[y][x] for y in range(size)] for x in range(size)]
        finder = ([True, False, True, True, True, False, True, False, False, False, False],
                  [False, False, False, False, True, False, True, True, True, False, True])
        for line in lines:
            run, colour = 0, None
            for v in line:
                if v == colour:
                    run += 1
                else:
                    if run >= 5:
                        score += run - 2
                    run, colour = 1, v
            if run >= 5:
                score += run - 2
            for k in range(size - 10):
                if line[k:k + 11] in finder:
                    score += 40
        for y in range(size - 1):
            for x in range(size - 1):
                c = grid[y][x]
                if c == grid[y][x + 1] == grid[y + 1][x] == grid[y + 1][x + 1]:
                    score += 3
        dark = sum(v for row in grid for v in row)
        total = size * size
        score += ((abs(dark * 20 - total * 10) + total - 1) // total - 1) * 10
        return score


# --- The picture -------------------------------------------------------------------

def svg(qr: QR, ink='#0A1410', paper='#FFFFFF', mark=True, quiet=3) -> str:
    """Round dots, eyes as rounded squares, the Dannify mark in the middle
    (over a clear patch the error correction covers), on a white card."""
    n = qr.size
    side = n + 2 * quiet
    hole = 9 if mark else 0  # modules cleared in the middle for the mark
    lo, hi = (n - hole) // 2, (n + hole) // 2

    def in_eye(x, y):
        return (x < 8 and y < 8) or (x >= n - 8 and y < 8) or (x < 8 and y >= n - 8)

    dots = []
    for y in range(n):
        for x in range(n):
            if not qr.modules[y][x] or in_eye(x, y):
                continue
            if mark and lo <= x < hi and lo <= y < hi:
                continue
            # A dot: a line of no length with round ends.
            dots.append(f'M{x + quiet + 0.5:g} {y + quiet + 0.5:g}h0')
    eyes = ''
    for ex, ey in ((0, 0), (n - 7, 0), (0, n - 7)):
        x, y = ex + quiet, ey + quiet
        eyes += (f'<rect x="{x + 0.5}" y="{y + 0.5}" width="6" height="6" rx="1.8" fill="none" stroke="{ink}" stroke-width="1"/>'
                 f'<rect x="{x + 2}" y="{y + 2}" width="3" height="3" rx="0.9" fill="{ink}"/>')
    body = (f'<rect width="{side}" height="{side}" rx="{side * 0.06:.2f}" fill="{paper}"/>'
            f'<path fill="none" stroke="{ink}" stroke-width="0.84" stroke-linecap="round" d="{"".join(dots)}"/>{eyes}')
    if mark:
        icon = (ROOT / 'frontend/src/assets/dannify-small.svg').read_text(encoding='utf-8')
        inner = icon[icon.index('>') + 1:icon.rindex('</svg>')]
        view = icon[icon.index('viewBox="') + 9:].split('"')[0]
        vs = float(view.split()[2])
        size = hole - 1.2
        at = quiet + (n - size) / 2
        body += f'<g transform="translate({at:g},{at:g}) scale({size / vs:.5f})">{inner}</g>'
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {side} {side}" role="img" '
            f'aria-label="{URL}">{body}</svg>\n')


def write_all():
    qr = QR(URL, 'H')
    picture = svg(qr)
    for rel in ('frontend/src/assets/get-android-qr.svg', 'docs/android/qr.svg'):
        path = ROOT / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(picture, encoding='utf-8', newline='\n')
        print(f'  {rel}  (version {qr.version}, mask {qr.mask})')


if __name__ == '__main__':
    write_all()

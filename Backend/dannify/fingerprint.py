"""A song's fingerprint, in the shape Shazam's own apps send it (recognize.py).

What goes to the lookup is never the sound. It is a short list of the
loudest points of its spectrum: when each happened and at what pitch,
packed into a small binary record. The recording itself stays here.

How the points are found, from the format's public descriptions (the
reverse engineering published by the SongRec project, and the write-up of
the MIT-licensed songprint library, which describes the same format). This
module is Dannify's own code, written from those descriptions:

* 16 kHz mono 16-bit samples. Every 128 samples (8 ms), the last 2048 are
  shaped by a Hann window and taken through a Fourier transform; each bin's
  power, divided by 2^17, is one column of the spectrogram.
* Spreading: each column is maxed across two bins above, then pushed back
  into the columns 1, 3 and 6 before it, so every column holds the
  loudest of its neighbourhood a little ahead in time.
* A point is a bin of the column 46 back that is above 1/64, at least the
  spread around it three columns earlier, louder than eight bins either
  side of it there, and louder than the same pitch in the columns around
  it (from 91 back to 7 back, a step of 7). Its pitch is refined to 1/64
  of a bin from the shape of the peak (a parabola through the log powers)
  and its loudness kept as ``ln(power) * 1477.3 + 6144``.
* Only points between 250 and 5500 Hz count, in four bands: 250-520,
  520-1450, 1450-3500 and 3500-5500 Hz.

The record (all numbers little-endian): a 48-byte header (``0xcafe2580``,
a CRC-32 of everything after its first 8 bytes, the size after the header,
``0x94119c00``, the sample rate's id shifted left 27, the sample count plus
0.24 s of samples, and a fixed ``(15 << 19) + 0x40000``), then
``0x40000000`` and the size again, then each band that has points:
``0x60030040 + band``, its length, and its points padded to four bytes.
A point is the columns since the band's last point in one byte (with
``0xFF`` and the full column number first when it is 255 or more), the
loudness in two bytes and the pitch in two.

Pure Python, nothing to install: the transform below is written for
CPython's lists and complex numbers, about a millisecond and a half for
each column, so a second of sound is a fifth of a second's work on a
computer and keeps pace with the microphone on a phone (the window sends
the sound as it comes, routes/recognize.py).
"""

from __future__ import annotations

import base64
import cmath
import math
import struct
import sys
import zlib
from array import array
from itertools import repeat
from operator import mul
from typing import Iterable, NamedTuple, Sequence

SAMPLE_RATE = 16000
WINDOW = 2048
HOP = 128
# Columns kept: what the four bands and their neighbours need (5500 Hz is
# bin 704; the checks around a point reach eight bins further, the spread
# two more). The rest of the spectrum is never looked at.
KEEP = 720
RING = 256
# The sample rate's id in the header: 1 for 8 kHz, 2 for 11.025, 3 for 16.
SAMPLE_RATE_ID = 3

MAGIC = 0xCAFE2580
MAGIC_2 = 0x94119C00
CONTENT = 0x40000000
BAND_TAG = 0x60030040
FIXED = (15 << 19) + 0x40000
HEADER = 48
DATA_URI = 'data:audio/vnd.shazam.sig;base64,'

# Hz per 1/64 of a bin.
_HZ = SAMPLE_RATE / 2 / 1024 / 64
_BANDS = ((250, 520), (520, 1450), (1450, 3500), (3500, 5500))
# The candidate bins: a point's refined pitch is within half a bin of its
# bin, so these are all that can land in a band.
_LOW = int(_BANDS[0][0] / _HZ / 64)
_HIGH = int(_BANDS[-1][1] / _HZ / 64) + 1
_FLOOR = 1 / 64
_TINY = 1e-10
_NEIGHBOURS = (-10, -7, -4, -3, 1, 2, 5, 8)
# Columns back from the newest, around the point (46 back) at the same pitch.
_AROUND = (53, 45, *range(91, 55, -7), *range(42, 6, -7))


class Peak(NamedTuple):
    frame: int  # columns since the start (8 ms each)
    magnitude: int  # ln(power) * 1477.3 + 6144
    bin: int  # pitch, in 1/64 of a bin of 7.8125 Hz


# --- The transform ---------------------------------------------------------------

_cadd = complex.__add__
_csub = complex.__sub__
_cmul = complex.__mul__
_HALF = WINDOW // 2
_TWIDDLE = {}
_size = 16
while _size <= _HALF:
    _TWIDDLE[_size] = [cmath.exp(-2j * math.pi * k / _size) for k in range(_size // 2)]
    _size *= 2
_W1 = cmath.exp(-2j * math.pi / 8)
_W3 = cmath.exp(-6j * math.pi / 8)
# Splitting the half-length transform of a real signal into its spectrum:
# -1j times the full length's roots, for the bins kept (the 1/2 both halves
# carry is taken out with the power, as a quarter).
_SPLIT = [cmath.exp(-2j * math.pi * k / WINDOW) * -1j for k in range(KEEP)]
_QUARTER = 0.25 / (1 << 17)
_HANN = [0.5 * (1 - math.cos(2 * math.pi * i / (WINDOW - 1))) for i in range(WINDOW)]
_HANN_EVEN = _HANN[0::2]
_HANN_ODD = _HANN[1::2]


def _fft(x: list) -> list:
    """The discrete Fourier transform of *x*, complex numbers, a power of two
    long (8 or more). Halves until eight, which is written out."""

    n = len(x)
    if n == 8:
        x0, x1, x2, x3, x4, x5, x6, x7 = x
        a, b, c, d = x0 + x4, x0 - x4, x2 + x6, (x2 - x6) * -1j
        e0, e1, e2, e3 = a + c, b + d, a - c, b - d
        a, b, c, d = x1 + x5, x1 - x5, x3 + x7, (x3 - x7) * -1j
        o0, o1, o2, o3 = a + c, (b + d) * _W1, (a - c) * -1j, (b - d) * _W3
        return [e0 + o0, e1 + o1, e2 + o2, e3 + o3, e0 - o0, e1 - o1, e2 - o2, e3 - o3]
    even = _fft(x[0::2])
    turned = list(map(_cmul, _TWIDDLE[n], _fft(x[1::2])))
    return list(map(_cadd, even, turned)) + list(map(_csub, even, turned))


def power_spectrum(samples: Sequence[float]) -> list[float]:
    """The first KEEP bins' power (divided by 2^17, at least 1e-10) of
    WINDOW samples under the Hann window. The samples go in as the real and
    imaginary halves of a transform half as long, which is then split."""

    packed = list(map(complex, map(mul, samples[0::2], _HANN_EVEN), map(mul, samples[1::2], _HANN_ODD)))
    z = _fft(packed)
    mirror = list(map(complex.conjugate, [z[0]] + z[:-KEEP:-1]))
    head = z[:KEEP]
    # X[k] = (Z[k] + Z*[-k]) / 2 - j w^k (Z[k] - Z*[-k]) / 2
    both = map(_cadd, map(_cadd, head, mirror), map(_cmul, _SPLIT, map(_csub, head, mirror)))
    return list(map(max, [m * m * _QUARTER for m in map(abs, both)], repeat(_TINY)))


# --- Finding the points ----------------------------------------------------------


class SignatureBuilder:
    """Sound in, a fingerprint out, as the sound comes: feed() any number of
    times, signature() whenever. Not shared between threads (recognize.py
    holds one per listening, behind a lock)."""

    def __init__(self) -> None:
        self.samples = 0  # taken into columns
        self.frames = 0
        self.peaks: tuple[list[Peak], ...] = ([], [], [], [])
        self._waiting: list[float] = []
        self._last = [0.0] * WINDOW
        self._power = [[0.0] * KEEP for _ in range(RING)]
        self._spread = [[0.0] * KEEP for _ in range(RING)]

    @property
    def seconds(self) -> float:
        return self.samples / SAMPLE_RATE

    @property
    def peak_count(self) -> int:
        return sum(len(band) for band in self.peaks)

    def feed_pcm(self, data: bytes) -> None:
        """16-bit little-endian mono samples; an odd last byte is left out."""

        samples = array('h')
        samples.frombytes(data[: len(data) // 2 * 2])
        if sys.byteorder == 'big':
            samples.byteswap()
        self.feed(samples)

    def feed(self, samples: Iterable[float]) -> None:
        waiting = self._waiting
        waiting.extend(samples)
        at = 0
        while len(waiting) - at >= HOP:
            self._last = self._last[HOP:] + waiting[at:at + HOP]
            at += HOP
            self._column()
        del waiting[:at]

    def _column(self) -> None:
        here = self.frames % RING
        power = power_spectrum(self._last)
        self._power[here] = power
        # Across pitch: each bin the loudest of itself and the two above.
        spread = list(map(max, power, power[1:], power[2:])) + power[-2:]
        # Back in time: into the columns 1, 3 and 6 before this one, each
        # taking the loudest of what it had and the one after it.
        rows = self._spread
        later = spread
        for back in (1, 3, 6):
            at = (here - back) % RING
            later = rows[at] = list(map(max, rows[at], later))
        rows[here] = spread
        self.frames += 1
        self.samples += HOP
        if self.frames >= 46:
            self._points()

    def _points(self) -> None:
        n = self.frames
        power = self._power[(n - 46) % RING]
        rows = self._spread
        before = rows[(n - 49) % RING]
        around = [rows[(n - back) % RING] for back in _AROUND]
        frame = n - 46
        # Above the floor and at least the spread around it: few pass.
        for b, (here, spread) in enumerate(zip(power[_LOW:_HIGH], before[_LOW - 1:_HIGH - 1]), _LOW):
            if here < _FLOOR or here < spread:
                continue
            loudest = max(before[b + d] for d in _NEIGHBOURS)
            if here <= loudest:
                continue
            if here <= max(row[b - 1] for row in around):
                continue
            self._keep(frame, b, here, power[b - 1], power[b + 1])

    def _keep(self, frame: int, b: int, here: float, below: float, above: float) -> None:
        def level(p: float) -> float:
            return math.log(max(_FLOOR, p)) * 1477.3 + 6144

        mag, low, high = level(here), level(below), level(above)
        curve = mag * 2 - low - high
        shift = (high - low) * 32 / curve if curve else 0.0
        fine = int(b * 64 + shift)
        hz = fine * _HZ
        for band, (start, end) in enumerate(_BANDS):
            if start <= hz < end or (band == 3 and hz == end):
                self.peaks[band].append(Peak(frame, min(65535, max(0, int(mag))), min(65535, max(0, fine))))
                return

    def signature(self) -> bytes:
        return encode(self.peaks, self.samples)


# --- The record ------------------------------------------------------------------


def encode(peaks: Sequence[Sequence[Peak]], samples: int) -> bytes:
    """The binary record for these points (one list per band) and this many
    samples, its CRC-32 filled in."""

    content = bytearray()
    for band, points in enumerate(peaks):
        if not points:
            continue
        body = bytearray()
        last = 0
        for p in sorted(points, key=lambda p: p.frame):
            if p.frame - last >= 255:
                body += b'\xff' + struct.pack('<I', p.frame)
                last = p.frame
            body += struct.pack('<BHH', p.frame - last, p.magnitude, p.bin)
            last = p.frame
        content += struct.pack('<II', BAND_TAG + band, len(body))
        content += body
        content += b'\x00' * (-len(body) % 4)
    size = len(content) + 8
    header = struct.pack(
        '<IIIIIIIIIIII',
        MAGIC, 0, size, MAGIC_2, 0, 0, 0, SAMPLE_RATE_ID << 27, 0, 0,
        samples + int(SAMPLE_RATE * 0.24), FIXED,
    )
    out = bytearray(header + struct.pack('<II', CONTENT, size) + content)
    out[4:8] = struct.pack('<I', zlib.crc32(out[8:]) & 0xFFFFFFFF)
    return bytes(out)


class BadSignature(ValueError):
    pass


def decode(data: bytes) -> dict:
    """A record back into ``{"sample_rate", "samples", "peaks"}``; raises
    BadSignature for anything that is not one (the tests read their own
    records back with it)."""

    if len(data) < HEADER + 8:
        raise BadSignature('too short')
    fields = struct.unpack_from('<IIIIIIIIIIII', data)
    magic, crc, size, magic2 = fields[:4]
    if magic != MAGIC or magic2 != MAGIC_2:
        raise BadSignature('not a signature')
    if zlib.crc32(data[8:]) & 0xFFFFFFFF != crc:
        raise BadSignature('checksum')
    if size != len(data) - HEADER or fields[11] != FIXED:
        raise BadSignature('size')
    rate_id = fields[7] >> 27
    rates = {1: 8000, 2: 11025, 3: 16000, 4: 32000, 5: 44100, 6: 48000}
    if rate_id not in rates:
        raise BadSignature('sample rate')
    rate = rates[rate_id]
    tag, inner = struct.unpack_from('<II', data, HEADER)
    if tag != CONTENT or inner != size:
        raise BadSignature('content header')
    peaks: list[list[Peak]] = [[], [], [], []]
    at = HEADER + 8
    while at < len(data):
        if at + 8 > len(data):
            raise BadSignature('band header')
        tag, length = struct.unpack_from('<II', data, at)
        band = tag - BAND_TAG
        at += 8
        if not 0 <= band < 4 or at + length > len(data):
            raise BadSignature('band')
        end = at + length
        frame = 0
        while at < end:
            if data[at] == 0xFF:
                frame = struct.unpack_from('<I', data, at + 1)[0]
                at += 5
            step, magnitude, fine = struct.unpack_from('<BHH', data, at)
            at += 5
            frame += step
            peaks[band].append(Peak(frame, magnitude, fine))
        at = end + (-length % 4)
    return {
        'sample_rate': rate,
        'samples': fields[10] - int(rate * 0.24),
        'peaks': peaks,
    }


def data_uri(signature: bytes) -> str:
    """The record as the lookup takes it."""

    return DATA_URI + base64.b64encode(signature).decode('ascii')

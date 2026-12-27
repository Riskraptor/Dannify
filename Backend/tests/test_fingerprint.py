"""The fingerprint Name that song sends (fingerprint.py): its record's shape,
header and checksum, the same record for the same sound however it arrives,
and points found where the published description of the format puts them."""

from __future__ import annotations

import cmath
import math
import random
import struct
import zlib

import pytest

from dannify import fingerprint as fp

RATE = fp.SAMPLE_RATE


def beeps(seconds: float, hz: float = 1000.0, every: float = 0.5, length: float = 0.12, level: float = 9000) -> list[int]:
    """Short tones of *hz*, one every *every* seconds, on a faint hiss."""

    rnd = random.Random(7)
    out = []
    for i in range(int(seconds * RATE)):
        t = i / RATE
        v = rnd.gauss(0, 40)
        if (t % every) < length:
            v += level * math.sin(2 * math.pi * hz * t)
        out.append(int(max(-32768, min(32767, v))))
    return out


def tune(seconds: float, seed: int = 3) -> list[int]:
    """Notes that change four times a second, with a fifth above and noise:
    enough like music to give points in every band."""

    rnd = random.Random(seed)
    notes = [330, 440, 523.25, 659.25, 783.99, 1046.5, 1568, 2093, 3135.9, 4186]
    out = []
    phase = 0.0
    for i in range(int(seconds * RATE)):
        t = i / RATE
        n = notes[(int(t * 4) * 7) % len(notes)]
        phase += 2 * math.pi * n / RATE
        v = 5000 * math.sin(phase) + 2500 * math.sin(1.5 * phase) + 1200 * math.sin(2.5 * phase) + rnd.gauss(0, 250)
        out.append(int(max(-32768, min(32767, v))))
    return out


def build(samples) -> fp.SignatureBuilder:
    b = fp.SignatureBuilder()
    b.feed(samples)
    return b


@pytest.fixture(scope='module')
def music():
    samples = tune(3.0)
    return samples, build(samples)


# --- The record ------------------------------------------------------------------


def test_header_says_what_it_is(music):
    samples, b = music
    sig = b.signature()
    fields = struct.unpack_from('<12I', sig)
    assert fields[0] == 0xCAFE2580
    assert fields[2] == len(sig) - 48  # size after the header
    assert fields[3] == 0x94119C00
    assert fields[4:7] == (0, 0, 0)
    assert fields[7] == 3 << 27  # 16 kHz
    assert fields[8:10] == (0, 0)
    assert fields[10] == b.samples + 3840  # the samples plus 0.24 s of them
    assert fields[11] == (15 << 19) + 0x40000
    assert struct.unpack_from('<II', sig, 48) == (0x40000000, len(sig) - 48)
    # Every sample went into a column (3 s is a whole number of steps).
    assert b.samples == len(samples) == 3 * RATE


def test_checksum_covers_all_after_eight_bytes(music):
    sig = music[1].signature()
    assert struct.unpack_from('<I', sig, 4)[0] == zlib.crc32(sig[8:]) & 0xFFFFFFFF
    fp.decode(sig)
    for at in (8, 48, 60, len(sig) - 1):
        bad = bytearray(sig)
        bad[at] ^= 0x01
        with pytest.raises(fp.BadSignature):
            fp.decode(bytes(bad))


def test_bands_are_tagged_sized_and_padded(music):
    sig = music[1].signature()
    at, seen = 56, []
    while at < len(sig):
        tag, length = struct.unpack_from('<II', sig, at)
        assert 0x60030040 <= tag <= 0x60030043
        seen.append(tag - 0x60030040)
        at += 8 + length + (-length % 4)
    assert at == len(sig)
    assert seen == sorted(seen) and len(set(seen)) == len(seen)


def test_reads_back_what_was_found(music):
    _, b = music
    got = fp.decode(b.signature())
    assert got['sample_rate'] == 16000
    assert got['samples'] == b.samples
    assert got['peaks'] == [sorted(p, key=lambda x: x.frame) for p in b.peaks]
    # Something in each band: the record is not empty by accident.
    assert all(len(p) > 0 for p in got['peaks'])


def test_long_gaps_are_written_with_the_escape():
    peaks = ([fp.Peak(3, 9000, 4000), fp.Peak(300, 9100, 4010), fp.Peak(301, 9200, 4020)], [], [], [])
    sig = fp.encode(peaks, 64000)
    assert b'\xff' + struct.pack('<I', 300) in sig
    assert fp.decode(sig)['peaks'][0] == list(peaks[0])


def test_silence_is_a_record_with_no_bands():
    b = build([0] * RATE)
    assert b.peak_count == 0
    sig = b.signature()
    assert len(sig) == 56
    assert fp.decode(sig)['peaks'] == [[], [], [], []]


def test_data_uri():
    assert fp.data_uri(b'\x01\x02').startswith('data:audio/vnd.shazam.sig;base64,AQI')


# --- The same sound, the same record ------------------------------------------


def test_same_sound_same_record(music):
    samples, b = music
    assert build(samples).signature() == b.signature()


def test_however_the_sound_arrives(music):
    samples, b = music
    rnd = random.Random(11)
    again = fp.SignatureBuilder()
    at = 0
    while at < len(samples):
        n = rnd.choice([1, 7, 127, 128, 129, 1000, 4096])
        again.feed(samples[at:at + n])
        at += n
    assert again.signature() == b.signature()


def test_from_bytes_as_from_numbers(music):
    samples, b = music
    pcm = struct.pack(f'<{len(samples)}h', *samples)
    again = fp.SignatureBuilder()
    again.feed_pcm(pcm[:1001])  # an odd byte: left out
    again.feed_pcm(pcm[1000:])
    assert again.signature() == b.signature()


# --- Where the points are ---------------------------------------------------------


def test_spectrum_is_the_fourier_transform():
    rnd = random.Random(5)
    x = [rnd.uniform(-20000, 20000) for _ in range(fp.WINDOW)]
    got = fp.power_spectrum(x)
    assert len(got) == fp.KEEP
    hann = [0.5 * (1 - math.cos(2 * math.pi * i / (fp.WINDOW - 1))) for i in range(fp.WINDOW)]
    for k in (0, 1, 2, 31, 128, 500, 704, fp.KEEP - 1):
        d = sum(x[n] * hann[n] * cmath.exp(-2j * math.pi * k * n / fp.WINDOW) for n in range(fp.WINDOW))
        want = max(abs(d) ** 2 / (1 << 17), 1e-10)
        assert got[k] == pytest.approx(want, rel=1e-9)


def test_beeps_are_found_at_their_pitch():
    b = build(beeps(3.0, hz=1000.0))
    near = [p for p in b.peaks[1] if abs(p.bin * fp._HZ - 1000.0) < 10]
    # One point per beep (the first beeps are already there by 46 columns).
    assert len(near) >= 4
    frames = sorted(p.frame for p in near)
    gaps = [b - a for a, b in zip(frames, frames[1:])]
    assert all(abs(g - 62.5) <= 2 for g in gaps)  # 0.5 s apart, in 8 ms columns
    # Nothing far from the beep's pitch in its band.
    assert all(abs(p.bin * fp._HZ - 1000.0) < 40 for p in b.peaks[1])


def test_a_steady_tone_has_no_points_after_it_starts():
    t = [int(8000 * math.sin(2 * math.pi * 700 * i / RATE)) for i in range(2 * RATE)]
    b = build(t)
    assert all(p.frame < 20 for band in b.peaks for p in band)


def _plain_points(samples):
    """The description, followed step by step with whole spectra and plain
    loops: what the builder's quicker way must agree with."""

    keep, ring = fp.KEEP, fp.RING
    power = [[0.0] * keep for _ in range(ring)]
    spread = [[0.0] * keep for _ in range(ring)]
    last = [0.0] * fp.WINDOW
    found = [[], [], [], []]
    n = 0
    for at in range(0, len(samples) - fp.HOP + 1, fp.HOP):
        last = last[fp.HOP:] + samples[at:at + fp.HOP]
        here = n % ring
        p = fp.power_spectrum(last)
        power[here] = p
        s = list(p)
        for i in range(keep - 2):
            s[i] = max(s[i], s[i + 1], s[i + 2])
        for pos in range(keep):
            top = s[pos]
            for back in (1, 3, 6):
                row = spread[(here - back) % ring]
                row[pos] = max(row[pos], top)
                top = row[pos]
        spread[here] = s
        n += 1
        if n < 46:
            continue
        f46 = power[(n - 46) % ring]
        s49 = spread[(n - 49) % ring]
        for b in range(10, 1015):
            if b + 8 >= keep:
                break
            if f46[b] < 1 / 64 or f46[b] < s49[b - 1]:
                continue
            if f46[b] <= max(s49[b + d] for d in (-10, -7, -4, -3, 1, 2, 5, 8)):
                continue
            others = [spread[(n - 53) % ring][b - 1], spread[(n - 45) % ring][b - 1]]
            others += [spread[(n + off) % ring][b - 1] for off in range(165, 201, 7)]
            others += [spread[(n + off) % ring][b - 1] for off in range(214, 251, 7)]
            if f46[b] <= max(others):
                continue

            def level(v):
                return math.log(max(1 / 64, v)) * 1477.3 + 6144

            mag, lo, hi = level(f46[b]), level(f46[b - 1]), level(f46[b + 1])
            curve = mag * 2 - lo - hi
            fine = int(b * 64 + ((hi - lo) * 32 / curve if curve else 0))
            hz = fine * (16000 / 2 / 1024 / 64)
            band = 0 if 250 <= hz < 520 else 1 if 520 <= hz < 1450 else 2 if 1450 <= hz < 3500 else 3 if 3500 <= hz <= 5500 else -1
            if band >= 0:
                found[band].append(fp.Peak(n - 46, int(mag), fine))
    return found


def test_agrees_with_the_description_followed_plainly():
    samples = tune(2.0, seed=9)
    assert list(map(list, build(samples).peaks)) == _plain_points(samples)

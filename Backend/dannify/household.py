"""One person's devices: the key they share, and what is sealed with it.

Device control (devices.py) lets one person's copies of Dannify see each
other, choose where music plays and move it between them, with no account and
nothing kept on a server. One person's devices form a household sharing a
random 256-bit key K, made on one of them and given to the others only by
pairing (a QR code or a 16-letter code, both carrying the same secret). Each
device keeps K wrapped as the vault keeps its own keys (vault._protect: DPAPI
on Windows, the system's secret store elsewhere), in the file ``household``
in the data folder, with this device's id in the household and the devices
it has seen.

From K, by HMAC-SHA256 with the labels written down in
docs/superpowers/plans/2026-10-28-device-control.md §2:

* Ke and Km seal what the devices say to each other: the payload XOR a
  BLAKE2b keystream (built as vault._wrap_stream is), then a BLAKE2b tag over
  the nonce and the ciphertext. ``box = base64url(nonce16 | ct | tag16)``.
* R, the route proof, is sent to the relay once per connection. The relay
  keys the route on SHA-256(R) and holds nothing that opens a box or forges
  one.

A box is dropped when its tag fails, when its id was seen in the last ten
minutes, and when it is stale: more than a minute off for a command or a
move (one sent while a line was down must never run later), more than ten
minutes for what a device says of itself. That a device is here, has left or
was removed stays true however late it is heard: those are never stale, and a
clock that is wrong on one device must not hide it from the others. Pairing
has a key of its own, Kp, from the code (PBKDF2), and a mailbox id, p, the
relay sees instead of the code.

Removing a device is remembered (``gone``), so one that was off when it was
removed is told the moment it comes back, and cannot list itself again.

Nothing here is logged: not K, R, Kp, a code or a box.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import re
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from loguru import logger

FILE_NAME = 'household'
VERSION = 1
# Codes for pairing: 16 letters with no 0/O or 1/I (80 bits), shown as
# ABCD-EFGH-JKLM-NPQR.
ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
CODE_LEN = 16
PAIR_ROUNDS = 200_000
# How far off a box's time may be (ms): a command or a move, anything else.
FRESH_MS = 60_000
KEEP_MS = 10 * 60_000
URGENT = ('cmd', 'move')
# True however late it is heard.
LASTING = ('here', 'bye', 'drop')
# Devices removed, remembered this long (and this many) to tell them so.
GONE_KEPT_DAYS = 180
GONE_KEPT = 64
# Ids of the boxes opened lately, remembered so each opens once.
IDS_KEPT = 512
# Longer than any box the relay passes on (16 KB).
MOST_BOX = 64 * 1024

_ENC, _MAC, _ROUTE = b'dannify/dev/enc', b'dannify/dev/mac', b'dannify/dev/route'
_HEX16 = re.compile(r'^[0-9a-f]{16}\Z')
_CODE = re.compile(rf'^[{ALPHABET}]{{{CODE_LEN}}}\Z')
_BOX = re.compile(r'^[A-Za-z0-9_-]+={0,2}\Z')


@dataclass
class Household:
    """This device's place in its household: the shared key, this device's
    id in it (16 hex, made when it joined, never the install id), when it
    joined, and the devices seen (d -> {name, plat, last})."""

    key: bytes = field(repr=False)
    me: str
    made: float
    seen: dict[str, dict]
    # Devices removed or left (d -> when, s): never listed again.
    gone: dict[str, float] = field(default_factory=dict)
    # Boxes opened lately (i -> when, ms): each opens once.
    ids: dict[str, int] = field(default_factory=dict, init=False, repr=False, compare=False)


# --- Kept on this device --------------------------------------------------------


def _clean_seen(value: Any) -> dict[str, dict]:
    out: dict[str, dict] = {}
    if not isinstance(value, dict):
        return out
    for d, entry in value.items():
        if not (isinstance(d, str) and _HEX16.match(d) and isinstance(entry, dict)):
            continue
        last = entry.get('last')
        out[d] = {
            'name': str(entry.get('name') or '')[:32],
            'plat': str(entry.get('plat') or '')[:12],
            'last': float(last) if isinstance(last, (int, float)) and not isinstance(last, bool) else 0.0,
        }
    return out


def _clean_gone(value: Any) -> dict[str, float]:
    if not isinstance(value, dict):
        return {}
    oldest = time.time() - GONE_KEPT_DAYS * 86400
    kept = {d: float(at) for d, at in value.items()
            if isinstance(d, str) and _HEX16.match(d) and isinstance(at, (int, float)) and not isinstance(at, bool) and at > oldest}
    return dict(sorted(kept.items(), key=lambda item: item[1])[-GONE_KEPT:])


def load(data_dir: Path) -> Optional[Household]:
    """This device's household, or None when it has none (or its file can
    no longer be opened here)."""

    path = Path(data_dir) / FILE_NAME
    try:
        stored = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        logger.info('the household file could not be read')
        return None
    try:
        from . import vault  # noqa: PLC0415

        key = vault._unprotect(base64.b64decode(str(stored['key']), validate=True))
        me, made = stored['me'], float(stored['made'])
    except Exception as exc:  # noqa: BLE001  (a key wrapped elsewhere, a damaged file)
        logger.info('the household key could not be opened here ({})', type(exc).__name__)
        return None
    if len(key) != 32 or not (isinstance(me, str) and _HEX16.match(me)):
        return None
    return Household(key=key, me=me, made=made, seen=_clean_seen(stored.get('seen')), gone=_clean_gone(stored.get('gone')))


def save(data_dir: Path, h: Household) -> None:
    """Keep *h*: the key wrapped for this device only, the rest as it is."""

    from . import vault  # noqa: PLC0415

    folder = Path(data_dir)
    folder.mkdir(parents=True, exist_ok=True)
    body = {
        'v': VERSION, 'key': base64.b64encode(vault._protect(h.key)).decode('ascii'),
        'me': h.me, 'made': h.made, 'seen': h.seen, 'gone': _clean_gone(h.gone),
    }
    vault._atomic_write(folder / FILE_NAME, json.dumps(body, ensure_ascii=False, indent=1).encode('utf-8'))


def create(data_dir: Path) -> Household:
    """A household of this device alone, with a new key: made silently by
    the first device that adds another, and by starting over."""

    h = Household(key=secrets.token_bytes(32), me=secrets.token_hex(8), made=time.time(), seen={})
    save(data_dir, h)
    return h


def forget(data_dir: Path) -> None:
    (Path(data_dir) / FILE_NAME).unlink(missing_ok=True)


def set_aside(data_dir: Path) -> None:
    """A file that cannot be opened here, moved out of the way of a new one
    rather than written over: it may open again (a key store that was not
    ready), and it is the only copy of the household's key on this device."""

    path = Path(data_dir) / FILE_NAME
    if path.is_file():
        try:
            path.replace(path.with_name(FILE_NAME + '.unopened'))
        except OSError:
            logger.info('the household file could not be set aside')


# --- Keys, and sealing -----------------------------------------------------------


def _keys(key: bytes) -> tuple[bytes, bytes]:
    return hmac.new(key, _ENC, hashlib.sha256).digest(), hmac.new(key, _MAC, hashlib.sha256).digest()


def route_proof(h: Household) -> str:
    """R, in hex: what joins this household's route on the relay."""

    return hmac.new(h.key, _ROUTE, hashlib.sha256).digest()[:16].hex()


def _stream(ke: bytes, nonce: bytes, size: int) -> bytes:
    seed = hashlib.blake2b(nonce, key=ke, person=b'dn-dev-enc', digest_size=32).digest()
    out = bytearray()
    block = 0
    while len(out) < size:
        out += hashlib.blake2b(block.to_bytes(8, 'little'), key=seed, digest_size=64).digest()
        block += 1
    return bytes(out[:size])


def _xor(data: bytes, stream: bytes) -> bytes:
    if not data:
        return b''
    return (int.from_bytes(data, 'big') ^ int.from_bytes(stream, 'big')).to_bytes(len(data), 'big')


def _tag(km: bytes, nonce: bytes, ct: bytes) -> bytes:
    return hashlib.blake2b(nonce + ct, key=km, person=b'dn-dev-mac', digest_size=16).digest()


def seal_with(key: bytes, payload: dict) -> str:
    """*payload* sealed with *key* (K, or a pairing's Kp), as it is."""

    ke, km = _keys(key)
    plain = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    nonce = secrets.token_bytes(16)
    ct = _xor(plain, _stream(ke, nonce, len(plain)))
    return base64.urlsafe_b64encode(nonce + ct + _tag(km, nonce, ct)).decode('ascii').rstrip('=')


def open_with(key: bytes, box: str) -> Optional[dict]:
    """What *box* says, if it was sealed with *key* and not changed since;
    else None."""

    if not (isinstance(box, str) and len(box) <= MOST_BOX and _BOX.match(box)):
        return None
    try:
        raw = base64.urlsafe_b64decode(box + '=' * (-len(box) % 4))
    except (binascii.Error, ValueError):
        return None
    if len(raw) <= 32:
        return None
    nonce, ct, tag = raw[:16], raw[16:-16], raw[-16:]
    ke, km = _keys(key)
    if not hmac.compare_digest(tag, _tag(km, nonce, ct)):
        return None
    try:
        payload = json.loads(_xor(ct, _stream(ke, nonce, len(ct))).decode('utf-8'))
    except (ValueError, RecursionError):
        return None
    return payload if isinstance(payload, dict) else None


def stamp(h: Household, payload: dict, now_ms: Optional[int] = None) -> dict:
    """*payload* as seal() sends it: with the version, a new id, this device
    and the time (ms; *now_ms*, the time the relay keeps, when known),
    whatever it said of them itself."""

    body = {k: v for k, v in payload.items() if k not in ('v', 'i', 'f', 'ts')}
    body.update(v=VERSION, i=secrets.token_hex(8), f=h.me, ts=int(time.time() * 1000) if now_ms is None else int(now_ms))
    return body


def seal(h: Household, payload: dict) -> str:
    """*payload* sealed for the household, stamped (stamp())."""

    return seal_with(h.key, stamp(h, payload))


def read_box(h: Household, box: str, now_ms: int) -> tuple[Optional[dict], str]:
    """What *box* says and whether to act on it: (payload, '') when it may
    be; (payload, 'stale') when it is the household's but too far off in
    time; (None, 'bad') when it is not the household's or not well formed;
    (None, 'seen') when it came before."""

    payload = open_with(h.key, box)
    if payload is None:
        return None, 'bad'
    v, i, f, ts, k = (payload.get(name) for name in ('v', 'i', 'f', 'ts', 'k'))
    if v != VERSION or isinstance(v, bool) or not isinstance(k, str):
        return None, 'bad'
    if not (isinstance(i, str) and _HEX16.match(i) and isinstance(f, str) and _HEX16.match(f)):
        return None, 'bad'
    if not isinstance(ts, int) or isinstance(ts, bool):
        return None, 'bad'
    for old in [old for old, at in h.ids.items() if now_ms - at > KEEP_MS]:
        h.ids.pop(old, None)
    if i in h.ids:
        return None, 'seen'
    h.ids[i] = now_ms
    while len(h.ids) > IDS_KEPT:
        h.ids.pop(next(iter(h.ids)))
    if k not in LASTING and abs(now_ms - ts) > (FRESH_MS if k in URGENT else KEEP_MS):
        return payload, 'stale'
    return payload, ''


def open_box(h: Household, box: str, now_ms: int) -> Optional[dict]:
    """What *box* says, when it is the household's, new, and fresh; else
    None."""

    payload, why = read_box(h, box, now_ms)
    return payload if not why else None


# --- Pairing ------------------------------------------------------------------------


def new_code() -> str:
    return ''.join(secrets.choice(ALPHABET) for _ in range(CODE_LEN))


def clean_code(text: str) -> str:
    """The code in *text*: typed (any case, with spaces or dashes), or in a
    pair link (``dannify://pair/<code>``, ``https://<site>/pair/#<code>``).
    '' when there is none."""

    from . import roomlinks  # noqa: PLC0415

    linked = roomlinks.pair_code(text)
    if linked:
        return linked
    found = re.sub(r'[\s-]', '', str(text or '')[:300]).upper()
    return found if _CODE.match(found) else ''


def _code(code: str) -> bytes:
    cleaned = clean_code(code)
    if not cleaned:
        raise ValueError('not a pairing code')
    return cleaned.encode('ascii')


def pair_id(code: str) -> str:
    """p: the pairing's mailbox on the relay, which says nothing of the code."""

    return hashlib.sha256(b'dn-pair-id\0' + _code(code)).hexdigest()[:32]


def pair_key(code: str) -> bytes:
    """Kp: what the pairing's frames are sealed with (slow on purpose)."""

    return hashlib.pbkdf2_hmac('sha256', _code(code), b'dn-pair', PAIR_ROUNDS)


def match_number(kp: bytes, nonce_hex: str) -> int:
    """The number both screens show (10 to 99), from the pairing's key and
    the visitor's nonce."""

    digest = hmac.new(kp, bytes.fromhex(nonce_hex), hashlib.sha256).digest()
    return 10 + int.from_bytes(digest[:2], 'big') % 90

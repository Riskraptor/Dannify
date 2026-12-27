"""The control file: what it may say, how it is signed, and what copies
make of it.

This mirrors the app exactly (Backend/dannify/live.py and control.py, and
signing.statement): a copy believes the file when its signature, Ed25519
over ``statement('live-control', str(version), sha256 of the exact bytes)``,
is one of the control keys', and of this file and the release key's own
(``config/live.json`` on main), the newer one says what the control fields
are. So every file this site signs restates everything still in force, with
a version above both.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any, Optional

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

KIND = 'live-control'
# The approved lyrics (lyrics.py), signed with the control key under a kind
# of their own: a lyrics file can never be taken for a control file.
LYRICS_KIND = 'lyrics'
MAIN_KIND = 'live'
STATEMENT_HEADER = b'dannify-release-v1'
SIGNATURE_SUFFIX = '.dsig'
PATH = 'config/live.json'
SIGNATURE_PATH = PATH + SIGNATURE_SUFFIX
MAX_BYTES = 256 * 1024

# What a file signed with a control key may say (live.CONTROL_FIELDS, in its
# order). Copies before 4.18 do not take 'welcome'; copies before 5.0 do not
# take 'limits'.
CONTROL_FIELDS = ('pause', 'off', 'notice', 'required', 'emergency', 'lease', 'signed_at', 'welcome', 'limits')
# What the owner sets; signed_at is set at signing.
STATE_FIELDS = tuple(name for name in CONTROL_FIELDS if name != 'signed_at')

# 'from' (not in force before that time) is obeyed from this version on;
# older copies ignore it and act at once. None: no copy waits for it yet.
FROM_SINCE: dict[str, Optional[str]] = {'pause': '4.18.0', 'off': '4.18.0', 'notice': '4.18.0', 'welcome': '4.18.0'}
# How soon copies see a change once it is published.
QUICK_SINCE = '4.18.0'
# Some copies only (``devices``, ``percent`` on a pause or a part): obeyed
# from this version on. Older copies have no install id, would ignore both
# and act for everyone, so an entry that names either is kept to it.
TARGET_SINCE = '5.0.0'
# The most install ids one entry names (the app reads up to 1000).
MAX_DEVICES = 200
INSTALL_ID = re.compile(r'^[0-9a-f]{32}\Z')

# The owner's limits (control.DEFAULT_LIMITS in the app, also read by the
# hub), in the file's order: what each is, its unit, what holds without,
# the bounds this site keeps to, and the ready-made values.
LIMITS: dict[str, dict[str, Any]] = {
    'edit_window': {
        'short': 'edit window', 'label': 'Edit or unsend a chat message', 'unit': 'time', 'default': 60, 'low': 10, 'high': 3600,
        'presets': (30, 60, 120, 300, 900),
        'what': 'How long after sending it a person may still change or take back a message in a room.',
    },
    'idle_remind': {
        'short': 'paused-music reminder', 'label': 'Remind a room its music is paused', 'unit': 'time', 'default': 600, 'low': 60, 'high': 6 * 3600,
        'presets': (300, 600, 900, 1800, 3600),
        'what': 'When the music in a room has been paused this long, everyone in it is reminded.',
    },
    'idle_end': {
        'short': 'paused-music end', 'label': 'End a room’s paused music', 'unit': 'time', 'default': 1800, 'low': 300, 'high': 7 * 86400,
        'presets': (900, 1800, 3600, 7200, 21600),
        'what': 'Paused this long, the music session ends to free the room. The room and its chat stay.',
    },
    'image_max': {
        'short': 'pictures', 'label': 'Largest picture in a room', 'unit': 'bytes', 'default': 1_500_000, 'low': 100_000, 'high': 10_000_000,
        'presets': (500_000, 1_000_000, 1_500_000, 3_000_000, 5_000_000),
        'what': 'After the app has made it smaller. A larger picture is refused with a plain message.',
    },
    'file_max': {
        'short': 'documents', 'label': 'Largest document in a room', 'unit': 'bytes', 'default': 8_000_000, 'low': 100_000, 'high': 50_000_000,
        'presets': (2_000_000, 5_000_000, 8_000_000, 15_000_000, 25_000_000),
        'what': 'A document, a PDF or any other file someone sends to a room.',
    },
}
DEFAULT_LIMITS = {name: spec['default'] for name, spec in LIMITS.items()}
LIMITS_SINCE = '5.0.0'

# The release key copies check config/live.json on main with
# (updates.PUBLIC_KEY), and the control key built into them
# (live.CONTROL_KEYS): the release file can name others.
RELEASE_PUBLIC_KEY = 'e6946c1597fd9f26d2c0f87da91a5cf06e318ef92af3bca9899b72c8f905f5b8'
# 5.0 has the key named since the old one leaked on 2026-10-26; older copies
# take it from the release file's control_keys.
BUILT_IN_CONTROL_KEYS = ('3d0f4ce4de7717a2a76a344514245139b11326b9b9f8bd648472a4bc2d74753f',)
_HEX_KEY = re.compile(r'^[0-9a-f]{64}$')

# The parts that can be switched off (control.FEATURES), in its order, with
# what they are in plain words.
FEATURES: dict[str, str] = {
    'streaming': 'Songs from the internet (saved music still plays)',
    'downloads': 'Downloads',
    'browse': 'Search, Home, artists, albums and playlists',
    'lyrics': 'Lyrics',
    'lyrics_search': 'Looking for lyrics',
    'lyrics_publish': 'Publishing lyrics',
    'account': 'The YouTube Music account (signing out always works)',
    'links': 'Spotify and YouTube links opened in Dannify',
    'share': 'Sharing',
    'reports': 'Sending problem reports',
    'listenbrainz': 'ListenBrainz',
    'updates': 'Updating from inside the app',
    'rooms': 'Listening together',
}
PLATFORMS: dict[str, str] = {'windows': 'Windows', 'macos': 'macOS', 'linux': 'Linux', 'android': 'Android'}
# The languages the app speaks (frontend/src/i18n): it shows the owner's
# words in the reader's language when they are there, else English.
LANGUAGES: dict[str, str] = {
    'en': 'English', 'fr': 'Français', 'es': 'Español', 'pt': 'Português', 'de': 'Deutsch', 'sw': 'Kiswahili',
}
DEFAULT_LEASE_DAYS = 30


# ---------------------------------------------------------------------------
# Signatures
# ---------------------------------------------------------------------------


def statement(kind: str, version: str, sha256_hex: str) -> bytes:
    """The exact bytes signed (signing.statement in the app)."""

    for part in (kind, version, sha256_hex):
        if not part or '\n' in part:
            raise ValueError('incomplete statement')
    return b'\n'.join((STATEMENT_HEADER, kind.encode('utf-8'), version.encode('utf-8'), sha256_hex.lower().encode('ascii')))


def public_hex(secret: bytes) -> str:
    key = Ed25519PrivateKey.from_private_bytes(secret)
    return key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()


def sign(secret: bytes, raw: bytes, version: int, kind: str = KIND) -> str:
    """The ``.dsig`` text for *raw*: the signature as hex, and a newline.
    Checked against the public half before it is returned."""

    key = Ed25519PrivateKey.from_private_bytes(secret)
    message = statement(kind, str(version), hashlib.sha256(raw).hexdigest())
    signature = key.sign(message)
    key.public_key().verify(signature, message)  # raises if it does not hold
    return signature.hex() + '\n'


def parse_signature(text: str) -> bytes:
    cleaned = ''.join(str(text or '').split())
    try:
        raw = bytes.fromhex(cleaned)
    except ValueError:
        return b''
    return raw if len(raw) == 64 else b''


def verify(public: str, kind: str, raw: bytes, version: int, signature_text: str) -> bool:
    try:
        key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(public))
        message = statement(kind, str(version), hashlib.sha256(raw).hexdigest())
    except ValueError:
        return False
    signature = parse_signature(signature_text)
    if not signature:
        return False
    try:
        key.verify(signature, message)
    except InvalidSignature:
        return False
    return True


# ---------------------------------------------------------------------------
# Reading the two files as copies read them
# ---------------------------------------------------------------------------


@dataclass
class LiveFile:
    found: bool = False
    raw: bytes = b''
    signature: str = ''
    # The version the file gives, believed or not (0 when it gives none).
    version: int = 0
    believed: bool = False
    # What copies take from it: its control fields.
    fields: dict[str, Any] = field(default_factory=dict)
    # On the release key's file: the control keys it names, if it does.
    control_keys: Optional[list[str]] = None

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.raw).hexdigest() if self.found else ''


def read(raw: bytes, signature: str, *, control: bool, keys: tuple[str, ...]) -> LiveFile:
    """What a copy makes of one file (live.accept): believed only with a
    good signature by one of *keys* over these exact bytes."""

    out = LiveFile(found=bool(raw), raw=raw or b'', signature=signature or '')
    if not raw:
        return out
    try:
        data = json.loads(raw.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return out
    if not isinstance(data, dict):
        return out
    version = data.get('version')
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        return out
    out.version = version
    kind = KIND if control else MAIN_KIND
    if not any(verify(key, kind, raw, version, signature) for key in keys):
        return out
    out.believed = True
    out.fields = {name: copy.deepcopy(data[name]) for name in CONTROL_FIELDS if name in data}
    if not control and isinstance(data.get('control_keys'), list):
        out.control_keys = [k for k in data['control_keys'][:4] if isinstance(k, str) and _HEX_KEY.match(k)]
    return out


def read_main(raw: bytes, signature: str) -> LiveFile:
    return read(raw, signature, control=False, keys=(RELEASE_PUBLIC_KEY,))


def trusted_keys(main: LiveFile) -> tuple[str, ...]:
    """The control keys copies believe: the ones the release file names
    (none, to revoke them all), else the one built in."""

    if main.believed and main.control_keys is not None:
        return tuple(main.control_keys)
    return BUILT_IN_CONTROL_KEYS


def read_control(raw: bytes, signature: str, main: LiveFile) -> LiveFile:
    return read(raw, signature, control=True, keys=trusted_keys(main))


def effective(main: LiveFile, ctl: LiveFile) -> tuple[dict[str, Any], str]:
    """The control fields every copy is under (live._effective), and which
    file says them: 'control', 'main', or 'none'."""

    base_version = main.version if main.believed else 0
    if ctl.believed and ctl.version > base_version:
        return copy.deepcopy(ctl.fields), 'control'
    if main.believed:
        return copy.deepcopy(main.fields), 'main'
    return {}, 'none'


def next_version(*files: LiveFile) -> int:
    """Above every version either file has given, believed or not."""

    return max([0, *(f.version for f in files)]) + 1


# ---------------------------------------------------------------------------
# Restating what is in force
# ---------------------------------------------------------------------------


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def ended(entry: Any, now: float) -> bool:
    return isinstance(entry, dict) and _number(entry.get('until')) and entry['until'] <= now


def waiting(entry: Any, now: float) -> bool:
    """Set for later: its 'from' is still to come."""

    return isinstance(entry, dict) and _number(entry.get('from')) and entry['from'] > now


def in_force(fields: dict[str, Any], now: float) -> tuple[dict[str, Any], list[str]]:
    """What is still in force, in the shape this site writes, and what is
    left out because it has ended by itself. Nothing else is dropped: parts
    this site does not know (a newer app's) are restated as they are."""

    state: dict[str, Any] = {}
    gone: list[str] = []
    pause = fields.get('pause')
    if pause is True:
        pause = {'id': 'paused'}
    if isinstance(pause, dict):
        if ended(pause, now):
            gone.append('The pause, which has ended by itself')
        else:
            state['pause'] = copy.deepcopy(pause)
    off = fields.get('off')
    if isinstance(off, list):
        off = {name: {} for name in off if isinstance(name, str)}
    if isinstance(off, dict):
        kept = {}
        for name, entry in off.items():
            if entry is True:
                entry = {}
            if not isinstance(name, str) or not isinstance(entry, dict):
                continue
            if ended(entry, now):
                gone.append(f'{FEATURES.get(name, name)} switched off, which has ended by itself')
                continue
            kept[name] = copy.deepcopy(entry)
        if kept:
            state['off'] = kept
    notice = fields.get('notice')
    if isinstance(notice, dict) and notice.get('id'):
        if ended(notice, now):
            gone.append('The notice, whose time is up')
        else:
            state['notice'] = copy.deepcopy(notice)
    for name in ('required', 'emergency'):
        entry = fields.get(name)
        if isinstance(entry, dict) and isinstance(entry.get('version'), str):
            state[name] = copy.deepcopy(entry)
    lease = fields.get('lease')
    if isinstance(lease, dict):
        state['lease'] = copy.deepcopy(lease)
    welcome = fields.get('welcome')
    if isinstance(welcome, dict) and welcome.get('id'):
        if ended(welcome, now):
            gone.append('The welcome back, whose time is up')
        else:
            state['welcome'] = copy.deepcopy(welcome)
    limits = fields.get('limits')
    if isinstance(limits, dict) and limits:
        state['limits'] = copy.deepcopy(limits)
    return state, gone


def limits_in_force(state: dict[str, Any]) -> dict[str, int]:
    """Every limit as copies from 5.0 take it (control.limits in the app):
    the file's when it is sensible, else the built-in one."""

    found = state.get('limits')
    out = dict(DEFAULT_LIMITS)
    if isinstance(found, dict):
        for name in out:
            value = found.get(name)
            if _number(value) and 0 < value <= 50_000_000:
                out[name] = int(value)
    return out


def signed_by(public: str, raw: bytes, signature: str) -> int:
    """The version of a control file signed with *public* over these exact
    bytes, else 0."""

    found = read(raw, signature, control=True, keys=(public,))
    return found.version if found.believed else 0


def render(version: int, state: dict[str, Any], signed_at: int) -> bytes:
    """The file's exact bytes: as packaging/live_details.py writes the
    release file (two-space JSON, UTF-8, a newline at the end)."""

    body: dict[str, Any] = {'version': int(version)}
    for name in STATE_FIELDS:
        if name in state:
            body[name] = state[name]
    body['signed_at'] = int(signed_at)
    return (json.dumps(body, indent=2, ensure_ascii=False) + '\n').encode('utf-8')

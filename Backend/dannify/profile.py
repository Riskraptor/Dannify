"""Your Dannify profile: a name and a picture of your own.

It belongs to the app, not to Google: it is there signed out, and stays the
same whichever YouTube account is signed in (or none). Both are kept in the
app's data folder: the name in ``profile.json``, the picture beside it as
``profile_picture.<ext>``.

The window makes the picture small before sending it (a square JPEG of about
512 pixels, drawn on a canvas), so what arrives here is normally a few tens of
KB. This side does not trust that: it takes only a JPEG, PNG, GIF or WebP, told
by its first bytes rather than by what the request says it is, and nothing
over PICTURE_MAX. An SVG is refused outright: it is a document that can carry
script, not a picture.
"""

from __future__ import annotations

import json
import os
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any, Optional

from loguru import logger

NAME_LIMIT = 40
# The window sends a few tens of KB. This is for a picture it could not make
# smaller (a canvas that refused the file), and keeps a phone's 12 MB camera
# photo out of the data folder.
PICTURE_MAX = 3 * 1024 * 1024

_lock = threading.Lock()
_dir: Optional[Path] = None
_data: dict[str, Any] = {'name': '', 'picture': '', 'picture_v': 0}

_FILE = 'profile.json'
_PICTURE = 'profile_picture'
# What each kind of picture starts with, and how it is kept and served.
_KINDS = {
    'jpg': 'image/jpeg',
    'png': 'image/png',
    'gif': 'image/gif',
    'webp': 'image/webp',
}


class BadPicture(ValueError):
    """Not a picture this side takes: ``str(exc)`` is 'empty', 'big' or 'type'."""


def init(data_dir: Path) -> None:
    """Read the kept profile (called once at startup)."""

    global _dir, _data
    _dir = Path(data_dir)
    fresh: dict[str, Any] = {'name': '', 'picture': '', 'picture_v': 0}
    try:
        raw = json.loads((_dir / _FILE).read_text(encoding='utf-8'))
        if isinstance(raw, dict):
            fresh['name'] = tidy_name(raw.get('name'))
            kind = str(raw.get('picture') or '')
            # A picture named in the file but gone from the folder is no picture.
            if kind in _KINDS and (_dir / f'{_PICTURE}.{kind}').is_file():
                fresh['picture'] = kind
                fresh['picture_v'] = int(raw.get('picture_v') or 0)
    except FileNotFoundError:
        pass
    except Exception:
        logger.opt(exception=True).debug('profile file unreadable; starting empty')
    with _lock:
        _data = fresh


def tidy_name(value: Any) -> str:
    """A name as it is kept: one line, no control characters, at most
    NAME_LIMIT characters. Emoji and every script are welcome."""

    text = unicodedata.normalize('NFC', str(value or '')) if isinstance(value, str) else ''
    text = ''.join(ch for ch in text if unicodedata.category(ch) != 'Cc')
    return ' '.join(text.split())[:NAME_LIMIT].strip()


def get() -> dict[str, Any]:
    """``{name, picture, version}``: *picture* says whether there is one,
    and *version* changes whenever it does, so the window's picture address
    changes with it and no old copy is shown from a cache."""

    with _lock:
        return {'name': _data['name'], 'picture': bool(_data['picture']), 'version': int(_data['picture_v'])}


def _save() -> None:
    if _dir is None:
        return
    with _lock:
        text = json.dumps(_data, ensure_ascii=False)
    path = _dir / _FILE
    part = path.with_name(path.name + '.part')
    try:
        _dir.mkdir(parents=True, exist_ok=True)
        part.write_text(text, encoding='utf-8')
        os.replace(part, path)
    except OSError:
        logger.opt(exception=True).warning('could not save the profile')


def set_name(name: Any) -> dict[str, Any]:
    with _lock:
        _data['name'] = tidy_name(name)
    _save()
    return get()


def kind_of(data: bytes) -> str:
    """What kind of picture *data* is, by its first bytes: 'jpg', 'png',
    'gif', 'webp', or '' for anything else."""

    if data[:3] == b'\xff\xd8\xff':
        return 'jpg'
    if data[:8] == b'\x89PNG\r\n\x1a\n':
        return 'png'
    if data[:6] in (b'GIF87a', b'GIF89a'):
        return 'gif'
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return 'webp'
    return ''


def set_picture(data: bytes) -> dict[str, Any]:
    """Keep *data* as the profile picture, in place of any before it."""

    if not data:
        raise BadPicture('empty')
    if len(data) > PICTURE_MAX:
        raise BadPicture('big')
    kind = kind_of(data)
    if not kind:
        raise BadPicture('type')
    if _dir is None:
        raise RuntimeError('profile not ready')
    target = _dir / f'{_PICTURE}.{kind}'
    part = target.with_name(target.name + '.part')
    _dir.mkdir(parents=True, exist_ok=True)
    part.write_bytes(data)
    os.replace(part, target)
    # One picture at a time: one of another kind from before goes.
    for other in _KINDS:
        if other != kind:
            (_dir / f'{_PICTURE}.{other}').unlink(missing_ok=True)
    with _lock:
        _data['picture'] = kind
        # Milliseconds, and always more than the last: two pictures in the
        # same moment still have different addresses.
        _data['picture_v'] = max(int(time.time() * 1000), int(_data['picture_v']) + 1)
    _save()
    return get()


def clear_picture() -> dict[str, Any]:
    if _dir is not None:
        for kind in _KINDS:
            (_dir / f'{_PICTURE}.{kind}').unlink(missing_ok=True)
    with _lock:
        _data['picture'] = ''
        _data['picture_v'] = 0
    _save()
    return get()


def picture() -> Optional[tuple[Path, str]]:
    """The picture's file and its media type, or None when there is none."""

    with _lock:
        kind = _data['picture']
    if not kind or _dir is None:
        return None
    path = _dir / f'{_PICTURE}.{kind}'
    return (path, _KINDS[kind]) if path.is_file() else None

"""Lyrics the owner looked over and approved, for every copy.

Someone publishes lyrics from the editor (lyrics_review.py sends a copy);
the owner's site lists them, and what the owner approves, timed by hand, is
put in one file the live site serves (lyrics.json, signed with a control
key as a lyrics file, KIND). A copy fetches it when the live site says a
newer one is there (v.json 'lyrics', looked at with the owner's switches)
and at least every few hours, keeps it on disk, and shows a song's lyrics
from it before what the shared catalogue has. What the person chose for a
song themselves still comes first.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any, Optional

from loguru import logger

KIND = 'lyrics'
NAME = 'lyrics.json'
MOST = 6 * 1024 * 1024
LOOK_EVERY = 6 * 3600
_VIDEO = re.compile(r'^[A-Za-z0-9_-]{11}\Z')

_lock = threading.Lock()
_state: dict[str, Any] = {'version': 0, 'lyrics': {}, 'looked': 0.0}
_dir: Optional[Path] = None
_busy = threading.Lock()


def accept(raw: bytes, signature: str, keys: tuple[str, ...]) -> Optional[dict[str, Any]]:
    """What *raw* says, when one of *keys* signed it as a lyrics file; the
    entries that are well formed only."""

    from . import signing

    try:
        data = json.loads(raw.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return None
    version = data.get('version') if isinstance(data, dict) else None
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        return None
    digest = hashlib.sha256(raw).hexdigest()
    if not any(signing.verify_release(k, KIND, str(version), digest, signature) for k in keys):
        return None
    found = data.get('lyrics')
    lyrics: dict[str, dict[str, Any]] = {}
    for video_id, entry in (found.items() if isinstance(found, dict) else []):
        if not (isinstance(video_id, str) and _VIDEO.match(video_id) and isinstance(entry, dict)):
            continue
        lines = entry.get('lines')
        if not isinstance(lines, list) or not lines:
            continue
        synced = entry.get('synced') is True
        clean = []
        for line in lines[:400]:
            if not isinstance(line, dict) or not isinstance(line.get('text', ''), str):
                break
            at = line.get('t')
            if synced and (not isinstance(at, (int, float)) or isinstance(at, bool) or not 0 <= at <= 21600):
                break
            clean.append({'time': float(at) if synced else None, 'text': line.get('text', '')[:300]})
        else:
            lyrics[video_id] = {
                'synced': synced, 'lines': clean,
                'title': str(entry.get('title') or '')[:200], 'artist': str(entry.get('artist') or '')[:200],
            }
    return {'version': version, 'lyrics': lyrics}


def _keys() -> tuple[str, ...]:
    from . import live

    return live.control_keys()


def _take(found: dict[str, Any]) -> bool:
    with _lock:
        if found['version'] <= _state['version']:
            return False
        _state['version'] = found['version']
        _state['lyrics'] = found['lyrics']
    return True


def init(data_dir: Path) -> None:
    """The file kept from before, if it is still good."""

    global _dir
    _dir = Path(data_dir)
    try:
        raw = (_dir / f'owner-{NAME}').read_bytes()
        signature = (_dir / f'owner-{NAME}.dsig').read_text(encoding='utf-8')
    except OSError:
        return
    found = accept(raw, signature, _keys())
    if found:
        _take(found)


def version() -> int:
    return int(_state['version'])


def look(served: Optional[int] = None) -> bool:
    """Fetch the file when *served* (the live site's v.json) is newer than
    the one here, or it has not been looked at for a while. Whether a newer
    one was taken."""

    from . import live

    now = time.time()
    if served is not None and served <= version() and now - _state['looked'] < LOOK_EVERY:
        return False
    if served is None and now - _state['looked'] < LOOK_EVERY:
        return False
    if not _busy.acquire(blocking=False):
        return False
    try:
        _state['looked'] = now
        headers = {'User-Agent': 'Dannify', 'Cache-Control': 'no-cache'}
        with urllib.request.urlopen(urllib.request.Request(f'{live.LIVE_SITE}/{NAME}', headers=headers), timeout=20) as r:
            raw = r.read(MOST + 1)
        with urllib.request.urlopen(urllib.request.Request(f'{live.LIVE_SITE}/{NAME}.dsig', headers=headers), timeout=20) as r:
            signature = r.read(4096).decode('ascii', 'replace')
        if len(raw) > MOST:
            return False
        found = accept(raw, signature, _keys())
        if not found or not _take(found):
            return False
        if _dir is not None:
            try:
                (_dir / f'owner-{NAME}').write_bytes(raw)
                (_dir / f'owner-{NAME}.dsig').write_text(signature, encoding='utf-8')
            except OSError:
                logger.debug('owner lyrics not kept on disk')
        logger.info('lyrics the owner approved, version {}: {} songs', found['version'], len(found['lyrics']))
        return True
    except Exception as exc:
        logger.debug('owner lyrics not fetched: {}', exc)
        return False
    finally:
        _busy.release()


def look_soon(served: Optional[int] = None) -> None:
    threading.Thread(target=look, args=(served,), name='owner-lyrics', daemon=True).start()


def find(video_id: str) -> Optional[dict[str, Any]]:
    """The approved lyrics of the song *video_id*: ``{synced, plain}`` as
    the window takes them, or None."""

    with _lock:
        entry = _state['lyrics'].get(str(video_id or ''))
    if not entry:
        return None
    if entry['synced']:
        return {'synced': [{'time': l['time'], 'text': l['text']} for l in entry['lines']],
                'plain': '\n'.join(l['text'] for l in entry['lines'] if l['text']) or None}
    return {'synced': [], 'plain': '\n'.join(l['text'] for l in entry['lines']) or None}

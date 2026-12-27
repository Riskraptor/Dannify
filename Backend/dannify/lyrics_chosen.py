"""Lyrics someone picked by hand for a song (the lyrics search, routes/lyrics.py).

A song the automatic lookup got wrong, or found nothing for, can be given
lyrics found by searching: these are kept here, by artist and title, and
shown for the song from then on, offline too, until something else is
chosen or the automatic match is asked for again. A saved song keeps them
beside its file instead, as any lyrics it has.

Record: ``{"text": LRC or plain words, "source": "lrclib" or "ytm",
"credit": "Musixmatch", "at": seconds}``. At most ``LIMIT`` songs; the
oldest choice goes first.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, Optional

from loguru import logger

LIMIT = 2000
# A song's lyrics, generously: anything longer is not lyrics.
MAX_TEXT = 64 * 1024

_lock = threading.Lock()
_path: Optional[Path] = None
_data: dict[str, dict[str, Any]] = {}


def init(database_dir: Path) -> None:
    global _path, _data
    _path = Path(database_dir) / 'lyrics_chosen.json'
    try:
        raw = json.loads(_path.read_text(encoding='utf-8')) if _path.exists() else {}
        _data = {str(k): v for k, v in raw.items() if isinstance(v, dict) and isinstance(v.get('text'), str)}
    except Exception:
        logger.opt(exception=True).warning('Could not load chosen lyrics')
        _data = {}


def _key(title: str, artist: str) -> str:
    return f'{(artist or "").strip().lower()}|{(title or "").strip().lower()}'


def _persist() -> None:
    if _path is None:
        return
    try:
        tmp = _path.with_name(_path.name + '.tmp')
        tmp.write_text(json.dumps(_data, ensure_ascii=False), encoding='utf-8')
        tmp.replace(_path)
    except Exception:
        logger.opt(exception=True).warning('Could not keep chosen lyrics')


def get(title: str, artist: str) -> Optional[dict[str, Any]]:
    if not title or not artist:
        return None
    with _lock:
        found = _data.get(_key(title, artist))
        return dict(found) if found else None


def put(title: str, artist: str, text: str, source: str, credit: str = '') -> bool:
    text = (text or '').strip()
    if not title or not artist or not text or len(text) > MAX_TEXT:
        return False
    with _lock:
        key = _key(title, artist)
        _data.pop(key, None)
        _data[key] = {'text': text, 'source': str(source)[:16], 'credit': str(credit)[:40], 'at': int(time.time())}
        while len(_data) > LIMIT:
            _data.pop(next(iter(_data)))
        _persist()
    return True


def forget(title: str, artist: str) -> bool:
    with _lock:
        gone = _data.pop(_key(title, artist), None) is not None
        if gone:
            _persist()
    return gone

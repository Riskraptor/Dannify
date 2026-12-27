"""Liked songs kept in Dannify itself, newest first.

The heart works without a Google account: a like is kept here, in
``likes.json`` in the app's data folder. Signed in, a like goes to YouTube
Music as well (account.rate) and is kept here too, so signing out takes none
of the songs liked in Dannify away. The window shows the two together, once
each (model/account.js).

A song is kept in the shape the rest of the window already reads (the one
account.song_from_item makes): what identifies it, its YouTube id, and what is
needed to show it. Only those fields are kept, of the kinds they should be:
the window sends whatever it was holding (a search result, a player track),
and nothing else from it belongs in a file read at every start.

Written whole and atomically, as playlists.json is: a crash mid-write leaves
the previous file, never half of one.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Optional

from loguru import logger

MAX_LIKES = 10000
_FILE = 'likes.json'
_VIDEO = re.compile(r'^[A-Za-z0-9_-]{11}$')
_TEXT_LIMIT = 300
_URL_LIMIT = 2000

_lock = threading.Lock()
_path: Optional[Path] = None
_songs: list[dict[str, Any]] = []


def init(data_dir: Path) -> None:
    """Read the kept likes (called once at startup)."""

    global _path, _songs
    _path = Path(data_dir) / _FILE
    with _lock:
        _songs = []
    try:
        raw = json.loads(_path.read_text(encoding='utf-8'))
        rows = raw.get('songs') if isinstance(raw, dict) else None
        if isinstance(rows, list):
            kept: list[dict[str, Any]] = []
            seen: set[str] = set()
            for row in rows:
                song = clean_song(row)
                if song and song['video_id'] not in seen:
                    seen.add(song['video_id'])
                    if isinstance(row, dict) and isinstance(row.get('liked_at'), (int, float)):
                        song['liked_at'] = int(row['liked_at'])
                    kept.append(song)
            with _lock:
                _songs = kept[:MAX_LIKES]
    except FileNotFoundError:
        pass
    except Exception:
        # Kept aside rather than written over: a file that would not read
        # today may be mended, and the likes in it are someone's.
        logger.opt(exception=True).warning('likes file unreadable; kept aside, starting empty')
        try:
            _path.replace(_path.with_suffix(f'.broken-{int(time.time())}.json'))
        except OSError:
            pass


def _text(value: Any, limit: int = _TEXT_LIMIT) -> str:
    return value.strip()[:limit] if isinstance(value, str) else ''


def _picture(value: Any) -> str:
    # Shown as an <img>: a web address, or one of the app's own (/cover?...).
    text = _text(value, _URL_LIMIT)
    return text if text.startswith(('https://', 'http://', '/')) else ''


def _id_of(raw: Any) -> str:
    """The YouTube id of a song (a dict, or the id itself), or ''."""

    if isinstance(raw, str):
        return raw if _VIDEO.match(raw) else ''
    if not isinstance(raw, dict):
        return ''
    return next(
        (v for v in (raw.get('video_id'), raw.get('song_id')) if isinstance(v, str) and _VIDEO.match(v)),
        '',
    )


def clean_song(raw: Any) -> Optional[dict[str, Any]]:
    """*raw* as a kept song, or None when it has no YouTube id to play by.

    What the window holds comes in more than one shape, all read here: a
    search result or a liked song (``name``, ``artists`` as names, ``cover_url``,
    ``album_name``), an album's song (``artists`` as ``{name, id}``), or a
    player track (``title``, ``artist`` as one line of names, ``cover``,
    ``album``)."""

    video_id = _id_of(raw)
    if not video_id:
        return None

    def linked(rows: Any) -> list[dict[str, str]]:
        return [
            {'name': _text(a.get('name')), 'id': _text(a.get('id'), 64)}
            for a in (rows if isinstance(rows, list) else [])
            if isinstance(a, dict) and _text(a.get('name'))
        ]

    artist_ids = linked(raw.get('artist_ids')) or linked(raw.get('artists'))
    names = [_text(a) for a in raw.get('artists') or [] if _text(a)] if isinstance(raw.get('artists'), list) else []
    if not names:
        names = [a['name'] for a in artist_ids]
    if not names and isinstance(raw.get('artist'), str):
        names = [n for n in (_text(part) for part in raw['artist'].split(',')) if n]
    duration = raw.get('duration')
    duration = int(duration) if isinstance(duration, (int, float)) and 0 < duration < 86400 else 0
    return {
        'song_id': video_id,
        'video_id': video_id,
        'name': _text(raw.get('name')) or _text(raw.get('title')),
        'artists': names[:20],
        'artist_ids': artist_ids[:20],
        'album_name': _text(raw.get('album_name')) or _text(raw.get('album')),
        'album_id': _text(raw.get('album_id'), 64),
        'cover_url': _picture(raw.get('cover_url')) or _picture(raw.get('cover')),
        'duration': duration,
        'url': f'https://music.youtube.com/watch?v={video_id}',
        'explicit': bool(raw.get('explicit')),
        'source': 'youtube',
    }


def _save() -> None:
    if _path is None:
        return
    with _lock:
        text = json.dumps({'version': 1, 'songs': _songs}, ensure_ascii=False)
    part = _path.with_name(_path.name + '.part')
    try:
        part.write_text(text, encoding='utf-8')
        os.replace(part, _path)
    except OSError:
        logger.opt(exception=True).warning('could not save likes')


def all_songs() -> list[dict[str, Any]]:
    with _lock:
        return [dict(s) for s in _songs]


def is_liked(video_id: str) -> bool:
    with _lock:
        return any(s['video_id'] == video_id for s in _songs)


def set_liked(raw: Any, liked: bool) -> dict[str, Any]:
    """Like or unlike a song here. Liking one already liked brings it to
    the top with what it is now called; unliking one not liked does nothing.
    ``{video_id, liked}``, and the song as kept when it was liked.

    Raises ValueError for a song with no YouTube id."""

    global _songs
    if liked:
        song = clean_song(raw)
        if not song:
            raise ValueError('no song to like')
        song['liked_at'] = int(time.time() * 1000)
        video_id = song['video_id']
    else:
        video_id = _id_of(raw)
        if not video_id:
            raise ValueError('no song to unlike')
    with _lock:
        before = len(_songs)
        rest = [s for s in _songs if s['video_id'] != video_id]
        changed = liked or len(rest) != before
        _songs = ([song] + rest)[:MAX_LIKES] if liked else rest
    if changed:
        _save()
    out: dict[str, Any] = {'video_id': video_id, 'liked': bool(liked)}
    if liked:
        # As kept: the window shows this one in place of what it sent.
        out['song'] = dict(song)
    return out

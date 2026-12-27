"""Playlists the listener makes: named lists of songs, in their order.

A song in a playlist is kept as what identifies it (its YouTube id, and its
file when it is saved) plus what is needed to show it (title, artists,
album, length, picture). A saved song plays from the library; one that is not
saved, or no longer is, plays from YouTube by its id. So a playlist survives
songs being deleted, re-downloaded or moved between folders.

Everything is in one small JSON file in the app's data folder, written whole
and atomically: a crash mid-write leaves the previous version, never half of
one.

A playlist can have a picture of the listener's own instead of the four
covers of its first songs. It is a file of its own beside the JSON
(playlist-covers/<id>.jpg), already made small by the window before it was
sent: the backend has no image library to do it with, so it only checks that
what came is a JPEG, PNG or WebP of a sensible size and keeps it as it is.

How a playlist's songs are shown (in the listener's own order, by title, by
artist, newest first or by length) is kept with it, so it looks the same
wherever it is opened. It is only a way of looking: the order the songs are
kept in, the one the listener arranged, is never changed by it.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote

from loguru import logger

from .names import not_an_artist

_lock = threading.Lock()
_path: Optional[Path] = None
_covers: Optional[Path] = None
_data: dict[str, Any] = {'version': 1, 'playlists': []}

MAX_PLAYLISTS = 500
MAX_TRACKS = 5000
NAME_LIMIT = 120

# The ways a playlist's songs can be shown. 'custom' is the listener's own
# order, the one they are kept in.
SORTS = ('custom', 'title', 'artist', 'added', 'length')

# A picture the window made small is well under 1 MB; this only keeps out
# something that was never meant to be a playlist's cover.
COVER_MAX = 4 * 1024 * 1024
COVER_TYPES = {'jpg': 'image/jpeg', 'png': 'image/png', 'webp': 'image/webp'}

_TEXT_FIELDS = ('video_id', 'file', 'title', 'album', 'album_id', 'cover_url')
_SAFE_ID = re.compile(r'^[A-Za-z0-9_-]{1,40}$')


class NotFound(KeyError):
    """No playlist with that id."""


class NotAPicture(ValueError):
    """What was sent as a cover is no JPEG, PNG or WebP."""


class CoverTooBig(ValueError):
    """What was sent as a cover is bigger than COVER_MAX."""


def init(data_dir: Path) -> None:
    global _path, _data, _covers
    _path = Path(data_dir) / 'playlists.json'
    _covers = Path(data_dir) / 'playlist-covers'
    # A folder with no playlists (or an unreadable file) starts empty, not
    # with whatever the last folder had.
    with _lock:
        _data = {'version': 1, 'playlists': []}
    try:
        raw = json.loads(_path.read_text(encoding='utf-8'))
        if isinstance(raw, dict) and isinstance(raw.get('playlists'), list):
            kept = [p for p in (_clean_playlist(x) for x in raw['playlists']) if p]
            # A cover whose file has gone (the folder copied without it, say)
            # is forgotten, so the playlist shows its songs' covers again
            # rather than a picture that never loads.
            for p in kept:
                if p.get('cover') and _cover_path(p['id']) is None:
                    del p['cover']
            with _lock:
                _data = {'version': 1, 'playlists': kept}
    except FileNotFoundError:
        pass
    except Exception:
        logger.opt(exception=True).warning('playlists file unreadable; kept aside, starting empty')
        try:
            _path.replace(_path.with_suffix(f'.broken-{int(time.time())}.json'))
        except OSError:
            pass


def _save() -> None:
    if _path is None:
        return
    with _lock:
        text = json.dumps(_data, ensure_ascii=False)
    part = _path.with_name(_path.name + '.part')
    try:
        part.write_text(text, encoding='utf-8')
        os.replace(part, _path)
    except OSError:
        logger.opt(exception=True).warning('could not save playlists')


def clean_track(raw: Any) -> Optional[dict[str, Any]]:
    """A song as a playlist keeps it, from whatever the window sent."""

    if not isinstance(raw, dict):
        return None
    track: dict[str, Any] = {}
    for key in _TEXT_FIELDS:
        value = raw.get(key)
        if isinstance(value, str) and value.strip():
            track[key] = value.strip()[:2000]
    ids = raw.get('artist_ids')
    if isinstance(ids, list):
        track['artist_ids'] = [
            {'name': str(a['name'])[:200], 'id': str(a['id'])[:64]}
            for a in ids
            if isinstance(a, dict) and a.get('name') and a.get('id')
        ][:20]
    artists = raw.get('artists')
    if isinstance(artists, list):
        # A date or a count YouTube Music put where the artists go is no
        # artist (names.py), unless it has an artist page of its own.
        paged = {a['name'] for a in track.get('artist_ids', [])}
        track['artists'] = [
            str(a)[:200]
            for a in artists
            if isinstance(a, str) and a.strip() and (a in paged or not not_an_artist(a))
        ][:20]
    try:
        track['duration'] = max(0, int(float(raw.get('duration') or 0)))
    except (TypeError, ValueError):
        track['duration'] = 0
    # When it was put in the playlist, for showing the newest first. Songs
    # added before this was kept have none; they are placed by where they are.
    added = raw.get('added')
    if isinstance(added, (int, float)) and not isinstance(added, bool) and 0 < added < 1e11:
        track['added'] = float(added)
    # Something to play it by: a saved file, or a YouTube id.
    if not track.get('video_id') and not track.get('file'):
        return None
    track.setdefault('title', track.get('file', track.get('video_id', '')))
    return track


def _clean_playlist(raw: Any) -> Optional[dict[str, Any]]:
    if not isinstance(raw, dict) or not raw.get('id'):
        return None
    tracks = [t for t in (clean_track(x) for x in raw.get('tracks') or []) if t]
    p = {
        'id': str(raw['id'])[:40],
        'name': (str(raw.get('name') or '').strip() or 'Playlist')[:NAME_LIMIT],
        'created': float(raw.get('created') or time.time()),
        'updated': float(raw.get('updated') or time.time()),
        'tracks': tracks[:MAX_TRACKS],
    }
    if raw.get('sort') in SORTS and raw.get('sort') != 'custom':
        p['sort'] = raw['sort']
    cover = raw.get('cover')
    if isinstance(cover, int) and not isinstance(cover, bool) and cover > 0:
        p['cover'] = cover
    return p


def _cover_url(p: dict[str, Any]) -> str:
    """Where the window gets a playlist's own picture, or '' with none. The
    version changes with every new picture, so a new one shows at once
    instead of the one the window has kept."""

    if not p.get('cover'):
        return ''
    return f"/api/playlists/{quote(p['id'], safe='')}/cover?v={p['cover']}"


def _summary(p: dict[str, Any]) -> dict[str, Any]:
    covers: list[str] = []
    for t in p['tracks']:
        cover = t.get('cover_url') or (('file:' + t['file']) if t.get('file') else '')
        if cover and cover not in covers:
            covers.append(cover)
        if len(covers) == 4:
            break
    return {
        'id': p['id'],
        'name': p['name'],
        'count': len(p['tracks']),
        'duration': sum(int(t.get('duration') or 0) for t in p['tracks']),
        'covers': covers,
        'cover': _cover_url(p),
        'sort': p.get('sort', 'custom'),
        'updated': p['updated'],
    }


def _find(pid: str) -> dict[str, Any]:
    for p in _data['playlists']:
        if p['id'] == pid:
            return p
    raise NotFound(pid)


def all_playlists() -> list[dict[str, Any]]:
    with _lock:
        return [_summary(p) for p in _data['playlists']]


def get(pid: str) -> dict[str, Any]:
    with _lock:
        p = _find(pid)
        return {**_summary(p), 'tracks': [dict(t) for t in p['tracks']]}


def _stamp(tracks: list[dict[str, Any]], now: float) -> list[dict[str, Any]]:
    """Songs going into a playlist now, marked as added now."""

    for t in tracks:
        t['added'] = now
    return tracks


def _song_key(t: dict[str, Any]) -> str:
    return 'v:' + t['video_id'] if t.get('video_id') else 'f:' + t.get('file', '')


def create(name: str, tracks: Optional[list[Any]] = None) -> dict[str, Any]:
    now = time.time()
    clean = _stamp([t for t in (clean_track(x) for x in tracks or []) if t][:MAX_TRACKS], now)
    p = {
        'id': secrets.token_hex(6),
        'name': (str(name or '').strip() or 'Playlist')[:NAME_LIMIT],
        'created': now,
        'updated': now,
        'tracks': clean,
    }
    with _lock:
        if len(_data['playlists']) >= MAX_PLAYLISTS:
            raise ValueError('too many playlists')
        _data['playlists'].append(p)
    _save()
    return get(p['id'])


def rename(pid: str, name: str) -> dict[str, Any]:
    with _lock:
        p = _find(pid)
        p['name'] = (str(name or '').strip() or p['name'])[:NAME_LIMIT]
        p['updated'] = time.time()
    _save()
    return get(pid)


def set_tracks(pid: str, tracks: list[Any]) -> dict[str, Any]:
    """Replace the songs, in the order given (a reorder, or several removed)."""

    clean = [t for t in (clean_track(x) for x in tracks or []) if t][:MAX_TRACKS]
    with _lock:
        p = _find(pid)
        # A song sent back without the time it was added (a window older
        # than this) keeps the one it had, so a reorder never makes every
        # song look newly added.
        had: dict[str, float] = {}
        for t in p['tracks']:
            if 'added' in t:
                had.setdefault(_song_key(t), t['added'])
        for t in clean:
            if 'added' not in t and _song_key(t) in had:
                t['added'] = had[_song_key(t)]
        p['tracks'] = clean
        p['updated'] = time.time()
    _save()
    return get(pid)


def add_tracks(pid: str, tracks: list[Any], position: Optional[int] = None) -> dict[str, Any]:
    clean = _stamp([t for t in (clean_track(x) for x in tracks or []) if t], time.time())
    with _lock:
        p = _find(pid)
        room = MAX_TRACKS - len(p['tracks'])
        clean = clean[: max(0, room)]
        at = len(p['tracks']) if position is None else max(0, min(int(position), len(p['tracks'])))
        p['tracks'][at:at] = clean
        p['updated'] = time.time()
        added = len(clean)
    _save()
    out = get(pid)
    out['added'] = added
    return out


def remove_tracks(pid: str, indices: list[int]) -> dict[str, Any]:
    drop = {int(i) for i in indices if isinstance(i, (int, float, str)) and str(i).lstrip('-').isdigit()}
    with _lock:
        p = _find(pid)
        p['tracks'] = [t for i, t in enumerate(p['tracks']) if i not in drop]
        p['updated'] = time.time()
    _save()
    return get(pid)


def delete(pid: str) -> None:
    with _lock:
        before = len(_data['playlists'])
        _data['playlists'] = [p for p in _data['playlists'] if p['id'] != pid]
        if len(_data['playlists']) == before:
            raise NotFound(pid)
    _save()
    _drop_cover_files(pid)


def set_sort(pid: str, sort: str) -> dict[str, Any]:
    """How the playlist's songs are shown. Not an edit: it does not move the
    playlist up the list of recently changed ones, and the songs' own order
    stays as it was."""

    if sort not in SORTS:
        raise ValueError('unknown sort')
    with _lock:
        p = _find(pid)
        if sort == 'custom':
            p.pop('sort', None)
        else:
            p['sort'] = sort
    _save()
    return get(pid)


# ---------------------------------------------------------------------------
# A playlist's own picture
# ---------------------------------------------------------------------------


def _cover_name(pid: str) -> str:
    # Ids made here are hex; one read from an older or edited file could be
    # anything, and must never reach outside the covers folder.
    return pid if _SAFE_ID.match(pid) else hashlib.sha1(pid.encode('utf-8')).hexdigest()


def _cover_path(pid: str) -> Optional[Path]:
    if _covers is None:
        return None
    name = _cover_name(pid)
    for ext in COVER_TYPES:
        path = _covers / f'{name}.{ext}'
        if path.is_file():
            return path
    return None


def _drop_cover_files(pid: str, keep: Optional[Path] = None) -> None:
    if _covers is None:
        return
    name = _cover_name(pid)
    for ext in COVER_TYPES:
        path = _covers / f'{name}.{ext}'
        if path != keep:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                logger.opt(exception=True).warning('could not delete a playlist cover')


def picture_kind(data: bytes) -> Optional[str]:
    """'jpg', 'png' or 'webp' by the bytes a picture starts with, whatever it
    claims to be; None for anything else."""

    if data[:3] == b'\xff\xd8\xff':
        return 'jpg'
    if data[:8] == b'\x89PNG\r\n\x1a\n':
        return 'png'
    if len(data) >= 12 and data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return 'webp'
    return None


def set_cover(pid: str, data: bytes) -> dict[str, Any]:
    """Give the playlist a picture of its own (a JPEG, PNG or WebP)."""

    if len(data) > COVER_MAX:
        raise CoverTooBig(len(data))
    kind = picture_kind(data)
    if kind is None:
        raise NotAPicture()
    with _lock:
        _find(pid)
    if _covers is None:
        raise OSError('no data folder')
    _covers.mkdir(parents=True, exist_ok=True)
    path = _covers / f'{_cover_name(pid)}.{kind}'
    part = path.with_name(path.name + '.part')
    part.write_bytes(data)
    os.replace(part, path)
    # One picture a playlist: a PNG that replaces a JPEG takes its place.
    _drop_cover_files(pid, keep=path)
    with _lock:
        try:
            p = _find(pid)
        except NotFound:
            # Deleted while the picture was written.
            _drop_cover_files(pid)
            raise
        # A new version every time, even twice in one millisecond, so the
        # window never keeps showing the picture before.
        p['cover'] = max(int(time.time() * 1000), int(p.get('cover') or 0) + 1)
        p['updated'] = time.time()
    _save()
    return get(pid)


def remove_cover(pid: str) -> dict[str, Any]:
    """Back to the four covers of its first songs."""

    with _lock:
        p = _find(pid)
        p.pop('cover', None)
        p['updated'] = time.time()
    _save()
    _drop_cover_files(pid)
    return get(pid)


def cover_file(pid: str) -> Optional[tuple[Path, str, int]]:
    """The playlist's own picture: (file, its type, its version), or None
    when it has none."""

    with _lock:
        version = int(_find(pid).get('cover') or 0)
    if not version:
        return None
    path = _cover_path(pid)
    if path is None:
        return None
    return path, COVER_TYPES[path.suffix[1:]], version

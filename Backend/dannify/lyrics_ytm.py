"""Lyrics from YouTube Music itself: the song's own lyrics tab.

YouTube Music shows lyrics licensed from Musixmatch or LyricFind, most of
them timed line by line, for the recording itself: looked up by its video
id, so there is no guessing which song a title means. For the songs
Dannify plays from YouTube Music this is the most exact source there is;
LRCLIB, where people publish their own, is asked beside it (lyrics.py).

Two requests: the watch page's "next" (which names the lyrics tab, when
there is one) and the tab itself, timed when YouTube Music has timing.
"""

from __future__ import annotations

import re
import threading
from typing import Any, Optional

from loguru import logger

_YT_ID = re.compile(r'^[A-Za-z0-9_-]{11}$')
# A line of music with no words, as YouTube Music writes it.
_NO_WORDS = re.compile(r'^[\s♪♫♩♬]*$')


def is_video_id(value: Any) -> bool:
    return isinstance(value, str) and bool(_YT_ID.match(value))


_local = threading.local()


def _client():  # noqa: ANN202
    """A YouTube Music client of this thread's own, signed out. Lyrics are
    the same for everyone, and timed ones are asked for as YouTube Music's
    phone app asks: with a signed-in computer's session that request came
    back refused, so a signed-in Dannify found no lyrics there at all."""

    client = getattr(_local, 'client', None)
    if client is None:
        from ytmusicapi import YTMusic

        from . import account

        client = YTMusic(requests_session=account._TimeoutSession())
        # The visitor id the app already has, so a new client does not first
        # fetch YouTube Music's home page to get one.
        visitor = account._state.get('visitor_id')
        if visitor:
            try:
                from requests.structures import CaseInsensitiveDict
                from ytmusicapi.helpers import initialize_headers

                seeded = CaseInsensitiveDict(initialize_headers())
                seeded['X-Goog-Visitor-Id'] = visitor
                client.__dict__['base_headers'] = seeded
            except Exception:
                logger.opt(exception=True).debug('visitor id reuse failed')
        _local.client = client
    return client


# What kind of video each one asked about is (a music video, an album
# track...), as the same "next" answer says: a music video's timing is its
# own, and album-timed lyrics are checked against it (lyrics_checks.py).
_kinds: dict[str, str] = {}
_kinds_lock = threading.Lock()


def video_type(video_id: str) -> str:
    """``MUSIC_VIDEO_TYPE_OMV`` (a music video), ``…_ATV`` (an album track)
    and so on, for a video whose lyrics were looked up; '' when not known."""

    with _kinds_lock:
        return _kinds.get(video_id, '')


def _remember_kind(video_id: str, response: Any) -> None:
    try:
        tab = response['contents']['singleColumnMusicWatchNextResultsRenderer']['tabbedRenderer'][
            'watchNextTabbedResultsRenderer'
        ]['tabs'][0]['tabRenderer']['content']['musicQueueRenderer']['content']['playlistPanelRenderer']['contents']
    except (KeyError, TypeError, IndexError):
        return
    for item in tab[:3] if isinstance(tab, list) else []:
        try:
            if 'playlistPanelVideoWrapperRenderer' in item:
                item = item['playlistPanelVideoWrapperRenderer']['primaryRenderer']
            video = item['playlistPanelVideoRenderer']
            if video.get('videoId') != video_id:
                continue
            kind = video['navigationEndpoint']['watchEndpoint']['watchEndpointMusicSupportedConfigs'][
                'watchEndpointMusicConfig'
            ]['musicVideoType']
        except (KeyError, TypeError):
            continue
        if isinstance(kind, str):
            with _kinds_lock:
                _kinds[video_id] = kind[:40]
                while len(_kinds) > 512:
                    _kinds.pop(next(iter(_kinds)))
        return


def _lyrics_tab(video_id: str) -> Optional[str]:
    """The browse id of the song's lyrics tab (``MPLY…``), or None."""

    body = {
        'enablePersistentPlaylistPanel': True,
        'isAudioOnly': True,
        'videoId': video_id,
        'playlistId': 'RDAMVM' + video_id,
    }
    response = _client()._send_request('next', body)
    _remember_kind(video_id, response)
    try:
        tabs = response['contents']['singleColumnMusicWatchNextResultsRenderer']['tabbedRenderer'][
            'watchNextTabbedResultsRenderer'
        ]['tabs']
    except (KeyError, TypeError):
        return None
    for tab in tabs if isinstance(tabs, list) else []:
        try:
            browse = tab['tabRenderer']['endpoint']['browseEndpoint']['browseId']
        except (KeyError, TypeError):
            continue
        if isinstance(browse, str) and browse.startswith('MPLY'):
            return browse
    return None


def _stamp(ms: int) -> str:
    seconds = max(0, int(ms)) / 1000
    minutes = int(seconds // 60)
    return f'[{minutes:02d}:{seconds - minutes * 60:05.2f}]'


def _credit(source: Any) -> str:
    """"Source: Musixmatch" -> "Musixmatch"."""

    text = str(source or '').strip()
    return re.sub(r'^\s*source\s*:\s*', '', text, flags=re.IGNORECASE)[:40]


def to_lrc(lines: list[Any]) -> str:
    """Timed lines as LRC: a line of music alone is a gap, and the singing
    is marked as over where the last line ends, so the last words are not
    lit through the whole outro."""

    out: list[str] = []
    last_end = 0
    for line in lines:
        text = str(getattr(line, 'text', '') or '').strip()
        start = int(getattr(line, 'start_time', 0) or 0)
        end = int(getattr(line, 'end_time', 0) or 0)
        out.append(_stamp(start) + ('' if _NO_WORDS.match(text) else text))
        last_end = max(last_end, end, start)
    if out and last_end and not out[-1].endswith(']'):
        out.append(_stamp(last_end))
    return '\n'.join(out)


def fetch(video_id: str) -> Optional[dict[str, Any]]:
    """``{'synced': LRC or None, 'plain': str or None, 'credit': str}`` for
    the recording, or None when YouTube Music has no lyrics for it. Trouble
    reaching it is raised, so a miss is never mistaken for an outage."""

    if not is_video_id(video_id):
        return None
    browse = _lyrics_tab(video_id)
    if not browse:
        return None
    data = _client().get_lyrics(browse, timestamps=True)
    if not data:
        return None
    lyrics = data.get('lyrics')
    credit = _credit(data.get('source'))
    if data.get('hasTimestamps') and isinstance(lyrics, list) and lyrics:
        synced = to_lrc(lyrics)
        plain = '\n'.join(
            str(getattr(l, 'text', '') or '').strip() for l in lyrics if not _NO_WORDS.match(str(getattr(l, 'text', '') or ''))
        )
        return {'synced': synced or None, 'plain': plain or None, 'credit': credit}
    if isinstance(lyrics, str) and lyrics.strip():
        return {'synced': None, 'plain': lyrics.strip(), 'credit': credit}
    logger.debug('YouTube Music lyrics of {} came back empty', video_id)
    return None


def search_songs(title: str, artist: str, limit: int = 3) -> list[dict[str, Any]]:
    """Songs on YouTube Music for a typed title and artist, to look up the
    lyrics of: ``[{'video_id', 'title', 'artist', 'album', 'duration'}]``."""

    query = ' '.join(part for part in (title.strip(), artist.strip()) if part)
    if not query:
        return []
    from . import providers

    rows = _client().search(query, filter='songs', limit=limit) or []
    out: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict) or not is_video_id(row.get('videoId')):
            continue
        artists = [a.get('name', '') for a in row.get('artists') or [] if isinstance(a, dict)]
        album = row.get('album') if isinstance(row.get('album'), dict) else {}
        out.append({
            'video_id': row['videoId'],
            'title': row.get('title') or '',
            'artist': ', '.join(a for a in artists if a),
            'album': (album or {}).get('name') or '',
            'duration': providers._parse_duration(row.get('duration') or row.get('duration_seconds') or 0),
        })
        if len(out) >= limit:
            break
    return out

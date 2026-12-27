"""What the lyrics cache remembers, and how it is written down."""

from __future__ import annotations

import json
import threading

import requests

from dannify import lyrics


class _Reply:
    def __init__(self, status, body=None):
        self.status_code = status
        self._body = body

    def json(self):
        return self._body


def _song():
    return {'name': 'Lemon', 'artists': ['Kenshi Yonezu']}


def test_an_unreachable_source_is_not_remembered_as_no_lyrics(tmp_path, monkeypatch):
    lyrics.init_cache(tmp_path)
    lyrics.clear_cache()
    calls = []

    def offline(url, params=None, timeout=None):
        calls.append(url)
        raise requests.ConnectionError('offline')

    monkeypatch.setattr(lyrics._session, 'get', offline)
    assert lyrics.fetch(_song(), ['lrclib']) is None
    first = len(calls)
    assert first > 0

    # Back online: it asks again rather than trusting the failed attempt.
    def online(url, params=None, timeout=None):
        calls.append(url)
        return _Reply(200, {'syncedLyrics': '[00:01.00]yume', 'plainLyrics': 'yume'})

    monkeypatch.setattr(lyrics._session, 'get', online)
    got = lyrics.fetch(_song(), ['lrclib'])
    assert got is not None and got.has_any()
    assert len(calls) > first


def test_a_real_miss_is_remembered(tmp_path, monkeypatch):
    lyrics.init_cache(tmp_path)
    lyrics.clear_cache()
    calls = []

    def none_found(url, params=None, timeout=None):
        calls.append(url)
        return _Reply(404) if 'get' in url else _Reply(200, [])

    monkeypatch.setattr(lyrics._session, 'get', none_found)
    assert lyrics.fetch(_song(), ['lrclib']) is None
    before = len(calls)
    assert lyrics.fetch(_song(), ['lrclib']) is None
    assert len(calls) == before  # served from the cache


def test_overlapping_saves_leave_a_readable_file(tmp_path):
    lyrics.init_cache(tmp_path)
    lyrics.clear_cache()
    with lyrics._lyrics_cache_lock:
        for i in range(3000):
            lyrics._lyrics_cache[f'a{i}|t{i}'] = lyrics.Lyrics(plain='x' * (i % 50))
    threads = []
    for _ in range(8):
        lyrics._persist_cache()
    for t in threading.enumerate():
        if t is not threading.current_thread() and t.daemon:
            t.join(timeout=10)
    json.loads((tmp_path / 'lyrics_cache.json').read_text(encoding='utf-8'))
    lyrics.clear_cache()


def test_reloading_one_song_s_lyrics_keeps_every_other_song_s(tmp_path, monkeypatch):
    """The reload button asks the sources again for the song on screen. It
    used to empty the whole cache, so every other song was looked up again
    from scratch (several services each) the next time it played."""

    import asyncio

    from dannify.routes import lyrics as route

    lyrics.init_cache(tmp_path)
    lyrics.clear_cache()
    calls = []

    def online(url, params=None, timeout=None):
        calls.append(url)
        return _Reply(200, {'syncedLyrics': '[00:01.00]la', 'plainLyrics': 'la'})

    monkeypatch.setattr(lyrics._session, 'get', online)
    other = {'name': 'Flamingo', 'artists': ['Kenshi Yonezu']}
    assert lyrics.fetch(other, ['lrclib']) is not None
    reloaded = []
    monkeypatch.setattr(route.lyrics_mod, 'fetch_structured', lambda song, providers: reloaded.append(song) or {'synced': [], 'plain': None, 'has': False})
    monkeypatch.setattr(route.lyrics_mod, 'improving', lambda song: False)
    monkeypatch.setattr(route.lyrics_offsets, 'get_prefs', lambda title, artist: {'offset': 0.0, 'version': 0})
    monkeypatch.setattr(route.lyrics_chosen, 'get', lambda title, artist: None)

    asyncio.run(route.lyrics_endpoint(
        file='', url='', title='Lemon', artist='Kenshi Yonezu', album='', duration=0, refresh=1, video_id='',
    ))

    assert [s['name'] for s in reloaded] == ['Lemon']
    calls.clear()
    assert lyrics.fetch(other, ['lrclib']) is not None
    assert calls == []  # still known: nothing asked again


def test_reloading_a_song_asks_its_sources_again(tmp_path, monkeypatch):
    import asyncio

    from dannify.routes import lyrics as route

    lyrics.init_cache(tmp_path)
    lyrics.clear_cache()
    calls = []

    def online(url, params=None, timeout=None):
        calls.append(url)
        return _Reply(200, {'syncedLyrics': '[00:01.00]la', 'plainLyrics': 'la'})

    monkeypatch.setattr(lyrics._session, 'get', online)
    song = {'name': 'Lemon', 'artists': ['Kenshi Yonezu'], 'album_name': '', 'duration': 0}
    assert lyrics.fetch(song, ['lrclib']) is not None
    monkeypatch.setattr(route.lyrics_mod, 'improving', lambda song: False)
    monkeypatch.setattr(route.lyrics_offsets, 'get_prefs', lambda title, artist: {'offset': 0.0, 'version': 0})
    monkeypatch.setattr(route.lyrics_chosen, 'get', lambda title, artist: None)
    monkeypatch.setattr(route, '_effective_lyrics_providers', lambda settings: ['lrclib'])
    calls.clear()

    asyncio.run(route.lyrics_endpoint(
        file='', url='', title='Lemon', artist='Kenshi Yonezu', album='', duration=0, refresh=1, video_id='',
    ))

    assert calls  # the song itself was looked up again


def test_asked_for_one_song_s_lyrics_twice_at_once_the_sources_are_asked_once(tmp_path, monkeypatch):
    """The lyrics shown and the lyrics fetched ahead are often asked for in
    the same moment: one lookup answers both."""

    import time

    lyrics.init_cache(tmp_path)
    lyrics.clear_cache()
    calls = []

    def slow(url, params=None, timeout=None):
        calls.append(url)
        time.sleep(0.3)
        return _Reply(200, {'syncedLyrics': '[00:01.00]la', 'plainLyrics': 'la'})

    monkeypatch.setattr(lyrics._session, 'get', slow)
    got = []
    threads = [threading.Thread(target=lambda: got.append(lyrics.fetch(_song(), ['lrclib']))) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    alone = len(calls)
    assert len(got) == 3 and all(g is not None and g.has_any() for g in got)

    # One lookup's worth of asking, not three.
    lyrics.clear_cache()
    calls.clear()
    assert lyrics.fetch(_song(), ['lrclib']) is not None
    assert alone == len(calls)

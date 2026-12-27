"""A song's details asked for by several parts of the window at once (the
player, the sound settings, the mixer's decks): YouTube is asked once."""

from __future__ import annotations

import threading
import time

from dannify import streaming


def test_one_song_resolved_by_three_at_once_asks_youtube_once(monkeypatch):
    asked = []

    def details(video_id):
        asked.append(video_id)
        time.sleep(0.25)
        return {'name': 'Song', 'artists': ['Artist']}

    monkeypatch.setattr(streaming.providers, 'song_from_video_id', details)
    url = 'https://music.youtube.com/watch?v=abcdefghijk'
    with streaming._cache_lock:
        streaming._meta_cache.pop(url, None)
    got = []
    gate = threading.Barrier(3)

    def run():
        gate.wait()
        got.append(streaming.resolve_stream(url))

    threads = [threading.Thread(target=run) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    assert asked == ['abcdefghijk']
    assert len(got) == 3 and all(g['video_id'] == 'abcdefghijk' for g in got)
    assert streaming.resolve_stream(url)['stream_url'] == '/api/stream?video_id=abcdefghijk'
    assert asked == ['abcdefghijk'], 'kept after'
    with streaming._cache_lock:
        streaming._meta_cache.pop(url, None)

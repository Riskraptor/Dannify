"""What the explorer keeps, and how often it asks YouTube Music: a page
opened twice at once is asked for once, searches do not push the pages out,
and the pages read most stay."""

from __future__ import annotations

import threading
import time

from dannify import explorer


class _Slow:
    asked: list = []

    def get_album(self, browse_id):
        type(self).asked.append(browse_id)
        time.sleep(0.25)
        return {'title': 'Album', 'tracks': [{'videoId': 'v1', 'title': 'One'}], 'trackCount': 1}

    def get_playlist(self, pid, limit=200):
        type(self).asked.append(pid)
        time.sleep(0.25)
        return {'title': 'List', 'tracks': [], 'trackCount': 0}

    def get_charts(self, country):
        type(self).asked.append(('charts', country))
        return {'countries': {'selected': {'text': 'Kenya'}, 'options': ['KE']},
                'videos': [{'title': 'Top 20', 'playlistId': 'PLtop'}], 'artists': []}


def _fake(monkeypatch):
    _Slow.asked = []
    monkeypatch.setattr(explorer, '_ytm', lambda: _Slow())
    explorer.clear_cache()


def _together(n, fn):
    out = []
    gate = threading.Barrier(n)

    def run():
        gate.wait()
        out.append(fn())

    threads = [threading.Thread(target=run) for _ in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(10)
    return out


def test_an_album_opened_twice_at_once_is_asked_for_once(monkeypatch):
    _fake(monkeypatch)
    got = _together(4, lambda: explorer.album('MPREb_one'))
    assert _Slow.asked == ['MPREb_one']
    assert len(got) == 4 and all(g['name'] == 'Album' for g in got)
    explorer.album('MPREb_one')
    assert _Slow.asked == ['MPREb_one'], 'kept after'
    explorer.clear_cache()


def test_a_playlist_opened_twice_at_once_is_asked_for_once(monkeypatch):
    _fake(monkeypatch)
    _together(3, lambda: explorer.playlist('PLsame'))
    assert _Slow.asked == ['PLsame']
    explorer.clear_cache()


def test_searches_do_not_push_out_the_pages_opened(monkeypatch):
    _fake(monkeypatch)
    explorer.album('MPREb_kept')
    for i in range(300):
        explorer._cache_put(f'search::query {i}::20', {'songs': []})
        explorer._cache_put(f'search-songs::query {i}::20', [])
    explorer.album('MPREb_kept')
    assert _Slow.asked == ['MPREb_kept'], 'still kept after many searches'
    # The newest searches are kept too, the oldest let go.
    assert explorer._cache_get('search::query 299::20') is not None
    assert explorer._cache_get('search::query 0::20') is None
    assert len(explorer._cache) <= explorer._KEPT_MOST
    explorer.clear_cache()


def test_the_pages_kept_have_a_limit(monkeypatch):
    _fake(monkeypatch)
    for i in range(explorer._KEPT_MOST + 40):
        explorer._cache_put(f'album::MPREb_{i}', {'name': str(i)})
    assert len(explorer._cache) == explorer._KEPT_MOST
    assert explorer._cache_get(f'album::MPREb_{explorer._KEPT_MOST + 39}') is not None
    assert explorer._cache_get('album::MPREb_0') is None
    explorer.clear_cache()


def test_charts_read_often_stay_while_other_pages_come_and_go(monkeypatch):
    _fake(monkeypatch)
    explorer.charts('KE')
    for i in range(explorer._KEPT_MOST * 2):
        explorer._cache_put(f'album::MPREb_{i}', {'name': str(i)})
        if i % 20 == 0:
            explorer.charts('KE')  # opened again and again: kept
    assert _Slow.asked == [('charts', 'KE')]
    explorer.clear_cache()

"""Suggestions for the search box: tidied, never what was typed, and not
asked for twice."""

from __future__ import annotations

import asyncio
import threading
import time

import pytest

from dannify import explorer
from dannify.routes import explore as explore_routes


@pytest.fixture(autouse=True)
def _no_search_left_running():
    # A search still ending when its test does would answer the next test's
    # same search.
    yield
    deadline = time.monotonic() + 6
    while time.monotonic() < deadline and explorer._songs_running:
        time.sleep(0.01)


class _Fake:
    calls = 0

    def get_search_suggestions(self, query):
        type(self).calls += 1
        return [
            'sauti sol',
            'Sauti  Sol   suzanna',
            'sauti sol',  # twice
            'SAUTI SOL SUZANNA',  # and once more, shouting
            {'not': 'text'},
            '',
            'sauti sol melanin',
        ]


def test_suggestions_are_tidied_and_cached(monkeypatch):
    _Fake.calls = 0
    fake = _Fake()
    monkeypatch.setattr(explorer, '_ytm', lambda: fake)
    explorer.clear_cache()
    assert explorer.suggest('sauti') == ['sauti sol', 'Sauti Sol suzanna', 'sauti sol melanin']
    # What was typed is not offered back, however it was spaced or cased.
    assert explorer.suggest('  Sauti   SOL ') == ['Sauti Sol suzanna', 'sauti sol melanin']
    assert explorer.suggest('sauti', limit=1) == ['sauti sol']
    assert _Fake.calls == 2  # the third came from the cache
    assert explorer.suggest('   ') == [] and _Fake.calls == 2
    explorer.clear_cache()
    explorer.suggest('sauti')
    assert _Fake.calls == 3
    explorer.clear_cache()


def test_no_connection_is_no_suggestions_not_an_error(monkeypatch):
    def offline():
        raise ConnectionError('no route to host')

    monkeypatch.setattr(explorer, '_ytm', offline)
    explorer.clear_cache()
    got = asyncio.run(explore_routes.explore_suggest_endpoint(q='sauti', limit=8))
    assert got == {'suggestions': []}
    assert asyncio.run(explore_routes.explore_suggest_endpoint(q='  ', limit=8)) == {'suggestions': []}


def test_a_search_lists_nothing_twice(monkeypatch):
    """YouTube Music can list one song twice on a page; a row is one song."""

    class Client:
        def search(self, query, filter=None, limit=20):
            if filter == 'songs':
                row = {'videoId': 'abcdefghijk', 'title': 'Suzanna', 'artists': [{'name': 'Sauti Sol'}], 'resultType': 'song'}
                other = {'videoId': 'bcdefghijkl', 'title': 'Melanin', 'artists': [{'name': 'Sauti Sol'}], 'resultType': 'song'}
                return [row, other, dict(row)]
            if filter == 'artists':
                artist = {'browseId': 'UCabc', 'artist': 'Sauti Sol'}
                return [artist, dict(artist)]
            return []

    monkeypatch.setattr(explorer, '_ytm', lambda: Client())
    found = explorer._search_uncached('sauti sol dedupe', 20)
    assert [s['video_id'] for s in found['songs']] == ['abcdefghijk', 'bcdefghijkl']
    assert [a['browse_id'] for a in found['artists']] == ['UCabc']


def test_a_line_gone_quiet_offers_nothing_in_time_and_holds_nothing_up(monkeypatch):
    release = threading.Event()
    calls = []

    class Stuck:
        def get_search_suggestions(self, query):
            calls.append(query)
            release.wait(5)
            return ['too late']

    monkeypatch.setattr(explorer, '_ytm', lambda: Stuck())
    monkeypatch.setattr(explorer, '_SUGGEST_WAIT', 0.05)
    with explorer._lock:
        explorer._suggest_cache.clear()
    try:
        for letters in ('s', 'sa', 'sau', 'saut', 'sauti'):
            assert explorer.suggest(letters) == []
        # A few at a time: the rest were not sent to join them.
        assert len(calls) == 3
    finally:
        release.set()
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and explorer._suggest_slots._value < 3:
        time.sleep(0.01)
    assert explorer._suggest_slots._value == 3


def test_the_songs_of_a_search_say_no_connection_in_time(monkeypatch):
    """A trickling line: each read is within its limit, and the whole takes minutes."""

    release = threading.Event()

    class Trickling:
        def search(self, query, filter=None, limit=None):  # noqa: A002
            release.wait(5)
            return []

    monkeypatch.setattr(explorer, '_ytm', lambda: Trickling())
    monkeypatch.setattr(explorer, '_SONGS_WAIT', 0.05)
    with explorer._lock:
        explorer._cache.clear()
    try:
        with pytest.raises(explorer.SearchUnavailable):
            explorer.search_songs('sauti sol', 20)
    finally:
        release.set()


def test_an_answer_that_comes_late_is_kept_for_the_next_try(monkeypatch):
    release = threading.Event()
    row = {'videoId': 'aaaaaaaaaaa', 'title': 'A song', 'artists': [{'name': 'Someone', 'id': 'x'}], 'thumbnails': []}

    class Late:
        def search(self, query, filter=None, limit=None):  # noqa: A002
            release.wait(5)
            return [row]

    monkeypatch.setattr(explorer, '_ytm', lambda: Late())
    monkeypatch.setattr(explorer, '_SONGS_WAIT', 0.05)
    with explorer._lock:
        explorer._cache.clear()
    with pytest.raises(explorer.SearchUnavailable):
        explorer.search_songs('sauti sol', 20)
    release.set()
    monkeypatch.setattr(explorer, '_SONGS_WAIT', 3)
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and not explorer._cache_get('search-songs::sauti sol::20'):
        time.sleep(0.01)
    assert explorer.search_songs('sauti sol', 20)[0]['video_id'] == 'aaaaaaaaaaa'


def test_the_same_search_on_its_way_is_not_asked_for_again(monkeypatch):
    release = threading.Event()
    asked = []

    class Slow:
        def search(self, query, filter=None, limit=None):  # noqa: A002
            asked.append(query)
            release.wait(5)
            return []

    monkeypatch.setattr(explorer, '_ytm', lambda: Slow())
    with explorer._lock:
        explorer._cache.clear()
    answers = []
    threads = [threading.Thread(target=lambda: answers.append(explorer.search_songs('sauti sol', 20))) for _ in range(3)]
    for t in threads:
        t.start()
    time.sleep(0.05)
    release.set()
    for t in threads:
        t.join(5)
    assert len(asked) == 1 and len(answers) == 3

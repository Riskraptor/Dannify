"""Pages that come at once: a search is not held up by artists who share a name."""

from __future__ import annotations

import threading
import time

from dannify import explorer


class _Search:
    """YouTube Music's search, answering at once: two artists named Mavokali."""

    def search(self, q, filter=None, limit=20):
        if filter == 'artists':
            return [
                {'browseId': 'UCvideos', 'artist': 'Mavokali'},
                {'browseId': 'UCsongs', 'artist': 'Mavokali'},
                {'browseId': 'UCray', 'artist': 'Rayvanny'},
            ]
        if filter == 'albums':
            return [{'browseId': 'MPREb_x', 'title': 'An album'}]
        return []


def _slow_briefs(monkeypatch, gate: threading.Event, asked: list):
    briefs = {
        'UCvideos': {'subscribers': '380K', 'has_songs': False},
        'UCsongs': {'subscribers': '17K', 'has_songs': True},
    }

    def brief(bid):
        asked.append(bid)
        gate.wait(5)
        return briefs[bid]

    monkeypatch.setattr(explorer, 'artist_brief', brief)


def test_a_search_with_namesakes_comes_at_once_and_settles_after(monkeypatch):
    explorer.clear_cache()
    monkeypatch.setattr(explorer, '_ytm', lambda: _Search())
    gate = threading.Event()
    asked: list = []
    _slow_briefs(monkeypatch, gate, asked)

    started = time.monotonic()
    first = explorer.search('mavokali speed', 20, quick=True)
    took = time.monotonic() - started
    assert took < 2.0, f'the search waited {took:.1f}s on the namesakes'
    assert first['settling'] is True
    assert [a['browse_id'] for a in first['artists']] == ['UCvideos', 'UCsongs', 'UCray']
    assert first['albums'][0]['browse_id'] == 'MPREb_x'

    # Asked again meanwhile: the same, still settling, and nothing asked twice.
    again = explorer.search('mavokali speed', 20, quick=True)
    assert again['settling'] is True

    gate.set()
    settled = explorer.search_settled('mavokali speed', 20)
    assert 'settling' not in settled
    assert [a['browse_id'] for a in settled['artists']] == ['UCsongs', 'UCvideos', 'UCray']
    assert settled['artists'][0]['namesake'] and settled['artists'][0]['subscribers'] == '17K'
    assert sorted(asked) == ['UCsongs', 'UCvideos']
    # The cards already sent were left as they were sent.
    assert 'namesake' not in first['artists'][0]
    # And the next time it is asked, it is the settled answer, from memory.
    kept = explorer.search('mavokali speed', 20, quick=True)
    assert 'settling' not in kept and kept['artists'][0]['browse_id'] == 'UCsongs'
    explorer.clear_cache()


def test_namesakes_known_already_need_no_second_ask(monkeypatch):
    explorer.clear_cache()
    monkeypatch.setattr(explorer, '_ytm', lambda: _Search())
    monkeypatch.setattr(explorer, 'artist_brief', lambda bid: {'subscribers': '', 'has_songs': bid == 'UCsongs'})
    out = explorer.search('mavokali known', 20, quick=True)
    assert 'settling' not in out
    assert [a['browse_id'] for a in out['artists']] == ['UCsongs', 'UCvideos', 'UCray']
    explorer.clear_cache()


def test_without_quick_a_search_waits_for_the_namesakes(monkeypatch):
    explorer.clear_cache()
    monkeypatch.setattr(explorer, '_ytm', lambda: _Search())
    gate = threading.Event()
    _slow_briefs(monkeypatch, gate, [])
    threading.Timer(0.6, gate.set).start()
    out = explorer.search('mavokali whole', 20)
    assert 'settling' not in out
    assert out['artists'][0]['browse_id'] == 'UCsongs'
    explorer.clear_cache()


def test_settled_with_nothing_running_is_the_search(monkeypatch):
    explorer.clear_cache()
    monkeypatch.setattr(explorer, '_ytm', lambda: _Search())
    monkeypatch.setattr(explorer, 'artist_brief', lambda bid: {'subscribers': '', 'has_songs': bid == 'UCsongs'})
    out = explorer.search_settled('mavokali plain', 20)
    assert out['artists'][0]['browse_id'] == 'UCsongs'
    explorer.clear_cache()


# ---------------------------------------------------------------------------
# An artist's page: the first answer at once, the rest when it comes
# ---------------------------------------------------------------------------

_ARTIST = {
    'name': 'Bensoul',
    'channelId': 'UCben',
    'thumbnails': [],
    'songs': {'browseId': 'VLsongs', 'results': [
        {'videoId': 'aaaaaaaaaaa', 'title': 'Lucy', 'artists': [{'name': 'Bensoul', 'id': 'UCben'}], 'thumbnails': []},
    ]},
    'albums': {'results': [{'browseId': 'MPREb_one', 'title': 'Qwarantunes', 'thumbnails': []}]},
    'singles': {'results': []},
}


class _Artists:
    def __init__(self, asked):
        self.asked = asked

    def get_artist(self, bid):
        self.asked.append(bid)
        if bid == 'UCplain':
            raise KeyError('header')
        return _ARTIST


def test_an_artist_page_comes_with_its_first_answer_and_settles_after(monkeypatch):
    explorer.forget_artist('UCben')
    asked: list = []
    gate = threading.Event()
    monkeypatch.setattr(explorer, '_ytm', lambda: _Artists(asked))

    def every_song(bid, limit=200):
        gate.wait(5)
        return [{'video_id': f'song{i:07d}', 'name': f'Song {i}'} for i in range(150)]

    monkeypatch.setattr(explorer, '_playlist_songs', every_song)
    started = time.monotonic()
    quick = explorer.artist_quick('UCben')
    assert time.monotonic() - started < 2.0
    assert quick['settling'] is True
    assert quick['name'] == 'Bensoul' and quick['has_songs'] is True
    assert [s['video_id'] for s in quick['songs']] == ['aaaaaaaaaaa']
    assert [a['browse_id'] for a in quick['albums']] == ['MPREb_one']

    gate.set()
    whole = explorer.artist_settled('UCben')
    assert 'settling' not in whole and len(whole['songs']) == 150
    # One fetch for both, and the page is kept: asking again asks nothing.
    assert asked == ['UCben']
    assert explorer.artist('UCben') is whole
    assert explorer.artist_quick('UCben') is whole
    assert asked == ['UCben']
    explorer.forget_artist('UCben')


def test_the_whole_page_still_waits_for_everything(monkeypatch):
    explorer.forget_artist('UCben')
    monkeypatch.setattr(explorer, '_ytm', lambda: _Artists([]))
    monkeypatch.setattr(explorer, '_playlist_songs', lambda bid, limit=200: [{'video_id': 'x' * 11}] * 3)
    out = explorer.artist('UCben')
    assert 'settling' not in out and len(out['songs']) == 3
    explorer.forget_artist('UCben')


def test_a_plain_channel_is_whole_from_the_start(monkeypatch):
    explorer.forget_artist('UCplain')
    monkeypatch.setattr(explorer, '_ytm', lambda: _Artists([]))
    page = {'type': 'artist', 'browse_id': 'UCplain', 'name': 'Uploads', 'songs': [], 'plain_channel': True}
    monkeypatch.setattr(explorer, '_channel_page', lambda bid: dict(page))
    out = explorer.artist_quick('UCplain')
    assert out['plain_channel'] and 'settling' not in out
    explorer.forget_artist('UCplain')


def test_an_artist_that_is_not_there_is_said_so_quickly_too(monkeypatch):
    class Missing:
        def get_artist(self, bid):
            raise Exception('Server returned HTTP 404: Not Found.')

    monkeypatch.setattr(explorer, '_ytm', lambda: Missing())
    for fetch in (explorer.artist_quick, explorer.artist_settled, explorer.artist):
        try:
            fetch('nope-speed')
        except LookupError:
            pass
        else:
            raise AssertionError(f'{fetch.__name__} did not say the artist is not there')


# ---------------------------------------------------------------------------
# Home on a start with nothing kept from before
# ---------------------------------------------------------------------------


def test_a_kept_home_is_known_without_asking_youtube(monkeypatch, tmp_path):
    from dannify import account

    monkeypatch.setattr(explorer, '_home_path', tmp_path / 'home_feed.json')
    monkeypatch.setattr(explorer, '_home_running', {})
    monkeypatch.setattr(account, 'is_signed_in', lambda: False)
    with explorer._lock:
        explorer._cache.clear()
    assert explorer.has_kept_home(6) is False
    monkeypatch.setattr(account, 'home', lambda limit=6: [{'title': 'Quick picks', 'items': []}])
    explorer.home_now(6)
    assert explorer.has_kept_home(6) is True
    with explorer._lock:
        explorer._cache.clear()


def test_with_nothing_kept_the_start_asks_for_home_before_anything_else(tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path

    code = (
        'import main\n'
        'from dannify import explorer, innertube, providers\n'
        'order = []\n'
        "innertube.warm = lambda: order.append('warm')\n"
        "providers._ytm = lambda: order.append('client')\n"
        "explorer.home = lambda limit=6: order.append('home')\n"
        "main.providers_warm(True); print(','.join(order)); order.clear()\n"
        "main.providers_warm(False); print(','.join(order))\n"
    )
    env = {**os.environ, 'DANNIFY_DATA_DIR': str(tmp_path)}
    done = subprocess.run([sys.executable, '-c', code], cwd=Path(__file__).resolve().parents[1],
                          capture_output=True, text=True, timeout=120, env=env)
    assert done.returncode == 0, done.stderr[-2000:]
    first, later = done.stdout.split()[-2:]
    assert first == 'home,warm,client'
    assert later == 'warm,client,home'

"""Home: the last good one at once, a new one fetched behind it, one fetch
however many ask, and the marker that browsing shares with the player. Nothing
here reaches the network."""

from __future__ import annotations

import asyncio
import json
import threading
import time

import pytest

from dannify import account, explorer, innertube

ONE = [{'title': 'Quick picks', 'items': [{'type': 'song', 'video_id': 'aaaaaaaaaaa'}]}]
TWO = [{'title': 'Listen again', 'items': [{'type': 'song', 'video_id': 'bbbbbbbbbbb'}]}]


@pytest.fixture(autouse=True)
def _clean(monkeypatch, tmp_path):
    monkeypatch.setattr(explorer, '_home_path', tmp_path / 'home_feed.json')
    monkeypatch.setattr(explorer, '_home_running', {})
    with explorer._lock:
        explorer._cache.clear()
    monkeypatch.setattr(account, 'is_signed_in', lambda: False)
    yield
    with explorer._lock:
        explorer._cache.clear()


def wait_until(check, seconds=3):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.01)
    return False


def test_a_first_start_waits_for_the_feed_and_keeps_it(monkeypatch, tmp_path):
    monkeypatch.setattr(account, 'home', lambda limit=6: ONE)
    assert explorer.home_now() == (ONE, False)
    kept = json.loads((tmp_path / 'home_feed.json').read_text(encoding='utf-8'))
    assert kept['sections'] == ONE and kept['signed_in'] is False


def test_a_later_start_answers_from_what_was_kept_and_fetches_behind_it(monkeypatch):
    monkeypatch.setattr(account, 'home', lambda limit=6: ONE)
    explorer.home_now()
    # A new start: nothing in memory.
    with explorer._lock:
        explorer._cache.clear()
    release = threading.Event()

    def slow(limit=6):
        release.wait(5)
        return TWO

    monkeypatch.setattr(account, 'home', slow)
    started = time.monotonic()
    sections, behind = explorer.home_now()
    assert sections == ONE and behind is True
    assert time.monotonic() - started < 1, 'the network was waited on'
    release.set()
    # The window asks for what was coming.
    assert explorer.home_settled() == TWO
    assert explorer.home_now() == (TWO, False)


def test_one_fetch_however_many_ask(monkeypatch):
    """The start's own warm-up and the window each fetched the whole feed."""

    asked = []
    release = threading.Event()

    def slow(limit=6):
        asked.append(limit)
        release.wait(5)
        return ONE

    monkeypatch.setattr(account, 'home', slow)
    answers = []
    threads = [threading.Thread(target=lambda: answers.append(explorer.home_now())) for _ in range(4)]
    for t in threads:
        t.start()
    assert wait_until(lambda: asked)
    release.set()
    for t in threads:
        t.join(5)
    assert len(asked) == 1 and len(answers) == 4


def test_a_refresh_that_fails_keeps_what_there_is(monkeypatch):
    monkeypatch.setattr(account, 'home', lambda limit=6: ONE)
    explorer.home_now()
    with explorer._lock:
        explorer._cache.clear()

    def down(limit=6):
        raise ConnectionError('no route')

    monkeypatch.setattr(account, 'home', down)
    assert explorer.home_now() == (ONE, True)
    assert explorer.home_settled() == ONE


def test_an_empty_answer_does_not_replace_what_was_kept(monkeypatch):
    monkeypatch.setattr(account, 'home', lambda limit=6: ONE)
    explorer.home_now()
    with explorer._lock:
        explorer._cache.clear()
    monkeypatch.setattr(account, 'home', lambda limit=6: [])
    explorer.home_now()
    assert explorer.home_settled() == ONE


def test_nothing_kept_and_no_way_of_getting_it_fails_for_the_window_to_say_so(monkeypatch):
    def down(limit=6):
        raise ConnectionError('no route')

    monkeypatch.setattr(account, 'home', down)
    with pytest.raises(ConnectionError):
        explorer.home_now()


def test_the_wait_has_an_end(monkeypatch):
    release = threading.Event()
    monkeypatch.setattr(account, 'home', lambda limit=6: release.wait(5) and ONE)
    monkeypatch.setattr(explorer, '_HOME_WAIT', 0.05)
    with pytest.raises(TimeoutError):
        explorer.home_now()
    release.set()


def test_what_was_kept_for_one_account_is_not_shown_to_nobody(monkeypatch):
    monkeypatch.setattr(account, 'home', lambda limit=6: ONE)
    explorer.home_now()
    with explorer._lock:
        explorer._cache.clear()
    monkeypatch.setattr(account, 'is_signed_in', lambda: True)
    assert explorer._kept_home(6) is None


def test_signing_out_forgets_what_was_kept(monkeypatch, tmp_path):
    monkeypatch.setattr(account, 'home', lambda limit=6: ONE)
    explorer.home_now()
    assert (tmp_path / 'home_feed.json').exists()
    explorer.clear_cache()
    assert not (tmp_path / 'home_feed.json').exists()


def test_too_old_is_not_shown(monkeypatch, tmp_path):
    (tmp_path / 'home_feed.json').write_text(
        json.dumps({'ts': time.time() - explorer._HOME_KEPT - 1, 'limit': 6, 'signed_in': False, 'sections': ONE}),
        encoding='utf-8',
    )
    assert explorer._kept_home(6) is None


def test_a_kept_file_that_cannot_be_read_is_nothing_kept(tmp_path):
    (tmp_path / 'home_feed.json').write_text('{nonsense', encoding='utf-8')
    assert explorer._kept_home(6) is None


def test_the_route_says_a_newer_one_is_coming(monkeypatch):
    from dannify.routes.account import home_endpoint

    monkeypatch.setattr(account, 'home', lambda limit=6: ONE)
    explorer.home_now()
    with explorer._lock:
        explorer._cache.clear()
    release = threading.Event()

    def slow(limit=6):
        release.wait(5)
        return TWO

    monkeypatch.setattr(account, 'home', slow)
    answer = asyncio.run(home_endpoint(limit=6, fresh=0))
    assert answer['sections'] == ONE and answer['refreshing'] is True
    release.set()
    answer = asyncio.run(home_endpoint(limit=6, fresh=1))
    assert answer['sections'] == TWO and 'refreshing' not in answer


# --- The marker ---------------------------------------------------------------


def test_browsing_signed_out_shares_the_players_marker(monkeypatch):
    """YouTube Music's whole front page was fetched at every start for this."""

    monkeypatch.setattr(account, '_local', threading.local())
    monkeypatch.setitem(account._state, 'visitor_id', '')
    monkeypatch.setitem(account._state, 'visitor_gen', -1)
    monkeypatch.setitem(account._state, 'cookies', {})
    monkeypatch.setattr(innertube, 'visitor_id', lambda: 'CgSharedMarker')
    fetched = []
    monkeypatch.setattr('ytmusicapi.helpers.get_visitor_id', lambda fn: fetched.append(1) or {'X-Goog-Visitor-Id': 'page'})
    monkeypatch.setattr('ytmusicapi.ytmusic.get_visitor_id', lambda fn: fetched.append(1) or {'X-Goog-Visitor-Id': 'page'})
    client = account.client()
    assert client.base_headers.get('X-Goog-Visitor-Id') == 'CgSharedMarker'
    assert not fetched


def test_a_signed_in_marker_is_kept_with_the_session_and_read_back(monkeypatch, tmp_path):
    from dannify import vault

    monkeypatch.setattr(vault, '_protect', lambda raw: raw)
    monkeypatch.setattr(vault, '_unprotect', lambda raw: raw)
    monkeypatch.setattr(vault, '_atomic_write', lambda path, blob: path.write_bytes(blob))
    state = {
        'cookies': {'__Secure-3PAPISID': 'x'}, 'profile': {}, 'path': tmp_path / 'account.dat', 'gen': 5,
        'visitor_id': 'CgKeptMarker', 'visitor_gen': 5,
    }
    monkeypatch.setattr(account, '_state', state)
    assert account._save()
    state.update(cookies={}, visitor_id='', visitor_gen=-1, gen=9)
    account.init(tmp_path)
    assert state['visitor_id'] == 'CgKeptMarker' and state['visitor_gen'] == state['gen']

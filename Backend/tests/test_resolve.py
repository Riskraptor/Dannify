import socket
import threading
import time

import pytest

from dannify import resolve

ANSWER = [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('142.250.1.1', 443))]
SERVICES = resolve.LOOKUP_SERVICES


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.setattr(resolve, '_known', {})
    monkeypatch.setattr(resolve, 'AGAIN_AFTER', 0)
    # No test here reaches the real services.
    monkeypatch.setattr(resolve, 'LOOKUP_SERVICES', ())
    monkeypatch.setattr(resolve, '_quiet_until', 0.0)


def _lookups(monkeypatch, answers):
    """getaddrinfo answers each of *answers* in turn (an exception is raised)."""

    asked = []

    def fake(*args, **kwargs):
        asked.append(args)
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(resolve, '_original', fake)
    return asked


def test_a_lookup_that_fails_for_a_moment_is_asked_again(monkeypatch):
    asked = _lookups(monkeypatch, [socket.gaierror(7, 'No address associated with hostname'), ANSWER])
    assert resolve.getaddrinfo('music.youtube.com', 443) == ANSWER
    assert len(asked) == 2


def test_a_name_that_answered_before_keeps_its_last_answer_when_lookups_fail(monkeypatch):
    _lookups(monkeypatch, [ANSWER, socket.gaierror(7, 'nope'), socket.gaierror(7, 'nope')])
    assert resolve.getaddrinfo('music.youtube.com', 443) == ANSWER
    assert resolve.getaddrinfo('music.youtube.com', 443) == ANSWER


def test_a_name_never_answered_still_fails(monkeypatch):
    _lookups(monkeypatch, [socket.gaierror(socket.EAI_NONAME, 'unknown')])
    with pytest.raises(socket.gaierror):
        resolve.getaddrinfo('nowhere.invalid', 443)


def test_an_old_answer_is_not_used_forever(monkeypatch):
    _lookups(monkeypatch, [ANSWER, socket.gaierror(7, 'nope'), socket.gaierror(7, 'nope')])
    resolve.getaddrinfo('music.youtube.com', 443)
    monkeypatch.setattr(resolve, 'KEEP_FOR', -1)
    with pytest.raises(socket.gaierror):
        resolve.getaddrinfo('music.youtube.com', 443)


def test_answers_kept_are_bounded(monkeypatch):
    monkeypatch.setattr(resolve, 'KEEP_MOST', 3)
    _lookups(monkeypatch, [ANSWER] * 5)
    for n in range(5):
        resolve.getaddrinfo(f'host{n}.example', 443)
    assert len(resolve._known) == 3


# --- The music's own names, when the network's lookups fail -----------------


class _Answer:
    def __init__(self, rows):
        self.rows = rows

    def raise_for_status(self):
        pass

    def json(self):
        return {'Answer': self.rows}


@pytest.fixture
def services(monkeypatch):
    """The public lookup services, faked: what they were asked is kept."""

    import requests

    monkeypatch.setattr(resolve, 'LOOKUP_SERVICES', SERVICES)
    asked = []

    def fake_get(url, params=None, headers=None, timeout=None):
        asked.append((url, params['name'], params['type']))
        if params['type'] == 'A':
            return _Answer([{'type': 5, 'data': 'cname.example.'}, {'type': 1, 'data': '142.250.1.9'}])
        return _Answer([])

    monkeypatch.setattr(requests, 'get', fake_get)
    return asked


def test_a_music_host_is_asked_over_https_when_the_lookup_fails(monkeypatch, services):
    _lookups(monkeypatch, [socket.gaierror(socket.EAI_NONAME, 'carrier says no')])
    found = resolve.getaddrinfo('rr3---sn-abc.googlevideo.com', 443)
    assert found == [(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, '', ('142.250.1.9', 443))]
    assert {name for _, name, _ in services} == {'rr3---sn-abc.googlevideo.com'}
    # By number, so no lookup is needed to reach it.
    assert all(url.startswith(('https://1.1.1.1/', 'https://8.8.8.8/', 'https://[')) for url, _, _ in services)


def test_a_working_lookup_never_asks_the_services(monkeypatch, services):
    _lookups(monkeypatch, [ANSWER])
    assert resolve.getaddrinfo('music.youtube.com', 443) == ANSWER
    assert services == []


def test_only_the_musics_own_names_ever_go_to_the_services(monkeypatch, services):
    for name in ('github.com', 'dannify.kavangi.co.ke', 'notyoutube.com', 'youtube.com.evil.example', 'localhost'):
        _lookups(monkeypatch, [socket.gaierror(socket.EAI_NONAME, 'unknown')])
        with pytest.raises(socket.gaierror):
            resolve.getaddrinfo(name, 443)
    assert services == []


def test_a_remembered_answer_comes_before_the_services(monkeypatch, services):
    _lookups(monkeypatch, [ANSWER, socket.gaierror(socket.EAI_NONAME, 'no')])
    resolve.getaddrinfo('music.youtube.com', 443)
    assert resolve.getaddrinfo('music.youtube.com', 443) == ANSWER
    assert services == []


def test_a_lookup_that_hangs_is_not_waited_for(monkeypatch, services):
    import threading
    import time

    release = threading.Event()

    def hangs(*args, **kwargs):
        release.wait(5)
        return ANSWER

    monkeypatch.setattr(resolve, '_original', hangs)
    monkeypatch.setattr(resolve, 'LOOKUP_BUDGET', 0.05)
    started = time.monotonic()
    found = resolve.getaddrinfo('music.youtube.com', 443)
    release.set()
    assert time.monotonic() - started < 2
    assert found[0][4][0] == '142.250.1.9'


def test_when_the_services_cannot_be_reached_it_fails_and_stops_asking_for_a_while(monkeypatch):
    import requests

    monkeypatch.setattr(resolve, 'LOOKUP_SERVICES', SERVICES)
    asked = []

    def down(url, **kwargs):
        asked.append(url)
        raise requests.exceptions.ConnectionError('no route')

    monkeypatch.setattr(requests, 'get', down)
    _lookups(monkeypatch, [socket.gaierror(socket.EAI_NONAME, 'no')] * 2)
    with pytest.raises(socket.gaierror):
        resolve.getaddrinfo('music.youtube.com', 443)
    assert resolve.no_way_out() is True
    first = len(asked)
    assert first > 0
    with pytest.raises(socket.gaierror):
        resolve.getaddrinfo('music.youtube.com', 443)
    assert len(asked) == first


def test_an_address_that_is_not_one_is_ignored(monkeypatch, services):
    import requests

    monkeypatch.setattr(requests, 'get', lambda url, **k: _Answer([{'type': 1, 'data': 'not-an-address'}]))
    _lookups(monkeypatch, [socket.gaierror(socket.EAI_NONAME, 'no')])
    with pytest.raises(socket.gaierror):
        resolve.getaddrinfo('music.youtube.com', 443)


def test_with_an_answer_in_hand_a_slow_lookup_is_not_waited_on(monkeypatch):
    """A private DNS on a weak line: every connection a song makes asked it."""

    answer = [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('142.250.0.1', 443))]
    release = threading.Event()
    asked = []

    def slow(*args, **kwargs):
        asked.append(args)
        if len(asked) > 1:
            release.wait(5)
        return answer

    monkeypatch.setattr(resolve, '_original', slow)
    monkeypatch.setattr(resolve, '_known', {})
    assert resolve.getaddrinfo('rr1.googlevideo.com', 443) == answer  # learnt
    started = time.monotonic()
    assert resolve.getaddrinfo('rr1.googlevideo.com', 443) == answer
    assert time.monotonic() - started < resolve.LOOKUP_BUDGET / 2
    release.set()


def test_a_lookup_nothing_can_answer_holds_nothing_up_for_long(monkeypatch):
    release = threading.Event()

    def hung(*args, **kwargs):
        release.wait(5)
        raise socket.gaierror(-2, 'no')

    monkeypatch.setattr(resolve, '_original', hung)
    monkeypatch.setattr(resolve, '_known', {})
    monkeypatch.setattr(resolve, '_from_services', lambda *a: None)
    monkeypatch.setattr(resolve, 'LOOKUP_BUDGET', 0.05)
    monkeypatch.setattr(resolve, 'LAST_WAIT', 0.05)
    with pytest.raises(TimeoutError):
        resolve.getaddrinfo('rr1.googlevideo.com', 443)
    release.set()

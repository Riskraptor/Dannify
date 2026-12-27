"""A song's stream: fast when all is well, and honest and self-mending when not.
Nothing here reaches the network: YouTube and its file servers are stood in for."""

from __future__ import annotations

import socket
import threading
import time

import pytest
import requests

from dannify import innertube, netpool, resolve, streaming

OK_ANSWER = {
    'playabilityStatus': {'status': 'OK'},
    'streamingData': {
        'expiresInSeconds': '21540',
        'adaptiveFormats': [
            {'mimeType': 'audio/mp4; codecs="mp4a.40.2"', 'url': 'https://cdn.example/good', 'itag': 140, 'bitrate': 128000},
        ],
    },
    'videoDetails': {'lengthSeconds': '200'},
}
SAID_NO = {'playabilityStatus': {'status': 'LOGIN_REQUIRED'}}


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(innertube, '_leader', None)
    monkeypatch.setattr(innertube, '_health', {})
    monkeypatch.setattr(innertube, '_health_path', None)
    monkeypatch.setattr(innertube, '_visitor_data', lambda: 'visitor')
    monkeypatch.setattr(innertube, '_validate', lambda url, agent: True)
    monkeypatch.setattr(innertube, '_RACE_AFTER', 0.05)
    monkeypatch.setattr(streaming, '_direct_cache', streaming._BoundedCache(50))
    monkeypatch.setattr(streaming, '_save_direct_cache_async', lambda: None)
    monkeypatch.setattr(streaming, '_keep_a_spare', lambda url: None)
    monkeypatch.setattr(streaming.time, 'sleep', lambda seconds: None)


CLIENTS = ('VISIONOS', 'VISIONOS_1_02', 'ANDROID_VR_1_65_10', 'ANDROID_VR_1_43_32')


# --- Racing the clients -----------------------------------------------------


def test_a_healthy_song_costs_one_request(monkeypatch):
    asked = []

    def player(key, video_id, visitor):
        asked.append(key)
        return OK_ANSWER

    monkeypatch.setattr(innertube, '_player', player)
    entry = innertube.resolve('abcdefghijk')
    assert entry['url'] == 'https://cdn.example/good' and entry['duration'] == 200
    assert asked == ['VISIONOS']


def test_a_stuck_client_does_not_hold_the_song_up(monkeypatch):
    """The first try is stuck on a dead connection: the same client on a new
    one answers, and the song does not wait out the stuck one's time limit."""

    release = threading.Event()
    calls = []

    def player(key, video_id, visitor):
        calls.append(key)
        if len(calls) == 1:
            release.wait(5)
            raise requests.exceptions.ReadTimeout('stuck')
        return OK_ANSWER

    monkeypatch.setattr(innertube, '_player', player)
    started = time.monotonic()
    entry = innertube.resolve('abcdefghijk')
    release.set()
    assert entry is not None
    assert time.monotonic() - started < 2
    assert calls == ['VISIONOS', 'VISIONOS']


def test_a_dropped_connection_is_tried_again_on_a_new_one(monkeypatch):
    calls = []
    dropped = []
    monkeypatch.setattr(netpool, 'drop_idle', lambda: dropped.append(True))

    def player(key, video_id, visitor):
        calls.append(key)
        if len(calls) == 1:
            raise requests.exceptions.ConnectionError('Remote end closed connection without response')
        return OK_ANSWER

    monkeypatch.setattr(innertube, '_player', player)
    assert innertube.resolve('abcdefghijk') is not None
    assert dropped and calls[:2] == ['VISIONOS', 'VISIONOS']


def test_a_client_that_says_no_moves_straight_to_the_next(monkeypatch):
    calls = []

    def player(key, video_id, visitor):
        calls.append(key)
        return SAID_NO if key == 'VISIONOS' else OK_ANSWER

    monkeypatch.setattr(innertube, '_player', player)
    assert innertube.resolve('abcdefghijk')['client'] == 'VISIONOS_1_02'
    # The song's own refusal is not worth asking the same client twice.
    assert calls.count('VISIONOS') == 1
    # And the one that worked goes first next time.
    assert innertube._race_order()[0] == 'VISIONOS_1_02'


def test_notes_tell_no_connection_from_a_refusal(monkeypatch):
    def down(key, video_id, visitor):
        raise requests.exceptions.ConnectionError('no route')

    monkeypatch.setattr(innertube, '_player', down)
    notes = {}
    assert innertube.resolve('abcdefghijk', notes) is None
    assert notes['network'] is not None and notes['answers'] == []

    monkeypatch.setattr(innertube, '_player', lambda *a: {'playabilityStatus': {'status': 'UNPLAYABLE'}})
    notes = {}
    assert innertube.resolve('abcdefghijk', notes) is None
    assert notes.get('network') is None and set(notes['answers']) == {'UNPLAYABLE'}


# --- Connections ------------------------------------------------------------


def test_the_resolver_and_the_stream_share_one_pool():
    assert innertube._http() is streaming._proxy_session() is netpool.session()


def test_a_connection_idle_too_long_is_let_go_before_it_is_used(monkeypatch):
    pool = netpool._FreshPool()
    monkeypatch.setattr(requests.adapters.HTTPAdapter, 'send', lambda self, request, **k: 'sent')

    class Request:
        url = 'https://cdn.example/x'

    # A pool for each server (made, nothing connected).
    cdn = pool.poolmanager.connection_from_url(Request.url)
    other = pool.poolmanager.connection_from_url('https://music.youtube.com/')
    pool.send(Request())
    pool.send(Request())
    assert pool.poolmanager.connection_from_url(Request.url) is cdn
    monkeypatch.setattr(netpool, 'IDLE_FOR', -1)
    pool.send(Request())
    # That server's idle connections are let go; another server's are kept.
    assert pool.poolmanager.connection_from_url(Request.url) is not cdn
    assert pool.poolmanager.connection_from_url('https://music.youtube.com/') is other


def test_a_failure_starts_the_next_try_on_a_new_connection(monkeypatch):
    dropped = []
    monkeypatch.setattr(netpool, 'drop_idle', lambda: dropped.append(True))

    class Answer:
        status_code = 206
        headers: dict = {}
        url = ''

        def close(self):
            pass

    class Session:
        asked = 0

        def get(self, url, **kwargs):
            self.asked += 1
            self.timeout = kwargs['timeout']
            if self.asked == 1:
                raise requests.exceptions.ReadTimeout('forgotten by the carrier')
            return Answer()

    session = Session()
    monkeypatch.setattr(streaming, '_proxy_session', lambda: session)
    assert streaming._http_get_range('https://cdn.example/x', 'bytes=0-').status_code == 206
    assert dropped == [True]
    # The second try has more patience than the first.
    assert session.timeout[1] > streaming._UPSTREAM_FIRST_ANSWER


def test_a_busy_cdn_is_given_another_moment(monkeypatch):
    codes = [503, 429, 206]

    class Answer:
        headers: dict = {}
        url = ''

        def __init__(self, code):
            self.status_code = code

        def close(self):
            pass

    class Session:
        def get(self, url, **kwargs):
            return Answer(codes.pop(0))

    monkeypatch.setattr(streaming, '_proxy_session', lambda: Session())
    assert streaming._http_get_range('https://cdn.example/x', None).status_code == 206


# --- What went wrong --------------------------------------------------------


@pytest.mark.parametrize(
    'exc,reason',
    [
        (requests.exceptions.ConnectTimeout('slow'), streaming.TIMEOUT),
        (requests.exceptions.ReadTimeout('slow'), streaming.TIMEOUT),
        (socket.timeout('timed out'), streaming.TIMEOUT),
        (requests.exceptions.ConnectionError('Connection reset by peer'), streaming.TIMEOUT),
        (requests.exceptions.ConnectionError('[WinError 10051] Network is unreachable'), streaming.OFFLINE),
        (requests.exceptions.ConnectionError('[Errno 101] Network is unreachable'), streaming.OFFLINE),
        (RuntimeError('ERROR: [youtube] abc: Video unavailable'), streaming.UNAVAILABLE),
        (RuntimeError('This video is private. Private video'), streaming.UNAVAILABLE),
        (RuntimeError('Sign in to confirm you are not a bot'), streaming.REFUSED),
        (streaming.StreamFault(streaming.DNS), streaming.DNS),
    ],
)
def test_each_failure_is_told_apart(exc, reason):
    assert streaming.fault_of(exc) == reason


def test_a_failed_lookup_is_dns_unless_there_is_no_way_out_at_all(monkeypatch):
    exc = requests.exceptions.ConnectionError(
        "HTTPSConnectionPool: Max retries exceeded (Caused by NameResolutionError('Failed to resolve'))"
    )
    monkeypatch.setattr(resolve, '_unreachable', False)
    assert streaming.fault_of(exc) == streaming.DNS
    monkeypatch.setattr(resolve, '_unreachable', True)
    assert streaming.fault_of(exc) == streaming.OFFLINE


def test_no_connection_does_not_start_the_full_extractor(monkeypatch):
    def down(video_id, notes=None, **kw):
        notes['network'] = requests.exceptions.ConnectTimeout('no answer')
        return None

    monkeypatch.setattr(innertube, 'resolve', down)
    monkeypatch.setattr(streaming, '_extract_with', lambda *a: pytest.fail('asked the slow way for nothing'))
    with pytest.raises(streaming.StreamFault) as caught:
        streaming._extract_direct('abcdefghijk')
    assert caught.value.reason == streaming.TIMEOUT


def test_a_song_that_is_gone_says_so(monkeypatch):
    def refused(video_id, notes=None, **kw):
        notes['answers'] = ['UNPLAYABLE']
        return None

    def extractor(video_id, chain):
        raise RuntimeError('Requested format is not ready')

    monkeypatch.setattr(innertube, 'resolve', refused)
    monkeypatch.setattr(streaming, '_extract_with', extractor)
    with pytest.raises(streaming.StreamFault) as caught:
        streaming._extract_direct('abcdefghijk')
    assert caught.value.reason == streaming.UNAVAILABLE


# --- An address that has run out mends itself --------------------------------


class _Bytes:
    def __init__(self, code, body=b'', content_range=''):
        self.status_code = code
        self.body = body
        self.headers = {'Content-Range': content_range} if content_range else {}
        self.url = 'https://cdn.example/x'
        self.closed = False

    def iter_content(self, size):
        yield from [self.body[i : i + size] for i in range(0, len(self.body), size)]

    def close(self):
        self.closed = True


def test_a_url_that_expired_is_replaced_before_the_player_hears_of_it(monkeypatch):
    fresh = {'url': 'https://cdn.example/fresh', 'duration': 200, 'acodec': 'mp4a', 'ext': 'm4a', 'ts': time.time()}
    streaming._direct_cache['abcdefghijk'] = {'url': 'https://cdn.example/old', 'duration': 200, 'acodec': 'mp4a', 'ext': 'm4a', 'ts': time.time()}
    monkeypatch.setattr(innertube, 'resolve', lambda *a, **k: dict(fresh))
    asked = []

    def get(url, range_header, timeout=12.0, **k):
        asked.append(url)
        return _Bytes(403) if 'old' in url else _Bytes(206, b'music', 'bytes 0-4/5')

    monkeypatch.setattr(streaming, '_http_get_range', get)
    status, headers, body = streaming.open_proxy('abcdefghijk', 'bytes=0-')
    assert status == 206 and b''.join(body) == b'music'
    assert asked == ['https://cdn.example/old', 'https://cdn.example/fresh']


def test_a_url_that_runs_out_part_way_through_a_song_is_replaced_too(monkeypatch):
    first = _Bytes(206, b'abc', 'bytes 0-5/6')
    fresh = {'url': 'https://cdn.example/fresh', 'duration': 200, 'acodec': 'mp4a', 'ext': 'm4a', 'ts': time.time()}
    monkeypatch.setattr(innertube, 'resolve', lambda *a, **k: dict(fresh))
    asked = []

    def get(url, range_header, timeout=12.0, **k):
        asked.append((url, range_header))
        return _Bytes(403) if url != fresh['url'] else _Bytes(206, b'def', 'bytes 3-5/6')

    monkeypatch.setattr(streaming, '_http_get_range', get)
    assert b''.join(streaming._relay('abcdefghijk', first, 'https://cdn.example/old')) == b'abcdef'
    assert asked == [('https://cdn.example/old', 'bytes=3-5'), (fresh['url'], 'bytes=3-5')]


def test_a_stream_still_refused_after_a_new_address_says_so(monkeypatch):
    fresh = {'url': 'https://cdn.example/fresh', 'duration': 200, 'acodec': 'mp4a', 'ext': 'm4a', 'ts': time.time()}
    monkeypatch.setattr(streaming, '_extract_direct', lambda vid, **k: dict(fresh))
    monkeypatch.setattr(streaming, '_http_get_range', lambda *a, **k: _Bytes(403))
    with pytest.raises(streaming.StreamFault) as caught:
        streaming.open_proxy('abcdefghijk', None)
    assert caught.value.reason == streaming.REFUSED


def test_the_check_mends_an_expired_address(monkeypatch):
    fresh = {'url': 'https://cdn.example/fresh', 'duration': 200, 'acodec': 'mp4a', 'ext': 'm4a', 'ts': time.time()}
    streaming._direct_cache['abcdefghijk'] = {'url': 'https://cdn.example/old', 'duration': 200, 'acodec': 'mp4a', 'ext': 'm4a', 'ts': time.time()}
    monkeypatch.setattr(innertube, 'resolve', lambda *a, **k: dict(fresh))
    monkeypatch.setattr(
        streaming, '_http_get_range',
        lambda url, *a, **k: _Bytes(403) if 'old' in url else _Bytes(206, b'x', 'bytes 0-0/9'),
    )
    assert streaming.check('abcdefghijk') == {'ok': True, 'renewed': True}
    assert streaming._direct_cache['abcdefghijk']['url'] == fresh['url']


def test_the_check_says_why(monkeypatch):
    def down(video_id, **kwargs):
        raise streaming.StreamFault(streaming.OFFLINE)

    monkeypatch.setattr(streaming, '_extract_direct', down)
    assert streaming.check('abcdefghijk') == {'ok': False, 'reason': streaming.OFFLINE}


# --- Warming ----------------------------------------------------------------


def test_a_song_pressed_while_it_warms_waits_for_that_answer(monkeypatch):
    """Hover, then press: one request to YouTube, not two."""

    entered = threading.Event()
    release = threading.Event()
    asked = []
    fresh = {'url': 'https://cdn.example/fresh', 'duration': 200, 'acodec': 'mp4a', 'ext': 'm4a', 'ts': time.time()}

    def slow(video_id, notes=None, **kw):
        asked.append(video_id)
        entered.set()
        release.wait(5)
        return dict(fresh)

    monkeypatch.setattr(innertube, 'resolve', slow)
    streaming.prefetch('abcdefghijk')
    assert entered.wait(5)
    got = []
    play = threading.Thread(target=lambda: got.append(streaming._extract_direct('abcdefghijk')))
    play.start()
    release.set()
    play.join(5)
    assert got and got[0]['url'] == fresh['url']
    assert asked == ['abcdefghijk']


def test_warming_with_no_connection_does_not_start_the_slow_way(monkeypatch):
    finished = threading.Event()

    def down(video_id, notes=None, **kw):
        notes['network'] = requests.exceptions.ConnectTimeout('no')
        finished.set()
        return None

    monkeypatch.setattr(innertube, 'resolve', down)
    monkeypatch.setattr(streaming, '_extract_with', lambda *a: pytest.fail('slow way for nothing'))
    streaming.prefetch('abcdefghijk')
    assert finished.wait(5)
    for _ in range(100):
        if 'abcdefghijk' not in streaming._prefetch_inflight:
            break
        threading.Event().wait(0.01)
    assert 'abcdefghijk' not in streaming._prefetch_inflight


# --- The route ---------------------------------------------------------------


def test_the_route_answers_with_the_reason_in_a_word(monkeypatch):
    import asyncio

    from fastapi import HTTPException

    from dannify.routes import stream as route

    class Request:
        headers: dict = {}

    def ask():
        return asyncio.run(route.stream_endpoint(Request(), video_id='abcdefghijk', url='', t=0.0, force_mp3=0))

    def gone(video_id, range_header=None):
        raise streaming.StreamFault(streaming.UNAVAILABLE)

    monkeypatch.setattr(streaming, 'open_proxy', gone)
    monkeypatch.setattr(streaming, 'open_stream', lambda *a: pytest.fail('no other way would do better'))
    with pytest.raises(HTTPException) as caught:
        ask()
    assert caught.value.status_code == 404 and caught.value.detail == 'unavailable'

    def weak(video_id, range_header=None):
        raise streaming.StreamFault(streaming.TIMEOUT)

    monkeypatch.setattr(streaming, 'open_proxy', weak)
    with pytest.raises(HTTPException) as caught:
        ask()
    assert caught.value.status_code == 502 and caught.value.detail == 'timeout'

    monkeypatch.setattr(streaming, 'check', lambda vid: {'ok': False, 'reason': 'dns'})
    assert asyncio.run(route.stream_check_endpoint(video_id='abcdefghijk')) == {'ok': False, 'reason': 'dns'}

"""Name that song's lookup (recognize.py) and its address (routes/recognize.py),
with the network stood in for: what is asked, what an answer is read as,
no internet told apart from the lookup being down, the owner's switch, and
the fingerprint built as the window's recording grows."""

from __future__ import annotations

import asyncio
import json
import math
import struct

import pytest
import requests
from fastapi import FastAPI

from dannify import control, fingerprint, live, recognize
from dannify.routes import recognize as route

RATE = 16000

FOUND = {
    'matches': [{'id': '1', 'offset': 12.3}],
    'track': {
        'key': '549679333',
        'title': 'Blinding Lights',
        'subtitle': 'The Weeknd',
        'isrc': 'usug11904206',
        'genres': {'primary': 'R&B/Soul'},
        'images': {'coverart': 'https://is1.example/400x400.jpg', 'coverarthq': 'https://is1.example/hq.jpg'},
        'sections': [
            {'type': 'SONG', 'metadata': [
                {'title': 'Album', 'text': 'After Hours'},
                {'title': 'Label', 'text': 'Republic'},
                {'title': 'Released', 'text': '2020'},
            ]},
            {'type': 'LYRICS'},
        ],
    },
}
NOT_FOUND = {'matches': [], 'timestamp': 1, 'tagid': 'x', 'retryms': 3000}


def music_pcm(seconds: float) -> bytes:
    out = []
    phase = 0.0
    notes = [440, 659.25, 880, 1318.5, 2637, 3951]
    for i in range(int(seconds * RATE)):
        n = notes[(int(i / RATE * 4) * 5) % len(notes)]
        phase += 2 * math.pi * n / RATE
        out.append(int(6000 * math.sin(phase) + 2000 * math.sin(2.01 * phase)))
    return struct.pack(f'<{len(out)}h', *out)


class Answer:
    def __init__(self, status=200, body=None, text=None):
        self.status_code = status
        self._body = body
        self._text = text

    def json(self):
        if self._text is not None:
            return json.loads(self._text)
        return self._body


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    recognize._listenings.clear()
    monkeypatch.setattr(live, 'current', lambda: {})
    yield
    recognize._listenings.clear()


# --- Reading an answer -------------------------------------------------------------


def test_reads_the_song():
    got = recognize.parse(FOUND)
    assert got == {
        'title': 'Blinding Lights',
        'artist': 'The Weeknd',
        'album': 'After Hours',
        'year': '2020',
        'cover': 'https://is1.example/hq.jpg',
        'isrc': 'USUG11904206',
        'genre': 'R&B/Soul',
        'key': '549679333',
    }


def test_not_found_is_none():
    assert recognize.parse(NOT_FOUND) is None
    assert recognize.parse({}) is None
    assert recognize.parse({'track': {'title': ''}}) is None


def test_odd_answers_are_read_safely():
    odd = {'track': {'title': 'X', 'subtitle': 5, 'images': 'no', 'sections': ['a', {'metadata': [1, {'title': None}]}],
                     'isrc': 'not one', 'genres': [], 'key': 12}}
    got = recognize.parse(odd)
    assert got['title'] == 'X' and got['artist'] == '' and got['cover'] == '' and got['isrc'] == ''
    assert got['key'] == '12'
    # Only https pictures.
    assert recognize.parse({'track': {'title': 'Y', 'images': {'coverart': 'http://x/y.jpg'}}})['cover'] == ''


# --- Asking --------------------------------------------------------------------------


def test_asks_the_way_the_app_does():
    seen = {}

    def post(url, params, body, headers):
        seen.update(url=url, params=params, body=body, headers=headers)
        return Answer(body=FOUND)

    sig = fingerprint.encode(([fingerprint.Peak(1, 9000, 4000)], [], [], []), 64000)
    got = recognize.lookup(sig, 4.0, 'Africa/Nairobi', post=post)
    assert got['title'] == 'Blinding Lights'
    assert seen['url'].startswith('https://amp.shazam.com/discovery/v5/en/US/android/-/tag/')
    one, two = seen['url'].rsplit('/', 2)[-2:]
    assert len(one) == len(two) == 36 and one != two and one == one.upper()
    assert seen['params']['shazamapiversion'] == 'v3' and seen['params']['sync'] == 'true'
    assert seen['body']['signature']['uri'] == fingerprint.data_uri(sig)
    assert seen['body']['signature']['samplems'] == 4000
    assert seen['body']['timezone'] == 'Africa/Nairobi'
    assert seen['body']['context'] == {} and seen['body']['geolocation'] == {}
    assert seen['headers']['User-Agent'].startswith('Dalvik/')


def test_a_strange_time_zone_is_not_passed_on():
    seen = {}

    def post(url, params, body, headers):
        seen.update(body=body)
        return Answer(body=NOT_FOUND)

    assert recognize.lookup(b'x', 1.0, '../../etc"', post=post) is None
    assert seen['body']['timezone'] == 'Etc/UTC'


def test_no_internet_is_offline(monkeypatch):
    monkeypatch.setattr(recognize, '_reachable', lambda: False)

    def post(*_a):
        raise requests.ConnectionError('no route')

    with pytest.raises(recognize.Offline):
        recognize.lookup(b'x', 4.0, post=post)


def test_internet_but_no_answer_is_unavailable(monkeypatch):
    monkeypatch.setattr(recognize, '_reachable', lambda: True)

    def post(*_a):
        raise requests.Timeout('slow')

    with pytest.raises(recognize.Unavailable):
        recognize.lookup(b'x', 4.0, post=post)


@pytest.mark.parametrize('answer, error', [
    (Answer(429, {}), recognize.Busy),
    (Answer(403, {}), recognize.Unavailable),
    (Answer(500, {}), recognize.Unavailable),
    (Answer(200, text='<html>'), recognize.Unavailable),
    (Answer(200, ['a list']), recognize.Unavailable),
])
def test_a_changed_or_refusing_lookup(answer, error):
    with pytest.raises(error):
        recognize.lookup(b'x', 4.0, post=lambda *_a: answer)


# --- The fingerprint, as the recording grows ---------------------------------------


def test_a_growing_recording_is_taken_in_once():
    pcm = music_pcm(6)
    sig_all, secs, points = recognize.hear('s-one-shot', pcm)
    for n in (RATE * 2 * 2, RATE * 2 * 4 + 1, len(pcm)):
        sig, s, _ = recognize.hear('s-growing', pcm[:n])
    assert sig == sig_all and s == secs == 6.0 and points > 0
    # Only the new part went in at the last send.
    assert recognize._listenings['s-growing'].heard == pcm


def test_a_new_start_starts_again():
    pcm = music_pcm(4)
    recognize.hear('s-new', pcm)
    other = music_pcm(3)[::-1]
    sig, secs, _ = recognize.hear('s-new', other)
    assert secs == pytest.approx(len(other) // 2 // 128 * 128 / RATE)
    fresh = fingerprint.SignatureBuilder()
    fresh.feed_pcm(other)
    assert sig == fresh.signature()


def test_too_much_is_cut_and_few_are_kept():
    pcm = b'\x00\x01' * (recognize.MAX_BYTES // 2 + 5000)
    _, secs, _ = recognize.hear('s-long', pcm)
    assert secs <= recognize.MAX_SECONDS
    for i in range(recognize.SESSIONS + 3):
        recognize.hear(f'session-{i}', b'\x00\x00' * 200)
    assert len(recognize._listenings) == recognize.SESSIONS


# --- The address ------------------------------------------------------------------


def app() -> FastAPI:
    a = FastAPI()
    a.include_router(route.router)
    return a


def call(method: str, query: str, body: bytes = b''):
    application = app()
    scope = {
        'type': 'http', 'http_version': '1.1', 'method': method, 'scheme': 'http',
        'path': '/api/recognize', 'raw_path': b'/api/recognize', 'query_string': query.encode(),
        'root_path': '', 'headers': [(b'host', b'127.0.0.1'), (b'content-length', str(len(body)).encode())],
        'client': ('127.0.0.1', 5000), 'server': ('127.0.0.1', 8765),
    }
    got = {'body': b''}
    sent = False

    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return {'type': 'http.request', 'body': body, 'more_body': False}
        await asyncio.sleep(3600)

    async def send(message):
        if message['type'] == 'http.response.start':
            got['status'] = message['status']
        elif message['type'] == 'http.response.body':
            got['body'] += message.get('body', b'')

    asyncio.run(application(scope, receive, send))
    return got['status'], json.loads(got['body'] or b'null')


@pytest.fixture
def lookups(monkeypatch):
    asked = []
    answers = []

    def post(url, params, body, headers):
        asked.append(body)
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a

    monkeypatch.setattr(recognize, '_post', post)
    monkeypatch.setattr(recognize, '_reachable', lambda: False)
    return asked, answers


def test_sound_on_its_way_is_taken_in(lookups):
    asked, _ = lookups
    status, body = call('POST', 'session=abcdefgh1&ask=0', music_pcm(2))
    assert status == 200 and body == {'seconds': 2.0, 'received': True}
    assert asked == []


def test_found_with_its_catalogue_match(lookups, monkeypatch):
    asked, answers = lookups
    answers.append(Answer(body=FOUND))
    song = {'video_id': 'fHI8X4OXluQ', 'name': 'Blinding Lights', 'artists': ['The Weeknd']}
    wanted = []
    monkeypatch.setattr(recognize, 'match', lambda found: wanted.append(found) or song)
    status, body = call('POST', 'session=abcdefgh2&ask=1&zone=Europe/Berlin', music_pcm(4))
    assert status == 200
    assert body['found'] is True and body['title'] == 'Blinding Lights' and body['artist'] == 'The Weeknd'
    assert body['album'] == 'After Hours' and body['isrc'] == 'USUG11904206' and body['cover'].startswith('https://')
    assert body['match'] == song and body['query'] == 'Blinding Lights The Weeknd' and body['seconds'] == 4.0
    assert wanted[0]['title'] == 'Blinding Lights'
    assert asked[0]['timezone'] == 'Europe/Berlin'
    # Found: the listening is let go.
    assert 'abcdefgh2' not in recognize._listenings


def test_no_match_search_switched_off(lookups, monkeypatch):
    _, answers = lookups
    answers.append(Answer(body=FOUND))
    monkeypatch.setattr(live, 'current', lambda: {'off': {'browse': True}})
    monkeypatch.setattr(recognize, 'match', lambda found: pytest.fail('searched while browsing is off'))
    status, body = call('POST', 'session=abcdefgh3&ask=1', music_pcm(4))
    assert status == 200 and body['found'] is True and body['match'] is None


def test_not_found_then_found_with_more(lookups, monkeypatch):
    asked, answers = lookups
    answers.extend([Answer(body=NOT_FOUND), Answer(body=FOUND)])
    monkeypatch.setattr(recognize, 'match', lambda found: None)
    pcm = music_pcm(8)
    status, body = call('POST', 'session=abcdefgh4&ask=1', pcm[: 4 * RATE * 2])
    assert status == 200 and body == {'seconds': 4.0, 'found': False}
    status, body = call('POST', 'session=abcdefgh4&ask=1', pcm)
    assert status == 200 and body['found'] is True and body['match'] is None
    assert [a['signature']['samplems'] for a in asked] == [4000, 8000]


@pytest.mark.parametrize('failure, status, detail', [
    (requests.ConnectionError('down'), 503, 'offline'),
    (Answer(429, {}), 503, 'busy'),
    (Answer(500, {}), 502, 'unavailable'),
])
def test_failures_are_told_apart(lookups, failure, status, detail):
    _, answers = lookups
    answers.append(failure)
    got, body = call('POST', 'session=abcdefgh5&ask=1', music_pcm(4))
    assert (got, body) == (status, {'detail': detail})


def test_what_is_refused(lookups):
    assert call('POST', 'session=bad&ask=1', music_pcm(2)) == (400, {'detail': 'session'})
    assert call('POST', 'session=abcdefgh6&ask=1', music_pcm(0.5)) == (400, {'detail': 'too_short'})
    status, body = call('POST', 'session=abcdefgh7&ask=0', b'\x00' * (recognize.MAX_BYTES + 70 * 1024))
    assert (status, body) == (413, {'detail': 'too_long'})


def test_silence_is_not_asked_about(lookups):
    asked, _ = lookups
    status, body = call('POST', 'session=abcdefgh8&ask=1', b'\x00\x00' * RATE * 3)
    assert status == 200 and body == {'seconds': 3.0, 'found': False}
    assert asked == []


def test_cancelled_listening_is_let_go(lookups):
    call('POST', 'session=abcdefgh9&ask=0', music_pcm(2))
    assert 'abcdefgh9' in recognize._listenings
    assert call('DELETE', 'session=abcdefgh9') == (200, {'ok': True})
    assert 'abcdefgh9' not in recognize._listenings


# --- The owner's switch -----------------------------------------------------------


def test_on_unless_the_owner_switches_it_off(monkeypatch):
    assert control.FEATURES['recognize'] == ('/api/recognize',)
    assert control.blocked('/api/recognize', 'POST') is None
    monkeypatch.setattr(live, 'current', lambda: {'off': {'recognize': {'text': {'en': 'Back soon'}}}})
    status, body = control.blocked('/api/recognize', 'POST')
    assert status == 403 and body['feature'] == 'recognize' and body['text'] == {'en': 'Back soon'}
    assert 'recognize' in control.status()['off']

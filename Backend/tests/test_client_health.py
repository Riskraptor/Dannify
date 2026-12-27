"""When a player client stops working: the next is tried without the listener
noticing, the one that stopped is set aside and asked again later, a new list
from the signed live file takes over, and a new start remembers all of it.
Nothing here reaches the network."""

from __future__ import annotations

import hashlib
import json
import time

import pytest
import requests

from dannify import innertube, live, signing, streaming, updates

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
SAID_NO = {'playabilityStatus': {'status': 'LOGIN_REQUIRED', 'reason': 'Please sign in'}}
BOT = {'playabilityStatus': {'status': 'LOGIN_REQUIRED', 'reason': 'Sign in to confirm you are not a bot'}}
GONE = {'playabilityStatus': {'status': 'ERROR', 'reason': 'This video is unavailable'}}


class Clock:
    """The time innertube sees, moved by hand."""

    def __init__(self) -> None:
        self.now = 1_800_000_000.0

    def time(self) -> float:
        return self.now


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    monkeypatch.setattr(innertube, '_leader', None)
    monkeypatch.setattr(innertube, '_health', {})
    monkeypatch.setattr(innertube, '_health_path', None)
    monkeypatch.setattr(innertube, '_visitor_data', lambda: 'visitor')
    monkeypatch.setattr(innertube, '_validate', lambda url, agent: True)
    monkeypatch.setattr(innertube, '_RACE_AFTER', 0.05)
    monkeypatch.setattr(innertube, '_live_order', ())
    monkeypatch.setattr(innertube, '_live_clients', {})
    monkeypatch.setattr(innertube, '_live_chains', ())
    monkeypatch.setattr(streaming, '_direct_cache', streaming._BoundedCache(50))
    monkeypatch.setattr(streaming, '_save_direct_cache_async', lambda: None)
    monkeypatch.setattr(streaming, '_keep_a_spare', lambda url: None)
    monkeypatch.setattr(streaming.time, 'sleep', lambda seconds: None)
    monkeypatch.setattr(streaming, '_chain_leader', None)


def answers(monkeypatch, table, calls=None):
    def player(key, video_id, visitor):
        if calls is not None:
            calls.append(key)
        return table.get(key, SAID_NO)

    monkeypatch.setattr(innertube, '_player', player)


# --- Set aside, and asked again later ----------------------------------------


def test_the_order_tried_first_is_the_one_measured_to_work():
    assert innertube._race_order()[:2] == ['VISIONOS', 'VISIONOS_1_02']


def test_a_client_that_stops_working_is_passed_over_from_then_on(monkeypatch):
    calls = []
    answers(monkeypatch, {'VISIONOS_1_02': OK_ANSWER}, calls)
    assert innertube.resolve('aaaaaaaaaaa')['client'] == 'VISIONOS_1_02'
    assert calls == ['VISIONOS', 'VISIONOS_1_02']
    calls.clear()
    assert innertube.resolve('bbbbbbbbbbb')['client'] == 'VISIONOS_1_02'
    # The next song does not pay to find out again.
    assert calls == ['VISIONOS_1_02']
    assert 'VISIONOS' not in innertube._race_order()


def test_it_is_asked_again_later_behind_a_song_and_comes_back(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(innertube.time, 'time', clock.time)
    calls = []
    answers(monkeypatch, {'VISIONOS_1_02': OK_ANSWER}, calls)
    innertube.resolve('aaaaaaaaaaa')
    assert 'VISIONOS' not in innertube._race_order()

    # Its time away is over, and it works again.
    clock.now += innertube._COOL_FIRST + 1
    calls.clear()
    answers(monkeypatch, {'VISIONOS': OK_ANSWER, 'VISIONOS_1_02': OK_ANSWER}, calls)
    assert innertube.resolve('bbbbbbbbbbb')['client'] == 'VISIONOS_1_02'
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and innertube._health_of('VISIONOS').get('until'):
        time.sleep(0.01)
    assert calls.count('VISIONOS') == 1, 'asked once, behind the song'
    assert not innertube._health_of('VISIONOS').get('until')
    # Back on the list, and the one that has been playing keeps its place.
    assert innertube._race_order()[:2] == ['VISIONOS_1_02', 'VISIONOS']


def test_asked_again_and_still_refusing_waits_longer(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(innertube.time, 'time', clock.time)
    answers(monkeypatch, {'VISIONOS_1_02': OK_ANSWER})
    innertube.resolve('aaaaaaaaaaa')
    first = innertube._health_of('VISIONOS')['until'] - clock.now
    assert first == innertube._COOL_FIRST
    clock.now += first + 1
    innertube.resolve('bbbbbbbbbbb')
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and innertube._health_of('VISIONOS')['until'] <= clock.now:
        time.sleep(0.01)
    assert innertube._health_of('VISIONOS')['until'] - clock.now == innertube._COOL_FIRST * 2
    # Never out of the running for good.
    for _ in range(12):
        innertube._note_no('VISIONOS')
    assert innertube._health_of('VISIONOS')['until'] - clock.now == innertube._COOL_MOST


def test_with_every_one_set_aside_a_song_still_asks_the_one_due_back_soonest(monkeypatch):
    for key in innertube._stream_order():
        innertube._note_no(key)
    innertube._note_no('VISIONOS')  # twice, so it is out for longer
    order = innertube._race_order()
    assert len(order) == 1 and order[0] != 'VISIONOS'


# --- What counts against a client, and what does not -------------------------


def test_a_song_nobody_can_play_is_not_held_against_anyone_at_first(monkeypatch):
    answers(monkeypatch, {key: GONE for key in innertube._stream_order()})
    assert innertube.resolve('aaaaaaaaaaa') is None
    assert innertube._race_order()[0] == 'VISIONOS' and len(innertube._race_order()) == 4
    # The same song again and again says nothing new.
    assert innertube.resolve('aaaaaaaaaaa') is None
    assert innertube.resolve('aaaaaaaaaaa') is None
    assert len(innertube._race_order()) == 4


def test_no_song_from_anyone_for_several_songs_is_a_client_problem(monkeypatch):
    answers(monkeypatch, {key: SAID_NO for key in innertube._stream_order()})
    for song in ('aaaaaaaaaaa', 'bbbbbbbbbbb', 'ccccccccccc'):
        assert innertube.resolve(song) is None
    assert len(innertube._race_order()) == 1  # every one set aside


def test_a_dead_line_counts_against_nobody(monkeypatch):
    def down(key, video_id, visitor):
        raise requests.exceptions.ConnectionError('no route')

    monkeypatch.setattr(innertube, '_player', down)
    for song in ('aaaaaaaaaaa', 'bbbbbbbbbbb', 'ccccccccccc', 'ddddddddddd'):
        notes = {}
        assert innertube.resolve(song, notes) is None
        assert notes['network'] is not None
    assert innertube._race_order()[0] == 'VISIONOS' and len(innertube._race_order()) == 4


def test_no_answer_to_the_test_of_an_address_counts_against_nobody(monkeypatch):
    answers(monkeypatch, {key: OK_ANSWER for key in innertube._stream_order()})

    def no_answer(url, agent):
        raise requests.exceptions.ConnectTimeout('no answer')

    monkeypatch.setattr(innertube, '_validate', no_answer)
    notes = {}
    assert innertube.resolve('aaaaaaaaaaa', notes) is None
    assert notes['network'] is not None
    assert len(innertube._race_order()) == 4


def test_nobody_answering_in_time_is_a_dead_line_not_a_reason_for_the_slow_way(monkeypatch):
    import threading

    release = threading.Event()

    def stuck(key, video_id, visitor):
        release.wait(5)
        return None

    monkeypatch.setattr(innertube, '_player', stuck)
    monkeypatch.setattr(innertube, '_RACE_BUDGET', 0.2)
    notes = {}
    try:
        assert innertube.resolve('aaaaaaaaaaa', notes) is None
    finally:
        release.set()
    assert notes.get('network') is not None and not notes['answers']


# --- The proof of an address -------------------------------------------------


def test_a_client_that_has_served_music_is_not_made_to_test_every_address(monkeypatch):
    tested = []
    monkeypatch.setattr(innertube, '_validate', lambda url, agent: tested.append(url) or True)
    answers(monkeypatch, {'VISIONOS': OK_ANSWER})
    # New here: proved first.
    innertube.resolve('aaaaaaaaaaa', prove=False)
    assert len(tested) == 1
    innertube.note_served('VISIONOS')
    # Has served music: the fetch that follows is the proof.
    innertube.resolve('bbbbbbbbbbb', prove=False)
    assert len(tested) == 1
    # Downloads and warming still ask for the proof.
    innertube.resolve('ccccccccccc')
    assert len(tested) == 2


def test_the_trust_runs_out(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(innertube.time, 'time', clock.time)
    innertube.note_served('VISIONOS')
    assert 'VISIONOS' in innertube._trusted()
    clock.now += innertube._TRUST_FOR + 1
    assert 'VISIONOS' not in innertube._trusted()


class _Resp:
    def __init__(self, status, url='https://cdn.example/x'):
        self.status_code = status
        self.url = url
        self.headers = {'Content-Range': 'bytes 0-9/10', 'Content-Length': '10'}

    def close(self):
        pass

    def iter_content(self, size):
        yield b'0123456789'


def test_an_address_refused_when_fetched_sets_its_client_aside_and_the_next_plays(monkeypatch):
    answers(monkeypatch, {'VISIONOS': {**OK_ANSWER, 'streamingData': {'adaptiveFormats': [
        {'mimeType': 'audio/mp4; codecs="mp4a.40.2"', 'url': 'https://cdn.example/refused', 'itag': 140},
    ]}}, 'VISIONOS_1_02': OK_ANSWER})
    innertube.note_served('VISIONOS')  # it had been working
    asked = []

    def fetch(url, range_header, timeout=12.0, **kw):
        asked.append(url)
        return _Resp(403 if url.endswith('refused') else 206, url)

    monkeypatch.setattr(streaming, '_http_get_range', fetch)
    monkeypatch.setattr(streaming, '_http_get_range_once', fetch)
    status, _, gen = streaming.open_proxy('aaaaaaaaaaa', 'bytes=0-')
    assert status == 206 and b''.join(gen) == b'0123456789'
    assert asked == ['https://cdn.example/refused', 'https://cdn.example/good']
    assert 'VISIONOS' not in innertube._race_order()
    assert innertube._race_order()[0] == 'VISIONOS_1_02'
    # And the one that played is believed from now on.
    assert 'VISIONOS_1_02' in innertube._trusted()


def test_an_old_address_refused_says_nothing_about_who_gave_it(monkeypatch):
    """They run out, and are tied to the network they were given on."""

    answers(monkeypatch, {'VISIONOS': OK_ANSWER})
    with streaming._direct_lock:
        streaming._direct_cache['aaaaaaaaaaa'] = {
            'url': 'https://cdn.example/old', 'duration': 200, 'acodec': 'mp4a', 'ext': 'm4a',
            'ts': time.time() - 3600, 'client': 'VISIONOS',
        }

    def fetch(url, range_header, timeout=12.0, **kw):
        return _Resp(403 if url.endswith('old') else 206, url)

    monkeypatch.setattr(streaming, '_http_get_range', fetch)
    status, _, gen = streaming.open_proxy('aaaaaaaaaaa', 'bytes=0-')
    assert status == 206 and b''.join(gen)
    assert 'VISIONOS' in innertube._race_order()


# --- The marker every client needs -------------------------------------------


def test_a_marker_past_its_time_is_used_while_a_new_one_comes_behind(monkeypatch):
    clock = Clock()
    monkeypatch.undo()
    monkeypatch.setattr(innertube.time, 'time', clock.time)
    monkeypatch.setattr(innertube, '_visitor', 'old-marker')
    monkeypatch.setattr(innertube, '_visitor_ts', clock.now - innertube._VISITOR_TTL - 1)
    monkeypatch.setattr(innertube, '_visitor_path', None)
    fetched = []

    class Answer:
        text = '[[1,1,[[[0,0,0,0,0,0,0,0,0,0,0,0,0,"CgNewMarkerThatIsLongEnough"]]]]]'

    class Session:
        def get(self, url, timeout=None):
            fetched.append(url)
            return Answer()

    monkeypatch.setattr(innertube, '_http', lambda: Session())
    assert innertube._visitor_data() == 'old-marker'
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and innertube._visitor != 'CgNewMarkerThatIsLongEnough':
        time.sleep(0.01)
    assert innertube._visitor == 'CgNewMarkerThatIsLongEnough'
    assert fetched[0].startswith('https://music.youtube.com/')


def test_no_new_marker_to_be_had_keeps_the_old_one(monkeypatch):
    clock = Clock()
    monkeypatch.undo()
    monkeypatch.setattr(innertube.time, 'time', clock.time)
    monkeypatch.setattr(innertube, '_visitor', 'old-marker')
    monkeypatch.setattr(innertube, '_visitor_ts', clock.now - innertube._VISITOR_TTL - 1)

    class Session:
        def get(self, url, timeout=None):
            raise requests.exceptions.ConnectionError('no route')

    monkeypatch.setattr(innertube, '_http', lambda: Session())
    assert innertube._visitor_data() == 'old-marker'
    with innertube._visitor_gate:  # the try behind has finished
        pass
    assert innertube._visitor == 'old-marker'


def test_told_to_prove_a_person_is_listening_gets_a_new_marker_and_another_try(monkeypatch):
    seen = []

    def player(key, video_id, visitor):
        seen.append(visitor)
        return OK_ANSWER if visitor == 'fresh' else BOT

    monkeypatch.setattr(innertube, '_player', player)
    state = {'marker': 'stale'}
    monkeypatch.setattr(innertube, '_visitor_data', lambda: state['marker'])

    def renew(in_use):
        state['marker'] = 'fresh'
        return 'fresh'

    monkeypatch.setattr(innertube, '_renew_visitor', renew)
    entry = innertube.resolve('aaaaaaaaaaa')
    assert entry is not None and seen[-1] == 'fresh'


# --- The full extractor ------------------------------------------------------


def test_an_address_the_extractor_finds_that_is_refused_does_not_win(monkeypatch):
    """`mweb` finds an address the file servers refuse: the song then failed,
    with others still to try."""

    answers(monkeypatch, {key: GONE for key in innertube._stream_order()})
    monkeypatch.setattr(innertube, '_visitor_data', lambda: 'visitor')

    class Ydl:
        def __init__(self, opts):
            self.client = opts['extractor_args']['youtube']['player_client'][0]

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def extract_info(self, url, download=False):
            return {'url': f'https://cdn.example/{self.client}', 'duration': 200, 'acodec': 'mp4a', 'ext': 'm4a'}

    monkeypatch.setattr(streaming, 'yt_dlp', type('M', (), {'YoutubeDL': Ydl}))
    monkeypatch.setattr(streaming, '_client_chains', lambda: [['mweb'], ['web_music']])
    monkeypatch.setattr(streaming, '_cookiefile', lambda: None)

    def fetch(url, range_header, timeout=12.0, **kw):
        return _Resp(403 if url.endswith('mweb') else 206, url)

    monkeypatch.setattr(streaming, '_http_get_range_once', fetch)
    entry = streaming._extract_direct('aaaaaaaaaaa')
    assert entry['url'].endswith('web_music')


def test_the_chain_that_worked_goes_first_and_the_live_file_can_replace_them(monkeypatch):
    monkeypatch.setattr(streaming, '_cookiefile', lambda: None)
    assert streaming._client_chains()[0] == ['web_music']
    monkeypatch.setattr(streaming, '_chain_leader', ['tv_simply'])
    assert streaming._client_chains()[0] == ['tv_simply']
    innertube.use_live({'_chains': [['one'], ['two', 'three']]})
    monkeypatch.setattr(streaming, '_chain_leader', None)
    assert streaming._client_chains() == [['one'], ['two', 'three']]
    innertube.use_live({})
    assert streaming._client_chains()[0] == ['web_music']


# --- A new start remembers ---------------------------------------------------


def test_a_new_start_remembers_who_is_set_aside_and_who_leads(monkeypatch, tmp_path):
    monkeypatch.setattr(innertube, '_health_path', tmp_path / 'client_health.json')
    answers(monkeypatch, {'VISIONOS_1_02': OK_ANSWER})
    innertube.resolve('aaaaaaaaaaa')
    innertube.note_served('VISIONOS_1_02')

    monkeypatch.setattr(innertube, '_health', {})
    monkeypatch.setattr(innertube, '_leader', None)
    assert innertube._race_order()[0] == 'VISIONOS'
    innertube._load_health(tmp_path)
    assert innertube._race_order()[0] == 'VISIONOS_1_02'
    assert 'VISIONOS' not in innertube._race_order()
    assert 'VISIONOS_1_02' in innertube._trusted()


def test_a_kept_file_that_cannot_be_read_is_a_clean_start(monkeypatch, tmp_path):
    (tmp_path / 'client_health.json').write_text('{nonsense', encoding='utf-8')
    innertube._load_health(tmp_path)
    assert innertube._race_order()[0] == 'VISIONOS'


# --- A new list from the signed live file ------------------------------------

SECRET = bytes(range(32))  # a key for these tests only
PUBLIC = signing.public_key(SECRET).hex()
NEW_CLIENT = {
    'clientName': 'VISIONOS',
    'clientVersion': '2.0',
    'clientId': '101',
    'userAgent': 'Mozilla/5.0 (a new one)',
    'osName': 'visionOS',
    'osVersion': '27.0',
    'deviceMake': 'Apple',
    'deviceModel': 'RealityDevice14,1',
}


def signed(details: dict) -> tuple[bytes, str]:
    raw = json.dumps(details, indent=2).encode('utf-8')
    return raw, signing.sign(SECRET, signing.statement('live', str(details['version']), hashlib.sha256(raw).hexdigest())).hex()


@pytest.fixture
def _live_file(monkeypatch, tmp_path):
    monkeypatch.setattr(updates, 'PUBLIC_KEY', PUBLIC)
    live._live.clear()
    live._base.clear()
    live._ctl.clear()
    live._listeners.clear()
    live._tick_listeners.clear()
    live._etags.clear()
    live._dir = None
    kept = dict(innertube._clients), dict(innertube._base_clients)
    yield tmp_path
    live._live.clear()
    live._base.clear()
    live._listeners.clear()
    live._dir = None
    innertube._clients, innertube._base_clients = kept
    innertube._live_clients, innertube._live_order, innertube._live_chains = {}, (), ()


def test_a_refreshed_list_reaches_a_running_copy_and_is_used_at_once(monkeypatch, _live_file):
    """As main.py wires it: a signed file arrives, and the next song asks with it."""

    live.on_change(lambda found: innertube.use_live(found.get('clients')))
    asked = []

    def player(key, video_id, visitor):
        asked.append(key)
        return OK_ANSWER

    monkeypatch.setattr(innertube, '_player', player)
    assert innertube.resolve('aaaaaaaaaaa')['client'] == 'VISIONOS'

    raw, sig = signed({'version': 30, 'clients': {'VISIONOS_2': NEW_CLIENT, '_order': ['VISIONOS_2', 'VISIONOS']}})
    found = live.accept(raw, sig, PUBLIC)
    assert found is not None
    live._take(found)
    asked.clear()
    assert innertube.resolve('bbbbbbbbbbb')['client'] == 'VISIONOS_2'
    assert asked == ['VISIONOS_2']
    # What it is sent with is the new identity.
    client = innertube._clients['VISIONOS_2']
    assert innertube._headers(client, 'v')['x-youtube-client-version'] == '2.0'


def test_the_same_name_with_a_new_version_starts_with_a_clean_sheet(monkeypatch):
    kept = dict(innertube._clients), dict(innertube._base_clients)
    try:
        innertube._note_no('VISIONOS')
        assert 'VISIONOS' not in innertube._race_order()
        innertube.use_live({'VISIONOS': NEW_CLIENT})
        assert innertube._race_order()[0] == 'VISIONOS'
    finally:
        innertube.use_live({})
        innertube._clients, innertube._base_clients = kept


def test_an_identity_that_could_not_be_sent_is_not_taken():
    kept = dict(innertube._clients), dict(innertube._base_clients)
    try:
        partial = {k: v for k, v in NEW_CLIENT.items() if k != 'clientId'}
        assert innertube.use_live({'NO_ID': partial}) == 0
        assert 'NO_ID' not in innertube._clients
    finally:
        innertube.use_live({})
        innertube._clients, innertube._base_clients = kept


def test_a_list_leaving_out_the_one_that_led_moves_on(monkeypatch):
    kept = dict(innertube._clients), dict(innertube._base_clients)
    monkeypatch.setattr(innertube, '_leader', 'ANDROID_VR_1_43_32')
    try:
        innertube.use_live({'VISIONOS_2': NEW_CLIENT, '_order': ['VISIONOS_2', 'VISIONOS']})
        assert innertube._leader is None
        assert innertube._race_order() == ['VISIONOS_2', 'VISIONOS']
    finally:
        innertube.use_live({})
        innertube._clients, innertube._base_clients = kept


def test_a_slow_line_is_not_asked_more_and_more_at_once(monkeypatch):
    """Each new client asked sooner than the last answers only makes it slower."""

    import threading

    release = threading.Event()
    asked = []

    def slow(key, video_id, visitor):
        asked.append(time.monotonic())
        release.wait(5)
        return OK_ANSWER

    monkeypatch.setattr(innertube, '_player', slow)
    monkeypatch.setattr(innertube, '_RACE_AFTER', 0.1)
    monkeypatch.setattr(innertube, '_RACE_BUDGET', 1.0)
    try:
        assert innertube.resolve('aaaaaaaaaaa') is None
    finally:
        release.set()
    gaps = [b - a for a, b in zip(asked, asked[1:])]
    assert len(asked) <= 4
    assert gaps == sorted(gaps), gaps


def test_warming_the_slow_way_is_one_at_a_time(monkeypatch):
    """With the fast path's clients gone, a page of rows meant a JS engine each."""

    import threading

    answers(monkeypatch, {key: SAID_NO for key in innertube._stream_order()})
    release = threading.Event()
    slow = []

    def extractor(video_id, chain):
        slow.append(video_id)
        release.wait(5)

    monkeypatch.setattr(streaming, '_extract_with', extractor)
    monkeypatch.setattr(streaming, '_client_chains', lambda: [['web_music']])
    for song in ('aaaaaaaaaaa', 'bbbbbbbbbbb', 'ccccccccccc'):
        streaming.prefetch(song)
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and not slow:
        time.sleep(0.01)
    with streaming._prefetch_inflight_lock:
        pass
    deadline = time.monotonic() + 0.3
    while time.monotonic() < deadline:
        time.sleep(0.01)
    release.set()
    assert len(slow) == 1


def test_an_old_address_working_does_not_clear_a_client_set_aside(monkeypatch):
    """They go on working long after the client stopped giving new ones."""

    answers(monkeypatch, {'VISIONOS_1_02': OK_ANSWER})
    innertube._note_no('VISIONOS')
    with streaming._direct_lock:
        streaming._direct_cache['aaaaaaaaaaa'] = {
            'url': 'https://cdn.example/old', 'duration': 200, 'acodec': 'mp4a', 'ext': 'm4a',
            'ts': time.time() - 3600, 'client': 'VISIONOS',
        }
    monkeypatch.setattr(streaming, '_http_get_range', lambda url, rng, timeout=12.0, **kw: _Resp(206, url))
    status, _, gen = streaming.open_proxy('aaaaaaaaaaa', 'bytes=0-')
    assert status == 206 and b''.join(gen)
    assert 'VISIONOS' not in innertube._race_order()

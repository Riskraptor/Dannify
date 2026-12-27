"""The owner's hand on every copy (control.py): a pause that stops it all, parts
switched off, the update source moved; all of it only from a signed live
file, and none of it undone by deleting or putting back a file."""

import hashlib
import io
import json
import sys
import time
import urllib.error

import pytest

from dannify import api, control, live, signing, updates
from dannify.routes import downloads

SECRET = bytes(range(32))  # a key for these tests only
PUBLIC = signing.public_key(SECRET).hex()


def signed(details: dict) -> tuple[bytes, str]:
    raw = json.dumps(details, indent=2).encode('utf-8')
    digest = hashlib.sha256(raw).hexdigest()
    return raw, signing.sign(SECRET, signing.statement('live', str(details['version']), digest)).hex()


def take(details: dict) -> None:
    raw, sig = signed(details)
    found = live.accept(raw, sig, PUBLIC)
    assert found is not None
    live._take(found)


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    monkeypatch.setattr(updates, 'PUBLIC_KEY', PUBLIC)
    monkeypatch.setattr(control, '_version', '4.16.0')
    monkeypatch.setattr(control, '_platform', 'android')
    monkeypatch.setattr(control, '_data_dir', None)
    monkeypatch.setattr(control, '_halt', [])
    monkeypatch.setattr(control, '_was', {'stopped': False, 'downloads_off': False, 'repo': None})
    live._live.clear()
    live._listeners.clear()
    live._tick_listeners.clear()
    live._etags.clear()
    live._seen.update({'version': 0, 'heard': 0.0, 'pause': None, 'server': 0.0, 'high': 0.0, 'ran': 0.0, 'first': 0.0, 'base': 0, 'ctl': 0})
    live._base.clear()
    live._ctl.clear()
    monkeypatch.setattr(live, '_dir', None)
    monkeypatch.setattr(live, '_last_try', 0.0)
    yield
    live._live.clear()
    live._listeners.clear()
    live._tick_listeners.clear()
    live._seen.update({'version': 0, 'heard': 0.0, 'pause': None, 'server': 0.0, 'high': 0.0, 'ran': 0.0, 'first': 0.0, 'base': 0, 'ctl': 0})
    live._base.clear()
    live._ctl.clear()


# --- The pause ---------------------------------------------------------------


def test_a_pause_stops_everything_but_what_says_so_and_updates():
    take({'version': 3, 'pause': {'id': 'security-1', 'text': {'en': 'Back soon'}}})
    status, body = control.blocked('/api/library')
    assert status == 503 and body == {'detail': 'paused', 'pause': {'id': 'security-1', 'text': {'en': 'Back soon'}}}
    for path in ('/api/stream', '/downloads/a.mp3', '/opened/x', '/cover', '/list', '/api/download/url', '/api/settings/update'):
        assert control.blocked(path, 'POST') is not None, path
    for path in ('/api/live', '/api/version', '/api/update/check', '/api/update/download', '/api/client-error'):
        assert control.blocked(path) is None, path
    assert control.blocked('/api/settings', 'GET') is None, 'the window needs its theme and language'
    assert control.blocked('/api/settings', 'POST') is not None
    # The interface itself, to say so.
    for path in ('/', '/index.html', '/assets/index-abc.js'):
        assert control.blocked(path) is None, path


def test_a_pause_for_some_versions_platforms_or_until_a_time():
    take({'version': 3, 'pause': {'id': 'p', 'versions': {'from': '4.16.0', 'to': '4.16.2'}}})
    assert control.paused() is not None
    control._version = '4.16.3'
    assert control.paused() is None, 'after the range'
    control._version = '4.15.0'
    assert control.paused() is None, 'before the range'

    control._version = '4.16.0'
    take({'version': 4, 'pause': {'id': 'p', 'platforms': ['windows']}})
    assert control.paused() is None, 'another platform'
    take({'version': 5, 'pause': {'id': 'p', 'until': 2000}})
    assert control.paused(now=1000) == {'id': 'p', 'text': {}, 'until': 2000}
    assert control.paused(now=3000) is None, 'over by itself'


def test_old_copies_ignore_unknown_fields_and_a_bare_pause_still_counts():
    take({'version': 2, 'pause': True})
    assert control.paused() == {'id': 'paused', 'text': {}}


# --- Parts switched off --------------------------------------------------------


def test_a_part_switched_off_is_refused_and_nothing_else_is():
    take({'version': 3, 'off': {'downloads': {'text': {'en': 'Back tomorrow'}}, 'lyrics_publish': {}, 'nonsense': {}}})
    status, body = control.blocked('/api/download/batch', 'POST')
    assert status == 403 and body == {'detail': 'switched_off', 'feature': 'downloads', 'text': {'en': 'Back tomorrow'}}
    assert control.blocked('/api/lyrics/publish', 'POST')[1]['feature'] == 'lyrics_publish'
    assert control.blocked('/api/lyrics') is None, 'the rest of lyrics still works'
    assert control.blocked('/api/library') is None
    assert control.blocked('/api/queue', 'DELETE') is None, 'stopping downloads always works'
    assert control.switched_off() == {'downloads': {'text': {'en': 'Back tomorrow'}}, 'lyrics_publish': {'text': {}}}
    assert not control.allows('downloads') and control.allows('streaming')


def test_switches_as_a_list_and_scoped_like_a_pause():
    take({'version': 3, 'off': ['streaming', 'account']})
    assert set(control.switched_off()) == {'streaming', 'account'}
    with pytest.raises(control.SwitchedOff) as refused:
        control.require('account')
    assert str(refused.value) == 'switched_off' and refused.value.feature == 'account'
    take({'version': 4, 'off': {'streaming': {'platforms': ['windows']}}})
    assert control.switched_off() == {}


def test_while_paused_a_switched_off_update_stays_off():
    take({'version': 3, 'pause': {'id': 'p'}, 'off': {'updates': {}}})
    assert control.blocked('/api/update/check') is None
    assert control.blocked('/api/update/download', 'POST')[0] == 403


def test_signing_in_is_refused_while_the_account_is_off():
    from dannify import account

    take({'version': 3, 'off': {'account': {}}})
    with pytest.raises(control.SwitchedOff):
        account.sign_in({'SAPISID': 'x'})


def test_downloads_stop_where_they_are_and_stay_listed(monkeypatch):
    jobs = {
        'a': {'song': {'name': 'A'}, 'status': 'downloading', 'progress': 40, 'message': '', 'filename': None},
        'b': {'song': {'name': 'B'}, 'status': 'queued', 'progress': 0, 'message': '', 'filename': None},
        'c': {'song': {'name': 'C'}, 'status': 'done', 'progress': 100, 'message': '', 'filename': 'c.mp3'},
    }
    monkeypatch.setattr(api.state, 'download_jobs', jobs)
    monkeypatch.setattr(api.state, 'loop', None)
    events = {'a': downloads.threading.Event(), 'b': downloads.threading.Event()}
    monkeypatch.setattr(downloads, '_cancels', events)
    control.on_halt(downloads.halt)

    take({'version': 3, 'off': {'downloads': {}}})
    control._changed()
    assert [jobs[k]['status'] for k in 'abc'] == ['error', 'error', 'done']
    assert jobs['a']['message'] == downloads.HALTED
    assert all(ev.is_set() for ev in events.values())

    # Said once: nothing more is stopped on the next look.
    jobs['a']['status'] = 'downloading'
    control._changed()
    assert jobs['a']['status'] == 'downloading'


# --- Not undone on the machine ------------------------------------------------


def test_deleting_the_kept_file_does_not_end_a_pause(tmp_path, monkeypatch):
    raw, sig = signed({'version': 7, 'pause': {'id': 'p', 'text': 'Back soon'}})
    (tmp_path / live.NAME).write_bytes(raw)
    (tmp_path / (live.NAME + signing.SIGNATURE_SUFFIX)).write_text(sig)
    live.init(tmp_path)
    assert control.paused()['id'] == 'p'

    (tmp_path / live.NAME).unlink()
    live._live.clear()
    live.init(tmp_path)
    assert control.paused()['id'] == 'p', 'held from the high-water mark'

    # An older signed file put back in its place is not believed either.
    old_raw, old_sig = signed({'version': 6})
    (tmp_path / live.NAME).write_bytes(old_raw)
    (tmp_path / (live.NAME + signing.SIGNATURE_SUFFIX)).write_text(old_sig)
    live._live.clear()
    live.init(tmp_path)
    assert control.paused()['id'] == 'p'

    # Only a newer signed file ends it.
    new_raw, new_sig = signed({'version': 8})

    def fake(request, timeout=0):
        return io.BytesIO(new_sig.encode() if request.full_url.endswith(signing.SIGNATURE_SUFFIX) else new_raw)

    monkeypatch.setattr(live.urllib.request, 'urlopen', fake)
    assert live.refresh() is True
    assert control.paused() is None


def test_a_rolled_back_file_is_refused_when_fetched(tmp_path, monkeypatch):
    live.init(tmp_path)
    take({'version': 9, 'pause': {'id': 'p'}})
    live._live.clear()
    old_raw, old_sig = signed({'version': 4})

    def fake(request, timeout=0):
        return io.BytesIO(old_sig.encode() if request.full_url.endswith(signing.SIGNATURE_SUFFIX) else old_raw)

    monkeypatch.setattr(live.urllib.request, 'urlopen', fake)
    assert live.refresh() is False


# --- Fetching ----------------------------------------------------------------


class _Answer(io.BytesIO):
    def __init__(self, data, etag=''):
        super().__init__(data)
        self.headers = {'ETag': etag} if etag else {}


def test_an_unchanged_file_costs_a_304_and_still_counts_as_heard(tmp_path, monkeypatch):
    raw, sig = signed({'version': 3})
    asked = []

    def fake(request, timeout=0):
        asked.append((request.full_url, request.headers.get('If-none-match')))
        if request.full_url.endswith(signing.SIGNATURE_SUFFIX):
            return _Answer(sig.encode())
        if request.headers.get('If-none-match') == '"v3"':
            raise urllib.error.HTTPError(request.full_url, 304, 'Not Modified', {}, None)
        return _Answer(raw, '"v3"')

    monkeypatch.setattr(live.urllib.request, 'urlopen', fake)
    live.init(tmp_path)
    assert live.refresh() is True
    first_heard = live.last_heard()
    asked.clear()
    monkeypatch.setattr(live.time, 'time', lambda: first_heard + 600)
    assert live.refresh() is False
    main = [a for a in asked if '/control/' not in a[0]]
    assert len(main) == 1 and main[0][1] == '"v3"', 'one small request, no signature'
    assert live.last_heard() == first_heard + 600


def test_a_mirror_answers_when_github_cannot(tmp_path, monkeypatch):
    raw, sig = signed({'version': 3, 'notice': {'id': 'n', 'text': 'hi'}})

    def fake(request, timeout=0):
        if 'raw.githubusercontent.com' in request.full_url:
            raise OSError('blocked here')
        return _Answer(sig.encode() if request.full_url.endswith(signing.SIGNATURE_SUFFIX) else raw)

    monkeypatch.setattr(live.urllib.request, 'urlopen', fake)
    live.init(tmp_path)
    assert live.refresh() is True
    assert live.status('4.16.0')['notice']['id'] == 'n'


def test_sources_named_by_the_file_and_a_moved_repository(monkeypatch):
    take({'version': 3, 'sources': ['https://dannify.example/live.json', 'http://plain.example/x', 7],
          'updates': {'repo': 'Owner/Elsewhere'}})
    got = live.sources()
    assert got[0] == f'{live.LIVE_SITE}/live.json', 'the live site first'
    assert got[1] == 'https://raw.githubusercontent.com/Owner/Elsewhere/main/config/live.json'
    assert got[2] == f'https://raw.githubusercontent.com/{updates.DEFAULT_REPO}/main/config/live.json'
    assert 'https://dannify.example/live.json' in got
    assert not any('plain.example' in u for u in got), 'https only'
    assert got[-1].startswith('https://cdn.jsdelivr.net/gh/')


def test_after_a_move_the_original_repository_can_still_take_it_back(tmp_path, monkeypatch):
    live.init(tmp_path)
    take({'version': 3, 'updates': {'repo': 'Owner/Elsewhere'}})
    moved_raw, moved_sig = signed({'version': 3, 'updates': {'repo': 'Owner/Elsewhere'}})
    back_raw, back_sig = signed({'version': 4})

    def fake(request, timeout=0):
        url = request.full_url
        raw, sig = (moved_raw, moved_sig) if 'Owner/Elsewhere' in url else (back_raw, back_sig)
        return _Answer(sig.encode() if url.endswith(signing.SIGNATURE_SUFFIX) else raw)

    monkeypatch.setattr(live.urllib.request, 'urlopen', fake)
    assert live.refresh() is True
    assert control.update_repo() is None, 'the original repository said so, and it is newer'


# --- Where updates come from ------------------------------------------------------


def test_a_signed_move_of_the_update_source_binds_even_a_shipped_copy(monkeypatch):
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    assert updates.repo() == updates.DEFAULT_REPO
    take({'version': 3, 'updates': {'repo': 'Owner/Elsewhere', 'page': 'https://dannify.example/get'}})
    assert updates.repo() == 'Owner/Elsewhere'
    assert updates.site_url() == 'https://dannify.example/get'
    take({'version': 4, 'updates': {'repo': '../../etc', 'page': 'javascript:alert(1)'}})
    assert updates.repo() == updates.DEFAULT_REPO
    assert updates.site_url() == updates.SITE_URL


def test_a_move_forgets_the_last_check_and_tells_the_phone(tmp_path, monkeypatch):
    monkeypatch.setattr(control, '_data_dir', tmp_path)
    updates._cache.update({'at': time.time(), 'result': {'available': False}, 'tried': 0.0})
    take({'version': 3, 'updates': {'repo': 'Owner/Elsewhere'}})
    control._changed()
    assert updates._cache['result'] is None
    assert (tmp_path / 'update-source.txt').read_text() == 'Owner/Elsewhere'
    take({'version': 4})
    control._changed()
    assert not (tmp_path / 'update-source.txt').exists()


# --- The lease ------------------------------------------------------------------


def test_a_copy_that_has_not_heard_for_too_long_stops_until_it_does():
    take({'version': 3, 'lease': {'days': 30}, 'signed_at': 1_000_000})
    live._seen['heard'] = 2_000_000
    assert control.paused(now=2_000_000 + 29 * 86400) is None
    out = control.paused(now=2_000_000 + 31 * 86400)
    assert out['id'] == 'lease' and out['days'] == 30
    # A clock set back to before the last answer is not a way round it.
    assert control.paused(now=2_000_000 - 3 * 86400)['id'] == 'lease'
    # Never heard at all: it has to connect once.
    live._seen['heard'] = 0
    assert control.paused(now=2_000_000)['id'] == 'lease'


def test_no_lease_for_a_copy_that_keeps_nothing():
    take({'version': 3})
    assert control.paused(now=10**10) is None


def test_a_lease_is_built_in_and_only_the_file_turns_it_off(monkeypatch, tmp_path):
    monkeypatch.setattr(live, '_dir', tmp_path)
    take({'version': 3})
    live._seen['heard'] = 2_000_000
    assert control.paused(now=2_000_000 + (control.DEFAULT_LEASE_DAYS - 1) * 86400) is None
    assert control.paused(now=2_000_000 + (control.DEFAULT_LEASE_DAYS + 1) * 86400)['id'] == 'lease'
    take({'version': 4, 'lease': {'days': 0}})
    assert control.paused(now=2_000_000 + 400 * 86400) is None


def test_a_stopped_or_turned_back_clock_gains_nothing(monkeypatch, tmp_path):
    monkeypatch.setattr(live, '_dir', tmp_path)
    take({'version': 3, 'lease': {'days': 30}})
    live._seen.update({'heard': 2_000_000.0, 'high': 2_000_000.0})
    # The clock kept a day after the last answer, while the app ran for a
    # month of hours: the hours count.
    live._seen['ran'] = 31 * 86400
    assert control.paused(now=2_000_000 + 86400)['id'] == 'lease'
    live._seen['ran'] = 0
    # Turned back from the latest it ever showed: stopped, and told why.
    live._seen['high'] = 2_000_000 + 20 * 86400
    out = control.paused(now=2_000_000 + 2 * 86400)
    assert out['id'] == 'lease' and out['clock'] is True
    # Behind the time the answering server gave, though never shown here.
    live._seen.update({'high': 2_000_000.0, 'server': 2_000_000 + 10 * 86400})
    assert control.paused(now=2_000_000 + 86400)['clock'] is True


def test_the_running_time_is_counted_by_a_clock_that_only_goes_forward(monkeypatch, tmp_path):
    monkeypatch.setattr(live, '_dir', tmp_path)
    ticks = iter([1000.0, 1000.0 + 600, 1000.0 + 600 + 10 * live.EVERY])
    monkeypatch.setattr(live.time, 'monotonic', lambda: next(ticks))
    monkeypatch.setattr(live, '_last_mono', None)
    live.note_running()
    live.note_running()
    assert live._seen['ran'] == 600
    live.note_running()  # asleep for hours in between: one look's worth at most
    assert live._seen['ran'] == 600 + 2 * live.EVERY
    assert live._seen['high'] > 0
    live._heard(server=1234.0)
    assert live._seen['ran'] == 0 and live._seen['server'] == 1234.0


def test_a_new_copy_has_a_few_days_to_connect_but_a_used_one_deleting_its_memory_has_none(monkeypatch, tmp_path):
    new = tmp_path / 'new'
    new.mkdir()
    monkeypatch.setattr(live, '_dir', new)
    live._read_seen()
    first = live._seen['first']
    assert first > 0
    take({'version': 3})
    assert control.paused(now=first + 86400) is None
    assert control.paused(now=first + (control.FIRST_DAYS + 1) * 86400)['id'] == 'lease'

    used = tmp_path / 'used'
    used.mkdir()
    (used / 'settings.json').write_text('{}', encoding='utf-8')
    # Files made at this start do not make a copy used; a day-old one does.
    monkeypatch.setattr(live, '_dir', used)
    live._read_seen()
    assert live._seen['first'] > 0
    import os
    old = time.time() - 86400
    os.utime(used / 'settings.json', (old, old))
    live._read_seen()
    assert live._seen['first'] == 0
    assert control.paused(now=time.time())['id'] == 'lease'


def test_with_fresh_only_a_file_signed_within_the_lease_counts_as_an_answer():
    lease = {'days': 30, 'fresh': True}
    assert live._fresh_enough({'lease': lease, 'signed_at': 1_000_000}, 1_000_000 + 29 * 86400)
    assert not live._fresh_enough({'lease': lease, 'signed_at': 1_000_000}, 1_000_000 + 31 * 86400)
    assert not live._fresh_enough({'lease': lease}, 1_000_000), 'unsigned in time: not fresh'
    assert live._fresh_enough({'lease': {'days': 30}, 'signed_at': 1}, 10**10), 'not asked for'


# --- What the window is told --------------------------------------------------


def test_the_window_hears_the_pause_and_the_switches():
    take({'version': 3, 'pause': {'id': 'p', 'text': {'en': 'x', 'fr': 'y'}}, 'off': {'share': {}}})
    assert control.status() == {
        'pause': {'id': 'p', 'text': {'en': 'x', 'fr': 'y'}}, 'upcoming': None,
        'off': {'share': {'text': {}}}, 'welcome': None, 'limits': control.DEFAULT_LIMITS,
    }



def test_the_gateway_answers_for_the_owner(monkeypatch):
    import asyncio

    from fastapi import FastAPI

    from dannify import gateway

    app = FastAPI()

    @app.get('/api/library')
    def _library():
        return {'songs': []}

    @app.get('/api/live')
    def _live():
        return {'ok': True}

    gateway.install(app)
    monkeypatch.setattr(api.state, 'auth_token', '')

    def get(path):
        scope = {
            'type': 'http', 'http_version': '1.1', 'method': 'GET', 'scheme': 'http',
            'path': path, 'raw_path': path.encode(), 'query_string': b'', 'root_path': '',
            'headers': [(b'host', b'127.0.0.1:8765')],
            'client': ('127.0.0.1', 5000), 'server': ('127.0.0.1', 8765),
        }
        got = {'body': b''}

        async def receive():
            return {'type': 'http.request', 'body': b'', 'more_body': False}

        async def send(message):
            if message['type'] == 'http.response.start':
                got['status'] = message['status']
                got['headers'] = {k.decode(): v.decode() for k, v in message['headers']}
            elif message['type'] == 'http.response.body':
                got['body'] += message.get('body', b'')

        asyncio.run(app(scope, receive, send))
        return got

    assert get('/api/library')['status'] == 200

    take({'version': 3, 'pause': {'id': 'p', 'text': 'Back soon'}})
    got = get('/api/library')
    assert got['status'] == 503 and json.loads(got['body'])['pause']['id'] == 'p'
    assert got['headers']['cache-control'] == 'no-store'
    assert get('/api/live')['status'] == 200

    take({'version': 4, 'off': {'browse': {}}})
    assert get('/api/library')['status'] == 200


# --- Listening rooms ------------------------------------------------------------


def test_rooms_go_through_the_built_in_relay_unless_the_file_names_others(monkeypatch):
    monkeypatch.delenv('DANNIFY_ROOMS_URL', raising=False)
    assert control.room_servers() == list(control.ROOM_SERVERS)
    take({'version': 3, 'rooms': {'servers': ['wss://rooms.example/ws', 'ws://plain.example/ws', 5]}})
    assert control.room_servers() == ['wss://rooms.example/ws'], 'secure ones only'
    take({'version': 4, 'rooms': {'servers': ['http://nope']}})
    assert control.room_servers() == list(control.ROOM_SERVERS)


def test_a_copy_from_source_can_use_a_relay_on_this_machine(monkeypatch):
    monkeypatch.setenv('DANNIFY_ROOMS_URL', 'ws://127.0.0.1:8790/ws')
    assert control.room_servers() == ['ws://127.0.0.1:8790/ws']
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    assert control.room_servers() == list(control.ROOM_SERVERS), 'never a shipped one'
    monkeypatch.setenv('DANNIFY_ROOMS_URL', 'ws://evil.example/ws')
    monkeypatch.setattr(sys, 'frozen', False, raising=False)
    assert control.room_servers() == list(control.ROOM_SERVERS)


def test_rooms_can_be_switched_off():
    take({'version': 3, 'off': {'rooms': {'text': {'en': 'Back next week'}}}})
    assert control.blocked('/api/rooms/config')[1]['feature'] == 'rooms'


def test_devices_can_be_switched_off_and_a_command_is_still_answered():
    take({'version': 3, 'off': {'devices': {'text': {'en': 'Back next week'}}}})
    assert control.switched_off() == {'devices': {'text': {'en': 'Back next week'}}}
    assert control.blocked('/api/devices/pair/open', 'POST')[1]['feature'] == 'devices'
    assert control.blocked('/api/devices/pair/join', 'POST')[1]['feature'] == 'devices'
    # The window still answers another device ('off') and can leave.
    for path in ('/api/devices', '/api/devices/send', '/api/devices/leave', '/api/devices/attach'):
        assert control.blocked(path, 'POST') is None, path


# --- The owner's site: its own key, its own file -------------------------------

CONTROL_SECRET = bytes(range(32, 64))  # a control key for these tests only
CONTROL_PUBLIC = signing.public_key(CONTROL_SECRET).hex()


def signed_control(details: dict, secret: bytes = CONTROL_SECRET) -> tuple[bytes, str]:
    raw = json.dumps(details).encode('utf-8')
    digest = hashlib.sha256(raw).hexdigest()
    return raw, signing.sign(secret, signing.statement('live-control', str(details['version']), digest)).hex()


def take_control(details: dict, secret: bytes = CONTROL_SECRET) -> dict:
    raw, sig = signed_control(details, secret)
    found = live.accept(raw, sig, '', control_keys=live.control_keys())
    assert found is not None
    live._take(found)
    return found


def test_the_owner_s_site_can_pause_but_never_move_updates(monkeypatch):
    monkeypatch.setattr(live, 'CONTROL_KEYS', (CONTROL_PUBLIC,))
    take({'version': 3, 'updates': {'repo': 'Riskraptor/Dannify'}, 'rooms': {'servers': ['wss://a.example/ws']}})
    found = take_control({
        'version': 4, 'pause': {'id': 'p', 'text': 'Back soon'},
        'updates': {'repo': 'evil/repo'}, 'sources': ['https://evil.example/x'], 'rooms': {'servers': ['wss://evil.example/ws']},
    })
    assert 'updates' not in found and 'sources' not in found and 'rooms' not in found
    now = live.current()
    assert control.paused()['id'] == 'p'
    assert now['updates'] == {'repo': 'Riskraptor/Dannify'} and now['rooms']['servers'] == ['wss://a.example/ws']


def test_the_newer_file_says_what_the_switches_are(monkeypatch):
    monkeypatch.setattr(live, 'CONTROL_KEYS', (CONTROL_PUBLIC,))
    take({'version': 3})
    take_control({'version': 4, 'pause': {'id': 'p'}, 'off': ['downloads']})
    assert control.paused()['id'] == 'p' and 'downloads' in control.switched_off()
    # A newer release-key file has the last word, pause and switches included.
    take({'version': 5, 'notice': {'id': 'n', 'text': 'hi'}})
    assert control.paused() is None and control.switched_off() == {}
    # An older control file does not take it back.
    take_control({'version': 4, 'pause': {'id': 'old'}})
    assert control.paused() is None


def test_a_control_key_is_believed_only_while_the_release_file_allows(monkeypatch):
    monkeypatch.setattr(live, 'CONTROL_KEYS', (CONTROL_PUBLIC,))
    raw, sig = signed_control({'version': 2, 'pause': {'id': 'x'}}, secret=bytes(range(64, 96)))
    assert live.accept(raw, sig, '', control_keys=live.control_keys()) is None, 'another key'
    raw, sig = signed_control({'version': 2, 'pause': {'id': 'x'}})
    assert live.accept(raw, sig, PUBLIC) is None, 'not a release-key file'
    # The release key revokes it, with no update.
    take({'version': 3, 'control_keys': []})
    assert live.accept(raw, sig, '', control_keys=live.control_keys()) is None


def test_the_owner_s_file_is_fetched_kept_and_taken_again_at_start(tmp_path, monkeypatch):
    monkeypatch.setattr(live, 'CONTROL_KEYS', (CONTROL_PUBLIC,))
    base_raw, base_sig = signed({'version': 3})
    ctl_raw, ctl_sig = signed_control({'version': 6, 'pause': {'id': 'site'}})

    def fake(request, timeout=0):
        url = request.full_url
        control_file = '/control/' in url
        if url.endswith(signing.SIGNATURE_SUFFIX):
            return _Answer((ctl_sig if control_file else base_sig).encode())
        return _Answer(ctl_raw if control_file else base_raw)

    monkeypatch.setattr(live.urllib.request, 'urlopen', fake)
    live.init(tmp_path)
    assert live.refresh() is True
    assert control.paused()['id'] == 'site'
    assert (tmp_path / live.CONTROL_NAME).exists()
    # As after a restart, offline.
    live._live.clear()
    live._base.clear()
    live._ctl.clear()
    live.init(tmp_path)
    assert control.paused()['id'] == 'site'


# --- 4.18: set for later, welcome back, and the quick look -------------------


def test_a_pause_or_a_switch_can_wait_for_its_time():
    take({'version': 3, 'pause': {'id': 'later', 'from': 2_000_000, 'until': 2_100_000}, 'off': {'share': {'from': 2_000_000}}})
    assert control.paused(now=1_999_000) is None
    assert 'share' not in control.switched_off(now=1_999_000)
    assert control.paused(now=2_000_100)['id'] == 'later'
    assert 'share' in control.switched_off(now=2_000_100)
    assert control.paused(now=2_100_100) is None


def test_welcome_back_is_said_only_once_not_paused(monkeypatch):
    monkeypatch.setattr(live, 'CONTROL_KEYS', (CONTROL_PUBLIC,))
    take({'version': 3})
    take_control({'version': 4, 'pause': {'id': 'p'}, 'welcome': {'id': 'back-1', 'text': {'en': 'We are back!'}}})
    assert control.welcome() is None, 'still paused'
    take_control({'version': 5, 'welcome': {'id': 'back-1', 'text': {'en': 'We are back!'}}})
    assert control.welcome() == {'id': 'back-1', 'text': {'en': 'We are back!'}}
    assert control.status()['welcome']['id'] == 'back-1'


def test_a_quick_look_takes_a_moved_branch_at_once_by_its_commit(tmp_path, monkeypatch):
    monkeypatch.setattr(live, 'CONTROL_KEYS', (CONTROL_PUBLIC,))
    monkeypatch.setattr(live, '_heads', {'main': 'a' * 40, 'control': 'b' * 40})
    ctl_raw, ctl_sig = signed_control({'version': 9, 'pause': {'id': 'now'}})
    asked = []

    def fake(request, timeout=0):
        asked.append(request.full_url)
        if request.full_url.endswith(signing.SIGNATURE_SUFFIX):
            return _Answer(ctl_sig.encode())
        return _Answer(ctl_raw)

    live.init(tmp_path)
    monkeypatch.setattr(live, '_branch_heads', lambda repo: {'main': 'a' * 40, 'control': 'c' * 40})
    monkeypatch.setattr(live, '_site_versions', lambda: (_ for _ in ()).throw(OSError('live site not reached')))
    monkeypatch.setattr(live.urllib.request, 'urlopen', fake)
    assert live.quick_look() is True
    assert control.paused()['id'] == 'now'
    assert asked[0].endswith('/' + 'c' * 40 + '/config/live.json'), 'fetched by the commit, past any cache'
    assert all('/' + 'a' * 40 + '/' not in u for u in asked), 'main did not move: not fetched'
    # Nothing moved: nothing fetched, and it still counts as an answer.
    asked.clear()
    live._seen['heard'] = 0
    assert live.quick_look() is False
    assert asked == [] and live.last_heard() > 0


def test_a_quick_look_asks_the_live_site_first_and_takes_what_it_serves(tmp_path, monkeypatch):
    monkeypatch.setattr(live, 'CONTROL_KEYS', (CONTROL_PUBLIC,))
    monkeypatch.setattr(live, '_heads', {'main': 'a' * 40, 'control': 'b' * 40})
    ctl_raw, ctl_sig = signed_control({'version': 12, 'pause': {'id': 'from-the-site'}})
    asked = []

    def fake(request, timeout=0):
        url = request.full_url
        asked.append(url)
        if url == f'{live.LIVE_SITE}/v.json':
            return _Answer(b'{"base": 0, "control": 12, "support": 6}')
        if url == f'{live.LIVE_SITE}/control/live.json' + signing.SIGNATURE_SUFFIX:
            return _Answer(ctl_sig.encode())
        if url == f'{live.LIVE_SITE}/control/live.json':
            return _Answer(ctl_raw)
        raise AssertionError(f'not asked for: {url}')

    live.init(tmp_path)
    monkeypatch.setattr(live, '_branch_heads', lambda repo: {'main': 'a' * 40, 'control': 'b' * 40})
    monkeypatch.setattr(live.urllib.request, 'urlopen', fake)
    assert live.quick_look() is True
    assert control.paused()['id'] == 'from-the-site'
    assert (tmp_path / live.CONTROL_NAME).exists()
    # The same versions again: only the tiny file is asked for, and it counts as an answer.
    asked.clear()
    live._seen['heard'] = 0
    assert live.quick_look() is False
    assert asked == [f'{live.LIVE_SITE}/v.json'] and live.last_heard() > 0


def test_the_live_site_saying_newer_is_not_believed_without_the_signature(tmp_path, monkeypatch):
    monkeypatch.setattr(live, 'CONTROL_KEYS', (CONTROL_PUBLIC,))
    monkeypatch.setattr(live, '_heads', {})
    bad_raw, _sig = signed_control({'version': 30, 'pause': {'id': 'forged'}})

    def fake(request, timeout=0):
        url = request.full_url
        if url.endswith('/v.json'):
            return _Answer(b'{"base": 0, "control": 30}')
        if url.endswith(signing.SIGNATURE_SUFFIX):
            return _Answer(b'not a signature')
        return _Answer(bad_raw)

    live.init(tmp_path)
    monkeypatch.setattr(live, '_branch_heads', lambda repo: {})
    monkeypatch.setattr(live.urllib.request, 'urlopen', fake)
    assert live.quick_look() is False
    assert control.paused() is None


def test_the_owner_control_file_is_looked_for_on_the_live_site_first():
    got = live.control_sources()
    assert got[0] == f'{live.LIVE_SITE}/control/live.json'
    assert got[1].endswith('/control/config/live.json')


# --- 4.18: the window's clock, told at once ------------------------------------


def test_a_pause_set_for_later_is_told_before_it_starts():
    take({'version': 3, 'pause': {'id': 'maint', 'text': 'Maintenance', 'from': 2_000_000, 'until': 2_003_600}})
    soon = control.upcoming(now=1_990_000)
    assert soon == {'id': 'maint', 'text': {'en': 'Maintenance'}, 'from': 2_000_000, 'until': 2_003_600}
    assert control.status(now=1_990_000)['upcoming'] == soon
    assert control.status(now=1_990_000)['pause'] is None
    # Begun: the pause itself, saying when it began and when it ends.
    begun = control.status(now=2_000_001)
    assert begun['upcoming'] is None
    assert begun['pause'] == {'id': 'maint', 'text': {'en': 'Maintenance'}, 'until': 2_003_600, 'from': 2_000_000}
    assert control.status(now=2_003_601)['pause'] is None


def test_a_later_pause_for_another_platform_or_already_over_is_not_told():
    take({'version': 3, 'pause': {'id': 'p', 'from': 2_000_000, 'platforms': ['windows']}})
    assert control.upcoming(now=1_000_000) is None, 'this copy is android'
    take({'version': 4, 'pause': {'id': 'p', 'from': 2_000_000, 'until': 1_999_000}})
    assert control.upcoming(now=1_000_000) is None, 'ends before it starts'
    take({'version': 5, 'pause': {'id': 'p', 'until': 2_000_000}})
    assert control.upcoming(now=1_000_000) is None, 'no start: in force now'
    assert control.paused(now=1_000_000)['until'] == 2_000_000


def test_the_window_is_told_when_the_owner_status_changes_and_only_then():
    told = []
    control.on_status(told.append)
    try:
        take({'version': 3, 'pause': {'id': 'p', 'text': 'Back soon'}})
        control._changed()
        control._changed()
        assert len(told) == 1 and told[0]['pause']['id'] == 'p'
        take({'version': 4})
        control._changed()
        assert len(told) == 2 and told[1]['pause'] is None
    finally:
        control._told.remove(told.append)


def test_live_endpoint_gives_the_server_time_and_looks_quickly_when_asked(monkeypatch):
    import asyncio

    from dannify.routes import updates as routes

    seen, looks, wholes = [], [], []
    monkeypatch.setattr(live, 'window_seen', lambda: seen.append(1))

    def quick():
        looks.append(1)
        live._seen['heard'] = time.time() + len(looks)

    monkeypatch.setattr(live, 'quick_look', quick)
    monkeypatch.setattr(live, 'refresh_soon', lambda: wholes.append(1))
    monkeypatch.setattr(routes, '_quick', {'at': 0.0})
    take({'version': 3, 'pause': {'id': 'p', 'until': time.time() + 600}})

    got = asyncio.run(routes.live_endpoint(refresh=0, away=1))
    assert seen == [], 'asked from out of sight: the quick looks keep their slower pace'
    assert abs(got['now'] - time.time()) < 5
    assert got['pause']['id'] == 'p' and 'upcoming' in got and 'welcome' in got

    asyncio.run(routes.live_endpoint(refresh=1, away=0))
    assert seen == [1] and looks == [1] and wholes == [], 'a quick look answered: no whole look'
    asyncio.run(routes.live_endpoint(refresh=1, away=0))
    assert looks == [1] and wholes == [], 'looked a moment ago'

    # Nothing reached by the quick look: the whole look stands in.
    monkeypatch.setattr(routes, '_quick', {'at': 0.0})
    monkeypatch.setattr(live, 'quick_look', lambda: None)
    asyncio.run(routes.live_endpoint(refresh=1, away=0))
    assert wholes == [1]


def test_an_open_window_hears_the_owner_over_its_live_channel(monkeypatch):
    import asyncio

    from dannify.routes import updates as routes

    sent = []

    class Connections:
        connected = True

        async def broadcast(self, message):
            sent.append(message)

    loop = asyncio.new_event_loop()
    try:
        monkeypatch.setattr(api.state, 'loop', loop)
        monkeypatch.setattr(api.state, 'connections', Connections())
        routes._tell_window({'pause': {'id': 'p', 'text': {}}, 'upcoming': None, 'off': {}, 'welcome': None})
        loop.run_until_complete(asyncio.sleep(0.05))
    finally:
        loop.close()
    assert sent and sent[0]['type'] == 'control' and sent[0]['pause']['id'] == 'p' and 'now' in sent[0]
    # No loop yet, or no window: nothing to do, and nothing goes wrong.
    monkeypatch.setattr(api.state, 'loop', None)
    routes._tell_window({'pause': None})


def test_new_live_settings_nudge_an_open_window_to_ask_now(monkeypatch):
    """The window asks for the live settings only now and then while its live
    channel is open (model/control.js): what is new reaches it by a nudge the
    moment it is taken, and nothing is sent when nothing it shows changed."""

    import asyncio

    from dannify.routes import updates as routes

    sent = []

    class Connections:
        connected = True

        async def broadcast(self, message):
            sent.append(message)

    loop = asyncio.new_event_loop()
    try:
        monkeypatch.setattr(api.state, 'loop', loop)
        monkeypatch.setattr(api.state, 'connections', Connections())
        monkeypatch.setattr(routes, '_window_view', {'key': None})
        take({'version': 3, 'notice': {'id': 'first', 'text': 'Hello'}})
        routes._nudge_window()
        loop.run_until_complete(asyncio.sleep(0.05))
        assert sent == [{'type': 'live'}]

        routes._nudge_window()  # a look that found nothing new
        loop.run_until_complete(asyncio.sleep(0.05))
        assert sent == [{'type': 'live'}], 'nothing new: no nudge'

        take({'version': 4, 'notice': {'id': 'second', 'text': 'Hello again'}})
        routes._nudge_window()
        loop.run_until_complete(asyncio.sleep(0.05))
        assert sent == [{'type': 'live'}, {'type': 'live'}]
    finally:
        loop.close()
    # No loop yet, or no window: nothing to do, and nothing goes wrong.
    monkeypatch.setattr(api.state, 'loop', None)
    take({'version': 5, 'notice': {'id': 'third', 'text': 'Hi'}})
    routes._nudge_window()


def test_a_welcome_sent_with_a_pause_set_for_later_waits_for_after_it():
    take({
        'version': 3, 'pause': {'id': 'later', 'from': 2_000_000, 'until': 2_003_600},
        'welcome': {'id': 'back', 'text': 'We are back'},
    })
    assert control.welcome(now=1_999_000) is None, 'not before the pause'
    assert control.welcome(now=2_001_000) is None, 'not during it'
    assert control.welcome(now=2_004_000) == {'id': 'back', 'text': {'en': 'We are back'}}


def test_a_notice_waits_for_its_time_and_keeps_to_its_copies():
    take({'version': 3, 'notice': {'id': 'later', 'text': 'Soon', 'from': 2_000_000, 'until': 2_100_000}})
    assert live.status('4.18.0', now=1_999_000)['notice'] is None
    assert live.status('4.18.0', now=2_000_100)['notice']['id'] == 'later'
    assert live.status('4.18.0', now=2_100_100)['notice'] is None
    take({'version': 4, 'notice': {'id': 'phones', 'text': 'Hi', 'platforms': ['plan9']}})
    assert live.status('4.18.0')['notice'] is None, 'not for this platform'



# --- A leaked control key, and a clock once set ahead -------------------------


def test_a_revoked_control_key_s_pause_ends_at_once_and_its_versions_with_it(monkeypatch):
    monkeypatch.setattr(live, 'CONTROL_KEYS', (CONTROL_PUBLIC,))
    take({'version': 3})
    # Whoever has the leaked key pauses everyone, with a version far above
    # anything the owner would sign.
    take_control({'version': 10**12, 'pause': {'id': 'stolen'}})
    assert control.paused()['id'] == 'stolen'
    # The release key revokes it and names a new one: the pause goes now,
    # not at the next start, and is not kept as the pause to hold to.
    new_secret = bytes(range(96, 128))
    new_public = signing.public_key(new_secret).hex()
    take({'version': 4, 'control_keys': [new_public]})
    assert control.paused() is None
    assert live._seen['pause'] is None and live._seen['ctl'] == 0
    # The new key's first file is taken, whatever the stolen one claimed.
    raw, sig = signed_control({'version': 5, 'notice': {'id': 'n', 'text': 'Sorted'}}, secret=new_secret)
    found = live.accept(raw, sig, '', newer_than=live._seen['ctl'], control_keys=live.control_keys())
    assert found is not None
    live._take(found)
    assert live.current()['notice']['id'] == 'n'


def test_a_control_key_still_believed_keeps_its_file(monkeypatch):
    monkeypatch.setattr(live, 'CONTROL_KEYS', (CONTROL_PUBLIC,))
    take({'version': 3})
    take_control({'version': 7, 'pause': {'id': 'owner'}})
    take({'version': 4, 'control_keys': [CONTROL_PUBLIC]})
    assert control.paused()['id'] == 'owner' and live._seen['ctl'] == 7


def test_a_clock_once_set_ahead_and_put_right_is_not_stopped_for_ever(monkeypatch, tmp_path):
    monkeypatch.setattr(live, '_dir', tmp_path)
    take({'version': 3, 'lease': {'days': 30}})
    now = time.time()
    # The clock read twenty days ahead for a while, and was put right.
    live._seen.update({'heard': now, 'high': now + 20 * 86400})
    assert control.paused(now=now)['clock'] is True
    # An answer whose server time agrees with this clock: it is right now.
    live._heard(server=now + 5)
    assert control.paused(now=time.time()) is None
    # A clock turned back, with the server's own time ahead of it, still stops.
    live._seen['high'] = now
    monkeypatch.setattr(live.time, 'time', lambda: now - 5 * 86400)
    live._heard(server=now)
    assert control.paused(now=now - 5 * 86400)['clock'] is True


# --- 5.0: targeting by device and by share of copies; the owner's limits ------------


def test_a_switch_can_be_for_some_copies_only_by_a_steady_share(monkeypatch):
    take({'version': 3, 'off': {'rooms': {'percent': 30}}})
    hit = 0
    for n in range(400):
        monkeypatch.setattr(control, '_install', f'{n:032x}')
        hit += 'rooms' in control.switched_off()
    assert 80 < hit < 160, 'about 30 in 100 copies'
    monkeypatch.setattr(control, '_install', f'{7:032x}')
    first = 'rooms' in control.switched_off()
    assert all(('rooms' in control.switched_off()) == first for _ in range(5)), 'the same copy, the same answer'


def test_a_pause_can_name_the_copies_it_is_for(monkeypatch):
    take({'version': 3, 'pause': {'id': 'test', 'devices': ['a' * 32]}})
    monkeypatch.setattr(control, '_install', 'b' * 32)
    assert control.paused() is None
    monkeypatch.setattr(control, '_install', 'a' * 32)
    assert control.paused()['id'] == 'test'


def test_the_owner_limits_come_with_the_status_with_defaults():
    take({'version': 3})
    assert control.limits() == control.DEFAULT_LIMITS
    take({'version': 4, 'limits': {'edit_window': 120, 'image_max': 'big', 'idle_end': -5}})
    limits = control.limits()
    assert limits['edit_window'] == 120
    assert limits['image_max'] == control.DEFAULT_LIMITS['image_max'], 'nonsense is ignored'
    assert limits['idle_end'] == control.DEFAULT_LIMITS['idle_end']
    assert control.status()['limits']['edit_window'] == 120

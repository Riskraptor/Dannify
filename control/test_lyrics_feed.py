"""The approved lyrics, to the apps: a public feed signed with the control
key under a kind of its own, a version that goes up with every approval or
taking back (kept between restarts), capped with the newest kept, and the
live host asked to build again at most once a minute."""

from __future__ import annotations

import hashlib
import json
import logging

from control import livefile, lyrics
from control.conftest import CONTROL_PUBLIC, HOOK, START, Owner, sign_main
from control.statestore import MemoryBackend
from control.test_lyrics import APP, decide, send, submission


def approve(t: Owner, **changes) -> str:
    lid = send(t, submission(**changes)).json()['id']
    done = decide(t, [lid], 'approve', code=t.next_code())
    assert done.status_code == 303, done.text
    return lid


def feed(t: Owner):
    client = t.new_client()
    client.cookies.clear()
    return client.get('/feed/lyrics.json'), client.get('/feed/lyrics.json.dsig')


def test_the_feed_is_signed_with_the_control_key_under_its_own_kind():
    t = Owner(state=True)
    t.sign_in()
    approve(t, lines=[{'t': 0, 'text': 'First line'}, {'t': 12.5, 'text': 'Second line'}])
    body, sig = feed(t)
    assert body.status_code == 200 and body.headers['content-type'] == 'application/json'
    assert sig.status_code == 200 and sig.text.endswith('\n') and len(sig.text.strip()) == 128
    raw = body.content
    data = json.loads(raw)
    version = data['version']
    # Exactly as the app checks it: Ed25519 over the statement for kind "lyrics".
    statement = b'dannify-release-v1\nlyrics\n' + str(version).encode() + b'\n' + hashlib.sha256(raw).hexdigest().encode()
    assert livefile.statement(livefile.LYRICS_KIND, str(version), hashlib.sha256(raw).hexdigest()) == statement
    assert livefile.verify(CONTROL_PUBLIC, 'lyrics', raw, version, sig.text)
    # Never taken for a control file, nor for a release file.
    assert not livefile.verify(CONTROL_PUBLIC, livefile.KIND, raw, version, sig.text)
    assert not livefile.read_control(raw, sig.text, livefile.read_main(*sign_main({'version': 1}))).believed
    assert not livefile.verify(CONTROL_PUBLIC, 'lyrics', raw + b' ', version, sig.text), 'these exact bytes'
    assert t.new_client().head('/feed/lyrics.json').status_code == 200


def test_the_feed_says_only_what_the_apps_need():
    t = Owner(state=True)
    t.sign_in()
    approve(t, title='A song', artist='Someone', synced=True,
            lines=[{'t': 0, 'text': 'First line'}, {'t': 12.5, 'text': 'Second line'}])
    approve(t, video_id='bbbbbbbbbbb', title='Plain', synced=False, lines=[{'text': 'Words'}])
    raw = feed(t)[0].content
    assert raw.endswith(b'}\n') and b'\n' not in raw[:-1], 'compact JSON and a newline'
    data = json.loads(raw)
    assert set(data) == {'version', 'signed_at', 'lyrics'} and data['version'] == 2
    assert list(data['lyrics']) == ['bbbbbbbbbbb', 'dQw4w9WgXcQ'], 'newest approval first'
    song = data['lyrics']['dQw4w9WgXcQ']
    assert song == {'title': 'A song', 'artist': 'Someone', 'synced': True,
                    'lines': [{'t': 0, 'text': 'First line'}, {'t': 12.5, 'text': 'Second line'}],
                    'approved_at': song['approved_at']}
    assert data['lyrics']['bbbbbbbbbbb']['lines'] == [{'t': None, 'text': 'Words'}]
    assert data['signed_at'] == data['lyrics']['bbbbbbbbbbb']['approved_at'], 'signed when it changed'
    assert APP.encode() not in raw and b'from_app' not in raw and b'received_at' not in raw, 'nothing about who sent it'


def test_the_version_goes_up_with_each_approval_or_taking_back_and_survives_a_restart():
    backend = MemoryBackend()
    t = Owner(state=True, backend=backend)
    t.sign_in()
    assert feed(t)[0].status_code == 404, 'nothing approved yet'
    a = approve(t)
    assert json.loads(feed(t)[0].content)['version'] == 1
    approve(t, video_id='bbbbbbbbbbb')
    assert json.loads(feed(t)[0].content)['version'] == 2
    c = send(t, submission(video_id='ccccccccccc')).json()['id']
    decide(t, [c], 'reject', code=t.next_code())
    assert json.loads(feed(t)[0].content)['version'] == 2, 'a rejection changes nothing the apps see'
    decide(t, [a], 'withdraw', code=t.next_code(), tab='approved')
    body, sig = feed(t)
    data = json.loads(body.content)
    assert data['version'] == 3 and list(data['lyrics']) == ['bbbbbbbbbbb']
    again = Owner(state=True, backend=backend)
    body2, sig2 = feed(again)
    assert body2.content == body.content and sig2.text == sig.text, 'the same version is the same bytes'


def test_the_feed_waits_for_the_state_repository_and_is_not_there_without_one():
    assert Owner().new_client().get('/feed/lyrics.json').status_code == 404
    backend = MemoryBackend()
    backend.fail = 'no answer'
    t = Owner(state=True, backend=backend)
    waiting = t.new_client().get('/feed/lyrics.json')
    assert waiting.status_code == 503 and waiting.headers['retry-after'] == '20'


def test_a_file_from_before_the_feed_had_a_version():
    items = [dict(lyrics.parse(submission(), START), status='approved', approved_at=int(START))]
    assert lyrics._published({'lyrics': items}, items)[:2] == (1, int(START))
    assert lyrics._published({'lyrics': [], 'version': True}, [])[0] == 0
    assert lyrics._published({'lyrics': items, 'version': 7, 'changed_at': 5}, items)[:2] == (7, 5)


def test_the_feed_keeps_the_newest_within_its_caps(monkeypatch):
    base = lyrics.parse(submission(lines=[{'t': i, 'text': f'Line {i} of a song, as people typed it'} for i in range(20)]),
                        START)
    items = [dict(base, id=f'{i:012x}', video_id=f'v{i:010d}', status='approved', approved_at=int(START) + i)
             for i in range(lyrics.FEED_MAX_SONGS + 150)]
    raw = lyrics.render_feed(items, 9, int(START))
    data = json.loads(raw)
    assert len(data['lyrics']) == lyrics.FEED_MAX_SONGS and len(raw) <= lyrics.FEED_MAX_BYTES
    kept = sorted(data['lyrics'])
    assert kept[0] == 'v0000000150' and kept[-1] == f'v{lyrics.FEED_MAX_SONGS + 149:010d}', 'the oldest left out'
    # Longer songs: the bytes run out first, and the newest are still the ones kept.
    long = [dict(e, lines=e['lines'] * 2) for e in items]
    raw = lyrics.render_feed(long, 9, int(START))
    data = json.loads(raw)
    assert len(raw) <= lyrics.FEED_MAX_BYTES and len(raw) > lyrics.FEED_MAX_BYTES - 5000
    assert 1000 < len(data['lyrics']) < lyrics.FEED_MAX_SONGS and f'v{lyrics.FEED_MAX_SONGS + 149:010d}' in data['lyrics']
    monkeypatch.setattr(lyrics, 'FEED_MAX_BYTES', 20_000)
    small = lyrics.render_feed(items, 9, int(START))
    data = json.loads(small)
    assert len(small) <= 20_000 and 0 < len(data['lyrics']) < 20
    newest = f'v{lyrics.FEED_MAX_SONGS + 149:010d}'
    assert newest in data['lyrics'] and min(data['lyrics']) > 'v0000002000', 'the newest kept'
    # One song per video, and nothing not a video id.
    twice = [dict(items[0], approved_at=1), dict(items[0], approved_at=2, title='Newer'), dict(items[1], video_id='bad\n')]
    data = json.loads(lyrics.render_feed(twice, 1, 1))
    assert list(data['lyrics']) == [items[0]['video_id']] and data['lyrics'][items[0]['video_id']]['title'] == 'Newer'


def test_the_live_host_builds_again_at_most_once_a_minute(caplog):
    caplog.set_level(logging.INFO, logger='control')
    t = Owner(state=True, LIVE_DEPLOY_HOOK=HOOK)
    t.sign_in()
    approve(t)
    assert t.web.posts == [HOOK], 'asked at once'
    approve(t, video_id='bbbbbbbbbbb')
    assert t.web.posts == [HOOK] and t.site.delivery.rebuild_owed, 'owed, not asked twice in a minute'
    c = send(t, submission(video_id='ccccccccccc')).json()['id']
    decide(t, [c], 'reject', code=t.next_code())
    t.clock.advance(60)
    assert t.site.delivery.rebuild_owed_now() == 'sent' and t.web.posts == [HOOK, HOOK]
    assert t.site.delivery.rebuild_owed_now() == 'off', 'owed once'
    t.web.post_status = 500
    t.clock.advance(60)
    approve(t, video_id='ddddddddddd')
    assert len(t.web.posts) == 3
    assert HOOK not in caplog.text and 'key=' not in caplog.text, 'the hook is a secret'
    # Without a hook: nothing asked, and the page says so.
    quiet = Owner(state=True)
    quiet.sign_in()
    approve(quiet)
    assert quiet.web.posts == [] and quiet.site.delivery.rebuild_soon() == 'off'
    assert 'Without LIVE_DEPLOY_HOOK' in quiet.client.get('/lyrics').text and 'Version 1 goes out now' in quiet.client.get('/lyrics').text


def test_a_stale_save_keeps_the_version_ahead():
    t = Owner(state=True)
    box = t.site.lyrics
    t.site.account.load()
    assert box.load()
    there = {'lyrics': [], 'version': 5}
    merged = box._merged(lyrics.APPROVED, {'lyrics': [], 'version': 3, 'changed_at': 9}, there)
    assert merged['version'] == 6 and merged['changed_at'] == 9

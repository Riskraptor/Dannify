"""Getting a file to every copy: the feed the live host's build reads, the
deploy hook and v.json, the public mirror switched on or off, learning the
newest file at start, the release key's file from the live host, and the
history and restore that do not need the public repository."""

from __future__ import annotations

import json
import logging

from control import livefile
from control.conftest import HOOK, LIVE, START, Owner, sign_control
from control.test_publish import confirm, propose, verify_as_copies_do


def test_the_feed_serves_the_newest_file_this_site_signed_and_nothing_else():
    t = Owner()
    empty = t.client.get('/feed/control/live.json')
    assert empty.status_code == 404 and empty.headers['cache-control'] == 'no-store'
    t.sign_in()
    pid = propose(t, '/notice', '/notice', text_en='Hello')
    assert confirm(t, pid, t.next_code()).status_code == 200
    raw = t.publisher.published[-1][0]['config/live.json']
    sig = t.publisher.published[-1][0]['config/live.json.dsig']
    anyone = t.new_client()
    del anyone.headers['origin']
    got = anyone.get('/feed/control/live.json')
    assert got.status_code == 200 and got.content == raw and got.headers['content-type'] == 'application/json'
    assert got.headers['cache-control'] == 'no-store' and 'set-cookie' not in got.headers
    got_sig = anyone.get('/feed/control/live.json.dsig')
    assert got_sig.content == sig and got_sig.headers['content-type'].startswith('text/plain')
    verify_as_copies_do(got.content, got_sig.text)
    assert anyone.get('/feed/control/other.json').status_code == 404
    assert anyone.get('/feed/live.json').status_code == 404
    # Rate-limited, like the other public paths.
    codes = {anyone.get('/feed/control/live.json', headers={'x-forwarded-for': '192.0.2.99'}).status_code for _ in range(70)}
    assert 429 in codes and anyone.get('/feed/control/live.json').status_code == 200, 'others are not held back'


def test_a_cold_start_learns_the_newest_file_from_the_live_host_and_the_public_branch():
    raw, sig = sign_control({'version': 12, 'pause': {'id': 'from-the-host'}})
    t = Owner(control={'version': 10}, live_control={'version': 12, 'pause': {'id': 'from-the-host'}})
    got = t.client.get('/feed/control/live.json')
    assert got.status_code == 200 and got.content == raw
    # A file signed by another key is never served, however new.
    other = Owner(control={'version': 10})
    foreign = livefile.render(30, {'pause': {'id': 'x'}}, int(START))
    other.web.put_live('control/live.json', foreign, livefile.sign(b'\x07' * 32, foreign, 30))
    got = other.client.get('/feed/control/live.json')
    assert json.loads(got.content)['version'] == 10
    # Nothing reached at all: not ready (the host's build tries again), never an old file.
    dark = Owner()
    dark.web.answers.clear()

    def down(url, headers=None, timeout=12.0):
        from control.sources import FetchError
        raise FetchError('URLError')

    dark.sources.get = down
    assert dark.client.get('/feed/control/live.json').status_code == 503
    t.sign_in()
    pid = propose(t, '/resume', '/pause')
    assert confirm(t, pid, t.next_code()).status_code == 200
    assert json.loads(t.publisher.published[-1][0]['config/live.json'])['version'] == 13


def test_the_release_key_file_on_the_live_host_counts_too():
    # The live host serves the release key's file at version 8; the public main still has 2; control is at 7.
    t = Owner(main={'version': 2}, control={'version': 7, 'off': {'share': {}}},
              live_main={'version': 8, 'pause': {'id': 'restated'}, 'sources': ['https://x.example/live.json']})
    t.sign_in()
    overview = t.client.get('/').text
    assert 'Every app is paused' in overview, 'version 8 decides: it is the newer'
    assert 'The next file is version <b>9</b>' in overview
    pid = propose(t, '/resume', '/pause')
    assert confirm(t, pid, t.next_code()).status_code == 200
    data = json.loads(t.publisher.published[-1][0]['config/live.json'])
    assert data['version'] == 9, 'above the live host’s base 8, not just public main 2 and control 7'
    assert 'pause' not in data and 'off' not in data


def test_after_a_publish_the_live_host_is_asked_to_build_and_watched_until_it_serves_it():
    t = Owner(LIVE_DEPLOY_HOOK=HOOK)
    t.web.versions(base=1, control=0)

    def build():
        raw = t.site.delivery.feed.raw
        t.web.versions(base=1, control=json.loads(raw)['version'])

    t.web.on_post = build
    t.sign_in()
    pid = propose(t, '/notice', '/notice', text_en='Hello everyone')
    page = confirm(t, pid, t.next_code())
    assert t.web.posts == [HOOK], 'the deploy hook, once'
    track = t.site.delivery.tracks[2]
    assert track.hook == 'sent' and track.host == 'live' and track.mirror == 'done'
    text = page.text
    assert 'Sent to the live host' in text and 'Live on the host (v2)' in text and 'Apps from 4.18 pick it up' in text
    assert 'Older apps, through the public mirror' in text
    api = t.client.get('/api/delivery/2').json()
    assert api['host'] == 'live' and api['done'] and 'Live on the host' in api['html']
    assert HOOK not in text and 'srv-test123' not in t.client.get('/settings').text, 'the hook is never shown'


def test_a_build_that_does_not_come_is_said_so_and_can_be_sent_again(caplog):
    caplog.set_level(logging.INFO)
    t = Owner(LIVE_DEPLOY_HOOK=HOOK)
    t.web.versions(base=1, control=0)
    t.sign_in()
    pid = propose(t, '/notice', '/notice', text_en='Hello')
    page = confirm(t, pid, t.next_code())
    track = t.site.delivery.tracks[2]
    assert track.host == 'late' and sum(t.slept) >= 180, 'watched for about three minutes'
    assert 'Not on the host yet' in page.text and 'Send it to the live host again' in page.text
    t.web.post_status = 500
    t.web.on_post = None
    done = t.post('/delivery/2/resend', '/published/2')
    assert done.headers['location'] == '/published/2' and len(t.web.posts) == 2
    assert 'answered HTTP 500' in t.client.get('/published/2').text
    for record in caplog.records:
        assert HOOK not in record.getMessage() and 'key=' not in record.getMessage()


def test_without_the_public_mirror_only_the_live_host_gets_it():
    t = Owner(PUBLIC_MIRROR='0', DEPLOY_KEY=None, LIVE_DEPLOY_HOOK=HOOK)
    t.web.versions(base=1, control=0)
    t.web.on_post = lambda: t.web.versions(base=1, control=2)
    t.sign_in()
    overview = t.client.get('/').text
    assert 'Public mirror off' in overview
    pid = propose(t, '/notice', '/notice', text_en='Hello')
    page = confirm(t, pid, t.next_code())
    assert page.status_code == 200 and t.web.posts == [HOOK]
    assert t.publisher.published == [] or t.site.publisher is t.publisher
    assert t.site.delivery.tracks[2].mirror == 'off' and 'The public mirror is off' in page.text
    # The live host moved on meanwhile (another file at 5): nothing is published.
    pid = propose(t, '/notice/clear', '/notice')
    t.web.versions(base=1, control=5)
    moved = confirm(t, pid, t.next_code())
    assert moved.status_code == 409 and len(t.web.posts) == 1


def test_with_neither_mirror_nor_hook_publishing_refuses_plainly():
    t = Owner(PUBLIC_MIRROR='0', DEPLOY_KEY=None)
    t.sign_in()
    overview = t.client.get('/').text
    assert 'Publishing is off' in overview and 'LIVE_DEPLOY_HOOK' in overview
    pid = propose(t, '/notice', '/notice', text_en='Hello')
    done = confirm(t, pid, t.next_code())
    assert done.status_code == 502 and 'Nothing was published: Publishing is off' in done.text
    assert t.client.get('/feed/control/live.json').status_code == 404


def test_the_history_comes_from_the_state_repository_and_any_state_can_be_restored():
    t = Owner(state=True, PUBLIC_MIRROR='0', DEPLOY_KEY=None, LIVE_DEPLOY_HOOK=HOOK)
    t.web.versions(base=1, control=0)
    t.web.on_post = lambda: t.web.versions(base=1, control=t.site.delivery.feed.version)
    t.sign_in()
    for path, page, fields in (('/notice', '/notice', {'text_en': 'First notice'}),
                               ('/parts/off', '/parts', {'part': 'downloads'}),
                               ('/notice/clear', '/notice', {})):
        pid = propose(t, path, page, **fields)
        assert confirm(t, pid, t.next_code()).status_code == 200
    history = t.client.get('/history').text
    assert 'Kept in Riskraptor/dannify-owner-state' in history
    assert history.index('id="v4"') < history.index('id="v3"') < history.index('id="v2"')
    assert 'The notice is taken down.' in history and 'Downloads switched off.' in history
    assert '<pre class="diff">' in history and 'class="add"' in history
    # Restore version 2 (the notice, nothing switched off) as version 5.
    done = t.post('/history/restore', '/history', version='2')
    assert done.status_code == 303
    pid = done.headers['location'].rsplit('/', 1)[1]
    review = t.client.get(f'/confirm/{pid}').text
    assert 'Restore the state of version 2' in review and 'Downloads: switched back on.' in review
    assert confirm(t, pid, t.next_code()).status_code == 200
    data = verify_as_copies_do(t.site.delivery.feed.raw, t.site.delivery.feed.sig)
    assert data['version'] == 5 and data['notice']['text'] == {'en': 'First notice'} and 'off' not in data
    # A restart still knows it all (no public repository involved).
    again = Owner(backend=t.backend, PUBLIC_MIRROR='0', DEPLOY_KEY=None, LIVE_DEPLOY_HOOK=HOOK)
    again.sign_in()
    assert 'v5' in again.client.get('/history').text
    assert json.loads(again.client.get('/feed/control/live.json').content)['version'] == 5


def test_without_any_record_the_history_shows_what_the_live_host_serves():
    t = Owner(PUBLIC_MIRROR='0', DEPLOY_KEY=None, LIVE_DEPLOY_HOOK=HOOK, live_control={'version': 6, 'signed_at': int(START)})
    t.sign_in()
    page = t.client.get('/history').text
    assert 'v6' in page and 'Only the file served now is known here' in page


def test_the_overview_shows_what_the_live_host_serves_and_since_when():
    t = Owner(LIVE_DEPLOY_HOOK=HOOK)
    t.web.versions(base=8, control=7, support=3)
    t.sign_in()
    page = t.client.get('/').text
    assert 'Serving' in page and '>v7<' in page and '>v8<' in page and '>v3<' in page
    assert 'Public mirror on.' in page and 'Turn it off (PUBLIC_MIRROR=0) when they have updated' in page
    t.web.answers.pop(f'{LIVE}/v.json')
    t.sources.forget()
    assert 'Not answering' in t.client.get('/').text


def test_a_publish_reaches_every_app_on_the_line_at_once():
    t = Owner(LIVE_DEPLOY_HOOK=HOOK)
    t.web.versions(base=1, control=0)
    t.sign_in()
    pid = propose(t, '/notice', '/notice', text_en='Hello everyone')
    page = confirm(t, pid, t.next_code())
    assert t.web.pushes == [('wss://dannify-relay.onrender.com/ws', t.settings.rooms_stats_token, 'control', 2)]
    track = t.site.delivery.tracks[2]
    assert (track.hub, track.hub_to) == ('sent', 3)
    assert 'In force on 3 apps on the line' in page.text
    assert t.client.get('/api/delivery/2').json()['hub'] == 'sent'


def test_with_nobody_on_the_line_the_publish_still_goes_out():
    t = Owner(LIVE_DEPLOY_HOOK=HOOK)
    t.web.versions(base=1, control=0)
    t.web.push_answer = ('asleep', 0, 'no answer in 10 s (TimeoutError)')
    t.sign_in()
    pid = propose(t, '/notice', '/notice', text_en='Hello everyone')
    page = confirm(t, pid, t.next_code())
    assert t.web.posts == [HOOK], 'the live host still gets it'
    assert 'Nobody on the line just now' in page.text

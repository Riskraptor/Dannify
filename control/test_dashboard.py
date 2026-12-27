"""The live dashboard: apps on the hub's line now, by platform and by
version, rooms and people; and, for the newest control file, how many apps
online confirmed it, on the overview, while it goes out, and after."""

from __future__ import annotations

import json

from control import charts, pages
from control.conftest import Owner, rich_stats
from control.sources import NO_COUNTS, _apps, _applied, confirmed
from control.test_publish import confirm, propose

STATS = 'https://dannify-relay.onrender.com/stats'


def test_the_hubs_counts_are_read_strictly():
    assert _apps({'online': 3, 'platforms': {'android': 2, 'Windows!': 1, 'linux': True, 'macos': -1, 'web': 1},
                  'versions': {'5.0.0': 2, '<b>': 1, '5.0.1': 1.5}}) == \
        {'online': 3, 'platforms': {'android': 2, 'web': 1}, 'versions': {'5.0.0': 2}}
    assert _apps({'online': True}) is None and _apps({'online': -2}) is None and _apps(None) is None
    assert _applied({'control': {'7': 3, '8': 1, 'x': 4, '0': 2}, 'base': {'3': 'many'}, 'other': {'1': 1}}) == {'control': {7: 3, 8: 1}}
    stats = {'rooms': 1, 'people': 2, 'away': 0, 'apps': {'online': 5, 'platforms': {}, 'versions': {}},
             'applied': {'control': {7: 3, 8: 1}}}
    assert confirmed(stats, 7) == (4, 5), 'an app on a newer one has this one too'
    assert confirmed(stats, 8) == (1, 5) and confirmed(stats, 9) == (0, 5)
    assert confirmed({'rooms': 1, 'people': 0, 'away': 0}, 7) == NO_COUNTS, 'a hub from before 5.0'
    assert confirmed({'up': False, 'why': 'asleep'}, 7) is None and confirmed(None, 7) is None and confirmed(stats, 0) is None


def test_the_overview_shows_apps_online_by_platform_and_version_and_who_confirmed():
    t = Owner(control={'version': 7, 'notice': {'id': 'n', 'text': {'en': 'Hi'}}})
    t.web.answers[STATS] = (200, rich_stats(online=6, applied={'7': 3, '6': 2},
                                            apps={'online': 6, 'platforms': {'android': 4, 'windows': 2},
                                                  'versions': {'5.0.0': 5, '5.0.1': 1}}))
    t.sign_in()
    html = t.client.get('/').text
    assert '<dt>Apps online now</dt><dd>6</dd>' in html and '<dt>People in rooms</dt><dd>5</dd>' in html
    assert 'aria-label="Apps online by platform"' in html and '<title>Android: 4</title>' in html
    assert 'aria-label="Apps online by version"' in html and '<title>5.0.1: 1</title>' in html
    assert 'Confirmed by 3 of 6 apps online' in html and 'class="chart pring"' in html and '>50%<' in html
    assert 'Apps older than 5.0 do not report' in html
    assert 'data-refresh="rooms"' in html and 'data-refresh="confirm"' in html, 'kept fresh by the script'
    fragment = t.client.get('/api/fragment/confirm')
    assert fragment.status_code == 200 and 'Confirmed by 3 of 6' in fragment.text
    fragment = t.client.get('/api/fragment/rooms')
    assert fragment.status_code == 200 and 'Apps online now' in fragment.text


def test_an_older_hub_or_a_sleeping_one_is_said_calmly():
    t = Owner(control={'version': 3})
    t.sign_in()
    html = t.client.get('/').text
    assert 'The hub does not count apps yet' in html and 'The hub cannot say which apps have v3' in html
    t.web.answers[STATS] = (503, b'')
    t.sources.forget()
    html = t.client.get('/api/fragment/confirm').text
    assert 'answered HTTP 503' in html


def test_a_publish_follows_the_apps_confirming_it_until_all_have_it():
    t = Owner()
    t.web.answers[STATS] = (200, rich_stats(online=4, applied={}))
    t.web.push_answer = ('sent', 4, '')
    t.sign_in()
    pid = propose(t, '/notice', '/notice', text_en='Hello everyone')
    page = confirm(t, pid, t.next_code())
    html = page.text
    assert 'Confirmed by 0 of 4 apps online' in html and 'data-confirm="2"' in html
    assert 'class="step active confirm-step"' in html, 'the script keeps asking'
    api = t.client.get('/api/delivery/2').json()
    assert api['confirm'] == {'done': 0, 'online': 4} and not api['done'] and 'Confirmed by 0 of 4' in api['confirm_html']
    t.web.answers[STATS] = (200, rich_stats(online=4, applied={'2': 3}))
    t.clock.advance(6)
    api = t.client.get('/api/delivery/2').json()
    assert api['confirm'] == {'done': 3, 'online': 4} and not api['done'] and '>75%<' in api['confirm_html']
    t.web.answers[STATS] = (200, rich_stats(online=4, applied={'2': 4}))
    t.clock.advance(6)
    api = t.client.get('/api/delivery/2').json()
    assert api['confirm'] == {'done': 4, 'online': 4} and api['done'], 'everyone has it: the script stops'
    assert 'Every app on the line has applied it.' in api['html'] and 'step done confirm-step' in api['html']
    # Ten minutes on, nothing is followed any more.
    t.web.answers[STATS] = (200, rich_stats(online=5, applied={'2': 4}))
    t.clock.advance(pages.CONFIRM_FOR)
    api = t.client.get('/api/delivery/2').json()
    assert api['done'] and api['confirm'] == {'done': 4, 'online': 5}


def test_with_an_older_hub_a_publish_is_not_followed_for_counts_it_never_gives():
    t = Owner()
    t.sign_in()
    pid = propose(t, '/notice', '/notice', text_en='Hello')
    confirm(t, pid, t.next_code())
    api = t.client.get('/api/delivery/2').json()
    assert api['done'] and api['confirm'] is None and 'Not counted' in api['html']


def test_the_progress_ring_and_bars():
    ring = charts.progress_ring(3, 4)
    assert 'aria-label="3 of 4 apps online confirmed"' in ring and '>75%<' in ring and 'pr-arc' in ring
    assert 'pr-arc full' in charts.progress_ring(5, 4) and '>100%<' in charts.progress_ring(5, 4)
    empty = charts.progress_ring(0, 0)
    assert 'pr-arc' not in empty and '>–<' in empty
    assert 'class="chart pring small"' in charts.progress_ring(1, 2, size=32)
    bars = charts.hbars([('Android', 4, 'android'), ('<b>', 1, 'x'), ('None', 0, 'y')], 'Apps "by" platform')
    assert bars.count('class="hbar-g"') == 2 and '&lt;b&gt;' in bars and '&quot;by&quot;' in bars
    assert charts.hbars([], 'nothing') == ''
    json.dumps(ring)  # plain text, for the script


def test_problems_apps_met_are_listed_most_copies_first_and_nothing_strange_gets_in():
    from control import pages, sources

    rows = sources._faults([
        {'sig': 'ab' * 8, 'kind': 'py', 'msg': 'KeyError: <id>', 'at': 'lyrics:find', 'count': 6, 'apps': 3,
         'first': 1, 'last': 2, 'versions': {'5.0.0': 4}, 'platforms': {'android': 6}},
        {'sig': 'nope', 'kind': 'py', 'msg': 'x', 'at': 'y', 'count': 1, 'apps': 1, 'first': 1, 'last': 1},
        {'sig': 'cd' * 8, 'kind': 'sh', 'msg': 'x', 'at': 'y', 'count': 1, 'apps': 1, 'first': 1, 'last': 1},
    ])
    assert [r['msg'] for r in rows] == ['KeyError: <id>']
    html = pages.faults_card({'faults': rows + [{**rows[0], 'msg': '<script>alert(1)</script>'}]})
    assert '3 apps' in html and '<script>' not in html
    assert 'None told' in pages.faults_card({'faults': []})

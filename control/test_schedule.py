"""Time: a pause, a switch or a notice set for later ('from'), for a while
or until a time ('until'), read in the owner's time zone; what copies older
than 4.18 (which ignore 'from') get; plans published at their time; the
welcome back; changing and lengthening a pause."""

from __future__ import annotations

import json
import re

import pytest

from control import changes, describe, livefile, timefmt
from control.conftest import START, Owner
from control.test_publish import confirm, propose, verify_as_copies_do
from control.words import DEFAULT_WELCOME

NAIROBI = 'Africa/Nairobi'


def at(ts: float, tz: str = NAIROBI) -> str:
    return timefmt.to_input(ts, tz)


def test_times_are_typed_in_the_owners_zone_and_shown_beside_utc():
    # 2027-01-05 10:00 in Nairobi (UTC+3) is 07:00 UTC.
    ts = timefmt.parse_local('2027-01-05T10:00', NAIROBI)
    assert timefmt.utc(ts) == 'Tue 5 Jan 07:00 UTC' and timefmt.abbrev(ts, NAIROBI) == 'EAT'
    assert timefmt.offset(ts, NAIROBI) == 'UTC+3' and timefmt.offset(ts, 'Asia/Kolkata') == 'UTC+5:30'
    assert timefmt.both(ts, NAIROBI, ts - 3600) == 'Today 10:00 EAT · 07:00 UTC'
    assert timefmt.both(ts, 'UTC', ts) == 'Today 07:00 UTC'
    assert timefmt.to_input(ts, NAIROBI) == '2027-01-05T10:00'
    for bad in ('tomorrow', '2027-13-01T10:00', '2027-01-05 25:00', '1999-01-01T00:00', ''):
        with pytest.raises(ValueError):
            timefmt.parse_local(bad, NAIROBI)
    assert timefmt.duration('1h') == 3600 and timefmt.duration('custom', '90', 'min') == 5400
    for args in (('2y',), ('custom', '0', 'min'), ('custom', 'x', 'h'), ('custom', '400', 'd'), ('custom', '5', 'weeks')):
        with pytest.raises(ValueError):
            timefmt.duration(*args)
    assert not timefmt.valid_zone('Mars/Base') and not timefmt.valid_zone('../etc/passwd') and timefmt.valid_zone('UTC')
    assert timefmt.span(3 * 86400 + 4 * 3600) == '3 d 4 h' and timefmt.relative(START + 90, START) == 'in 1 min'


def test_a_pause_set_for_later_is_for_copies_from_4_18_unless_the_owner_says_otherwise():
    start = START + 3 * 3600
    form = {'text_en': ['Back soon'], 'start': ['at'], 'start_at': [at(start)], 'end': ['for'], 'for': ['2h']}
    change = changes.pause({}, form, START, NAIROBI)
    entry = change.state['pause']
    assert entry['from'] == start and entry['until'] == start + 7200
    assert entry['versions'] == {'from': '4.18.0', 'to': ''}, 'older copies would pause at once: they are left out'
    assert change.starts == start and not change.plan
    assert any('only apps from 4.18.0' in w for w in change.warnings)
    assert 'from' in change.message
    # The owner's own range is kept, raised to 4.18 where it was lower.
    narrowed = changes.pause({}, {**form, 'from': ['4.16.0'], 'to': ['4.20.0']}, START, NAIROBI).state['pause']
    assert narrowed['versions'] == {'from': '4.18.0', 'to': '4.20.0'}
    higher = changes.pause({}, {**form, 'from': ['4.19.1']}, START, NAIROBI).state['pause']
    assert higher['versions']['from'] == '4.19.1'
    with pytest.raises(changes.FormError, match='up to 4.17.0'):
        changes.pause({}, {**form, 'to': ['4.17.0']}, START, NAIROBI)
    # Every copy: no limit, and a plain warning that older ones act at once.
    everyone = changes.pause({}, {**form, 'older': ['everyone']}, START, NAIROBI)
    assert 'versions' not in everyone.state['pause'] and any('act on it as soon as they get it' in w for w in everyone.warnings)
    # Plan it: nothing to sign now.
    assert changes.pause({}, {**form, 'older': ['plan']}, START, NAIROBI).plan
    # Times that make no sense are refused.
    for bad in ({**form, 'start_at': [at(START - 60)]}, {**form, 'end': ['at'], 'end_at': [at(start - 600)]},
                {**form, 'start_at': ['soon']}, {**form, 'older': ['maybe']}, {**form, 'end': ['forever']},
                {**form, 'start_at': [at(START + 400 * 86400)]}):
        with pytest.raises(changes.FormError):
            changes.pause({}, bad, START, NAIROBI)
    # Until a time, typed in the owner's zone.
    until = changes.pause({}, {'end': ['at'], 'end_at': ['2027-01-20T10:00']}, START, NAIROBI).state['pause']
    assert until['until'] == timefmt.parse_local('2027-01-20T10:00', NAIROBI)
    # A custom length.
    custom = changes.pause({}, {'end': ['for'], 'for': ['custom'], 'for_n': ['45'], 'for_unit': ['min']}, START).state['pause']
    assert custom['until'] == START + 45 * 60


def test_parts_can_be_switched_off_together_later_and_a_notice_waits_only_on_new_copies():
    start = START + 86400
    change = changes.switch_off({}, {'part': ['downloads', 'share', 'downloads'], 'start': ['at'], 'start_at': [at(start)],
                                     'end': ['for'], 'for': ['1d']}, START, NAIROBI)
    assert set(change.state['off']) == {'downloads', 'share'}
    assert change.state['off']['share'] == {'from': start, 'until': start + 86400, 'versions': {'from': '4.18.0', 'to': ''}}
    with pytest.raises(changes.FormError):
        changes.switch_off({}, {'part': []}, START)
    with pytest.raises(changes.FormError, match='as soon as they get it'):
        changes.notice({}, {'text_en': ['Soon'], 'start': ['at'], 'start_at': [at(start)]}, START, NAIROBI)
    shown = changes.notice({}, {'text_en': ['Soon'], 'start': ['at'], 'start_at': [at(start)], 'older': ['everyone']}, START, NAIROBI)
    assert shown.state['notice']['from'] == start and 'versions' not in shown.state['notice']
    assert any('older than 4.18.0' in w for w in shown.warnings), 'copies from 4.18 wait; older ones show it at once'
    assert changes.notice({}, {'text_en': ['Soon'], 'start': ['at'], 'start_at': [at(start)], 'older': ['plan']}, START, NAIROBI).plan
    assert describe.off_line('share', change.state['off']['share'], START).startswith('Sharing will be switched off')


def test_resume_says_welcome_back_in_six_languages_and_it_is_restated_until_its_time_is_up():
    state = {'pause': {'id': 'p'}}
    plain = changes.resume(state, {}, START)
    assert 'welcome' not in plain.state
    welcomed = changes.resume(state, {'welcome': ['1']}, START)
    entry = welcomed.state['welcome']
    assert entry['text'] == DEFAULT_WELCOME and set(entry['text']) == {'en', 'fr', 'es', 'pt', 'de', 'sw'}
    assert entry['id'].startswith('back-') and entry['until'] == START + 3 * 86400
    own = changes.resume(state, {'welcome': ['1'], 'welcome_en': ['Karibu tena!'], 'welcome_days': ['7']}, START).state['welcome']
    assert own['text'] == {'en': 'Karibu tena!'} and own['until'] == START + 7 * 86400
    with pytest.raises(changes.FormError):
        changes.resume(state, {'welcome': ['1'], 'welcome_days': ['30']}, START)
    kept, gone = livefile.in_force(welcomed.state, START + 86400)
    assert kept['welcome'] == entry and not gone
    kept, gone = livefile.in_force(welcomed.state, START + 4 * 86400)
    assert 'welcome' not in kept and gone == ['The welcome back, whose time is up']
    # A new pause now makes the old welcome moot.
    assert 'welcome' not in changes.pause(welcomed.state, {}, START).state
    raw = livefile.render(5, welcomed.state, int(START))
    assert list(json.loads(raw)) == ['version', 'welcome', 'signed_at']


def test_a_pause_can_be_ended_later_made_longer_or_held():
    state = {'pause': {'id': 'p', 'until': int(START + 3600)}}
    longer = changes.pause_extend(state, {'by': ['1h']}, START)
    assert longer.state['pause'] == {'id': 'p', 'until': int(START + 7200)}
    late = changes.pause_extend({'pause': {'id': 'p', 'until': int(START - 60)}}, {'by': ['15m']}, START)
    assert late.state['pause']['until'] == int(START + 900), 'from now when it has already passed'
    with pytest.raises(changes.FormError):
        changes.pause_extend({'pause': {'id': 'p'}}, {'by': ['1h']}, START)
    held = changes.pause_end(state, {'end': ['none']}, START)
    assert held.state['pause'] == {'id': 'p'}
    ended = changes.pause_end({'pause': {'id': 'p'}}, {'end': ['at'], 'end_at': [at(START + 5 * 3600)], 'welcome': ['1']}, START, NAIROBI)
    assert ended.state['pause']['until'] == ended.state['welcome']['until'] - 3 * 86400
    with pytest.raises(changes.FormError):
        changes.pause_end({}, {'end': ['none']}, START)


def test_a_pause_set_for_later_through_the_site_reaches_copies_signed_and_waiting():
    t = Owner()
    t.sign_in()
    start = t.clock() + 3600
    pid = propose(t, '/pause', '/pause', text_en='Maintenance tonight', start='at', start_at=at(start), end='for', **{'for': '1h'})
    review = t.client.get(f'/confirm/{pid}').text
    assert 'Set for' in review and 'only apps from 4.18.0' in review
    assert confirm(t, pid, t.next_code()).status_code == 200
    data = verify_as_copies_do(t.publisher.published[-1][0]['config/live.json'],
                               t.publisher.published[-1][0]['config/live.json.dsig'].decode())
    pause = data['pause']
    assert pause['from'] == int(start) - int(start) % 60 and pause['until'] == pause['from'] + 3600
    overview = t.client.get('/').text
    assert 'A pause starts' in overview and 'Pause set' in overview


def test_a_plan_waits_publishes_nothing_and_is_published_at_its_time():
    t = Owner(state=True)
    t.sign_in()
    start = t.clock() + 2 * 3600
    done = t.post('/pause', '/pause', text_en='Planned break', start='at', start_at=at(start), older='plan', end='for', **{'for': '30m'})
    assert done.status_code == 200 and 'Kept as a plan' in done.text and not t.publisher.published
    [plan] = t.site.account.plans
    assert plan['route'] == 'pause' and plan['due'] == int(start) - int(start) % 60
    assert 'Planned break' in t.client.get('/timeline').text
    ics = t.client.get(f'/plans/{plan["id"]}.ics')
    assert ics.status_code == 200 and ics.headers['content-type'].startswith('text/calendar')
    assert 'attachment' in ics.headers['content-disposition'] and 'BEGIN:VEVENT' in ics.text and 'Dannify: Pause all apps' in ics.text
    assert re.search(r'DTSTART:\d{8}T\d{6}Z', ics.text)
    # Not due yet: the overview does not nag. Due: it shows it, ready to publish.
    assert 'Plans due now' not in t.client.get('/').text
    t.clock.advance(2 * 3600)
    t.sign_in()
    assert 'Plans due now' in t.client.get('/').text
    run = t.post(f'/plans/{plan["id"]}/run', '/timeline')
    assert run.status_code == 303 and run.headers['location'].startswith('/confirm/')
    assert confirm(t, run.headers['location'].rsplit('/', 1)[1], t.next_code()).status_code == 200
    data = json.loads(t.publisher.published[-1][0]['config/live.json'])
    assert data['pause']['text'] == {'en': 'Planned break'} and 'from' not in data['pause'], 'it starts as it is published'
    assert data['pause']['until'] == data['signed_at'] + 1800
    assert t.site.account.plans == [], 'a published plan is done'
    # Removing a plan publishes nothing.
    t.post('/pause', '/pause', text_en='Another', start='at', start_at=at(t.clock() + 7200), older='plan')
    pid = t.site.account.plans[0]['id']
    t.post(f'/plans/{pid}/drop', '/timeline')
    assert t.site.account.plans == [] and len(t.publisher.published) == 1


def test_without_a_state_repository_there_are_no_plans_only_the_reason():
    t = Owner()
    t.sign_in()
    page = t.client.get('/pause').text
    assert 'value="plan" disabled' in page
    done = t.post('/pause', '/pause', text_en='x', start='at', start_at=at(t.clock() + 7200), older='plan')
    assert done.status_code == 400 and 'Plans are kept in the state repository' in done.text and not t.publisher.published


def test_ready_words_fill_all_six_languages_without_the_script():
    t = Owner()
    t.sign_in()
    page = t.post('/pause', '/pause', template='pause:maintenance', end='for', **{'for': '6h'})
    assert page.status_code == 200 and not t.publisher.published
    for lang in ('en', 'fr', 'es', 'pt', 'de', 'sw'):
        assert re.search(rf'name="text_{lang}"[^>]*>[^<]+</textarea>', page.text), lang
    assert 'Dannify imesimama kwa muda' in page.text and 'value="6h" checked' in page.text


def test_the_end_and_length_of_a_pause_change_from_the_site():
    t = Owner(control={'version': 3, 'pause': {'id': 'p', 'until': int(START + 3600)}})
    t.sign_in()
    page = t.client.get('/pause').text
    assert 'Make it longer' in page and 'Resume every app' in page
    pid = propose(t, '/pause/extend', '/pause', by='1d')
    assert confirm(t, pid, t.next_code()).status_code == 200
    assert json.loads(t.publisher.published[-1][0]['config/live.json'])['pause']['until'] == int(START + 3600 + 86400)
    pid = propose(t, '/resume', '/pause', welcome='1', welcome_en='We are back!')
    assert confirm(t, pid, t.next_code()).status_code == 200
    data = json.loads(t.publisher.published[-1][0]['config/live.json'])
    assert 'pause' not in data and data['welcome']['text'] == {'en': 'We are back!'}

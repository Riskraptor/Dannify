"""Some copies only (a steady share, or devices by their install ids) on a
pause and on parts, kept to copies from 5.0 that understand it, and said
plainly; and a notice's link, https only, in the six languages."""

from __future__ import annotations

import json

import pytest

from control import changes, describe, livefile
from control.conftest import START, Owner
from control.test_publish import confirm, propose

A = 'a' * 32
B = '0123456789abcdef' * 2


def test_a_share_of_copies_is_steady_and_only_for_copies_from_5_0():
    found = changes.pause({}, {'share': ['10'], 'text_en': ['Trying a fix']}, START)
    entry = found.state['pause']
    assert entry['percent'] == 10 and entry['versions'] == {'from': '5.0.0', 'to': ''}
    assert found.message == 'Pause 10% of copies: Trying a fix (owner)'
    assert any('only apps from 5.0.0 can tell' in w for w in found.warnings)
    other = changes.switch_off({}, {'part': ['downloads'], 'share': ['other'], 'share_n': ['37']}, START)
    assert other.state['off']['downloads']['percent'] == 37
    assert other.message == 'Switch off downloads for 37% of copies (owner)'
    every = changes.switch_off({}, {'part': ['downloads'], 'share': ['100']}, START)
    assert 'percent' not in every.state['off']['downloads'] and 'versions' not in every.state['off']['downloads']
    # Set for later too: the copies it is for are ones that wait for the time.
    later = changes.pause({}, {'share': ['10'], 'start': ['at'], 'start_at': ['2027-01-16T10:00'], 'older': ['limit']},
                          START, 'UTC')
    assert later.state['pause']['versions'] == {'from': '5.0.0', 'to': ''}
    assert any('the apps it is for wait for that time' in w for w in later.warnings)
    assert not any('4.18' in w for w in later.warnings), 'nothing said about older copies: they are left out'
    # A range already above 5.0 stays; one below it cannot be kept to it.
    kept = changes.pause({}, {'share': ['5'], 'from': ['5.1.0']}, START)
    assert kept.state['pause']['versions'] == {'from': '5.1.0', 'to': ''}
    for form in ({'share': ['5'], 'to': ['4.18.0']}, {'share': ['7']}, {'share': ['other'], 'share_n': ['0']},
                 {'share': ['other'], 'share_n': ['101']}, {'share': ['other'], 'share_n': ['ten']}):
        with pytest.raises(changes.FormError):
            changes.pause({}, form, START)


def test_devices_by_install_id_are_checked_one_by_one():
    text = f'{A.upper()}\n  "{B}", {A}\r\n\n'
    found = changes.switch_off({}, {'part': ['rooms'], 'devices': [text]}, START)
    entry = found.state['off']['rooms']
    assert entry['devices'] == [A, B], 'lower case, once each, in order'
    assert entry['versions'] == {'from': '5.0.0', 'to': ''}
    assert found.message == 'Switch off rooms for 2 devices (owner)'
    with pytest.raises(changes.FormError) as caught:
        changes.switch_off({}, {'part': ['rooms'], 'devices': [f'{A}\nnot-an-id']}, START)
    assert 'Line 2' in str(caught.value) and 'not-an-id' in str(caught.value)
    with pytest.raises(changes.FormError) as caught:
        changes.switch_off({}, {'part': ['rooms'], 'devices': [A], 'share': ['10']}, START)
    assert 'not both' in str(caught.value)
    many = '\n'.join(f'{i:032x}' for i in range(livefile.MAX_DEVICES + 1))
    with pytest.raises(changes.FormError) as caught:
        changes.switch_off({}, {'part': ['rooms'], 'devices': [many]}, START)
    assert 'At most 200' in str(caught.value)


def test_who_it_is_for_is_said_plainly_everywhere():
    assert describe.who({'percent': 10}) == 'for 10% of apps'
    assert describe.who({'devices': [A]}) == 'for 1 device' and describe.who({'devices': [A, B]}) == 'for 2 devices'
    assert describe.who({}) == '' and describe.who({'percent': 100}) == ''
    line = describe.off_line('downloads', {'percent': 25, 'versions': {'from': '5.0.0', 'to': ''}}, START)
    assert line == 'Downloads switched off (for 25% of apps; version 5.0.0 and newer).'
    changed, _ = describe.changes({'off': {'downloads': {'percent': 10}}}, {'off': {'downloads': {'percent': 25}}}, START)
    assert changed == ['Changed: Downloads switched off (for 25% of apps).']
    assert 'for 2 devices' in describe.pause_line({'id': 'p', 'devices': [A, B]}, START)


def test_a_welcome_after_a_pause_for_some_copies_goes_to_the_same_copies():
    paused = changes.pause({}, {'share': ['10'], 'id': ['try-1'], 'platforms': ['android']}, START)
    back = changes.resume(paused.state, {'welcome': ['1']}, START + 60)
    welcome = back.state['welcome']
    assert welcome['id'] == 'try-1' and welcome['percent'] == 10, 'the same name, so the same share'
    assert welcome['platforms'] == ['android'] and welcome['versions'] == {'from': '5.0.0', 'to': ''}
    named = changes.pause({}, {'devices': [A]}, START)
    ends = changes.pause_end(named.state, {'end': ['for'], 'for': ['1h'], 'welcome': ['1']}, START, 'UTC')
    assert ends.state['welcome']['devices'] == [A] and ends.state['welcome']['id'].startswith('back-')
    plain = changes.resume({'pause': {'id': 'p'}}, {'welcome': ['1']}, START)
    assert set(plain.state['welcome']) == {'id', 'text', 'until'}


def test_the_forms_offer_it_and_the_review_says_who_it_is_for():
    t = Owner(state=True, control={'version': 4, 'off': {'share': {'percent': 25, 'versions': {'from': '5.0.0', 'to': ''}},
                                                         'rooms': {'devices': [A, B], 'versions': {'from': '5.0.0', 'to': ''}}}})
    t.sign_in()
    for path in ('/pause', '/parts'):
        html = t.client.get(path).text
        assert 'name="share" value="10"' in html and 'type="range" name="share_n"' in html and 'name="devices"' in html
        assert 'A steady share' in html and 'install id' in html
    html = t.client.get('/parts?part=share').text
    assert 'name="share" value="25" checked' in html, 'changing a part starts from what it says now'
    html = t.client.get('/parts?part=rooms').text
    assert f'{A}\n{B}</textarea>' in html
    assert 'Sharing switched off (for 25% of apps; version 5.0.0 and newer)' in t.client.get('/').text
    pid = propose(t, '/pause', '/pause', share='other', share_n='3', text_en='Checking something')
    review = t.client.get(f'/confirm/{pid}').text
    assert 'for 3% of apps' in review and 'only apps from 5.0.0 can tell' in review
    done = confirm(t, pid, t.next_code())
    assert done.status_code == 200
    files, _ = t.publisher.published[-1]
    pause = json.loads(files[livefile.PATH])['pause']
    assert pause['percent'] == 3 and pause['versions'] == {'from': '5.0.0', 'to': ''}


def test_a_plan_keeps_its_share_and_devices():
    t = Owner(state=True)
    t.sign_in()
    page = t.client.get('/parts')
    many = '\n'.join(f'{i:032x}' for i in range(150))
    at = '2027-01-16T10:00'
    done = t.client.post('/parts/off', data={'csrf': t.csrf(page.text), 'part': 'downloads', 'devices': many,
                                             'start': 'at', 'start_at': at, 'older': 'plan'})
    assert done.status_code == 200 and 'Kept as a plan' in done.text
    plan = t.site.account.plans[0]
    assert plan['form']['devices'] == [many], 'every id, not cut short'
    t.clock.advance(2 * 86400)
    t.sign_in()
    pid = propose(t, f'/plans/{plan["id"]}/run', '/timeline')
    assert 'for 150 devices' in t.client.get(f'/confirm/{pid}').text


def test_a_notice_can_carry_a_safe_link_in_six_languages():
    found = changes.notice({}, {'text_en': ['New version'], 'text_sw': ['Toleo jipya'], 'link': ['https://dannify.app/news?v=5'],
                                'link_text_en': ['Read more'], 'link_text_fr': ['En savoir plus']}, START)
    entry = found.state['notice']
    assert entry['link'] == 'https://dannify.app/news?v=5'
    assert entry['link_text'] == {'en': 'Read more', 'fr': 'En savoir plus'} and entry['text']['sw'] == 'Toleo jipya'
    assert found.message == 'Notice: New version (link to dannify.app) (owner)'
    assert 'With “Read more” opening dannify.app.' in describe.notice_line(entry, START)
    for bad in ('http://dannify.app', 'javascript:alert(1)', 'https://user:pw@dannify.app/', 'https://localhost/x',
                'https://dannify.app/a b', 'https://dannify.app/"x"', 'https://xn--  .com', 'https://dannify', 'ftp://x.org',
                'https://dannify.app:99999/', 'https://' + 'a' * 300 + '.com', 'https://dann<ify>.app'):
        with pytest.raises(changes.FormError):
            changes.notice({}, {'text_en': ['Hi'], 'link': [bad]}, START)
    with pytest.raises(changes.FormError) as caught:
        changes.notice({}, {'text_en': ['Hi'], 'link_text_en': ['Read more']}, START)
    assert 'Add the link' in str(caught.value)
    with pytest.raises(changes.FormError):
        changes.notice({}, {'text_en': ['Hi'], 'link': ['https://x.org'], 'link_text_en': ['x' * 41]}, START)


def test_the_notice_page_shows_the_link_in_its_preview():
    t = Owner(control={'version': 2, 'notice': {'id': 'n', 'text': {'en': 'Out now'}, 'link': 'https://dannify.app/5',
                                                'link_text': {'en': 'See what is new'}}})
    t.sign_in()
    html = t.client.get('/notice').text
    assert 'name="link"' in html and 'name="link_text_sw"' in html and 'data-link-input' in html
    assert '<b>See what is new</b><small data-pv-host>dannify.app</small>' in html
    pid = propose(t, '/notice', '/notice', text_en='Hello', link='https://example.org/n', link_text_en='Open it')
    review = t.client.get(f'/confirm/{pid}').text
    assert '<b>Open it</b><small data-pv-host>example.org</small>' in review
    assert 'Apps show the link only once the app knows how' in review

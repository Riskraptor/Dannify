"""The calm, step-by-step site: the home page's status cards, the menu and
the tabs along the bottom, each change as a guided flow (one decision per
step, every field still sent in one form, working without the script), the
check-and-confirm page and the plain result after it, light and dark, and
the friendly empty states."""

from __future__ import annotations

import json
import re

from control import describe, pages, ui
from control.conftest import START, Owner, rich_stats
from control.test_lyrics import TOKEN, submission
from control.test_publish import confirm, propose

STATS = 'https://dannify-relay.onrender.com/stats'


def flow_steps(html: str) -> list[str]:
    """The titles of the guided flow's steps on a page, in order."""

    return re.findall(r'<section class="flow-step[^"]*" data-step="\d+" aria-labelledby="[^"]+">'
                      r'<header class="fs-head"><p class="fs-count">Step \d+ of \d+</p><h2 id="[^"]+">([^<]+)</h2>', html)


def test_each_change_is_a_short_guided_flow_with_one_decision_per_step():
    t = Owner(state=True)
    t.sign_in()
    expected = {
        '/pause': ['What people will see', 'When', 'Which apps'],
        '/parts': ['Which parts', 'What people are told', 'When', 'Which apps'],
        '/notice': ['The message', 'A link (optional)', 'When'],
        '/lease': ['How long', 'Fresh files only?', 'What a stopped app says (optional)'],
        '/limits': ['Chat in a room', 'Music left paused', 'What can be sent'],
    }
    for path, titles in expected.items():
        html = t.client.get(path).text
        assert flow_steps(html) == titles, (path, flow_steps(html))
        # The steps, then the check and the result, numbered in the stepper.
        assert html.count('class="st-t"') >= len(titles) + 2 and '>Check &amp; confirm<' in html and '>Done<' in html
        # Back and Next only move between steps (the script); the last button sends the form.
        assert html.count('data-next') == len(titles) - 1 and html.count('data-back') == len(titles) - 1
        assert not re.search(r'<button(?![^>]*type="button")[^>]*data-next', html), 'Next never sends the form'
        last = html.split('data-flow>', 1)[1].rsplit('<section class="flow-step', 1)[1]
        assert re.search(r'<button class="btn (primary|danger) big" data-busy>', last), path
    # The two updates are flows too, each in its own choice.
    html = t.client.get('/updates').text
    assert flow_steps(html) == ['Which version', 'Why (optional)', 'The fix', 'What it puts right']
    assert '<details class="choice big" id="required">' in html and '<details class="choice big" id="emergency">' in html
    assert '<details class="choice big" id="emergency" open>' in t.client.get('/emergency').text
    assert '<details class="choice big" id="required" open>' in t.client.get('/required').text


def test_a_flow_still_sends_every_field_in_one_form_and_goes_to_the_check():
    t = Owner(state=True)
    t.sign_in()
    html = t.client.get('/pause').text
    form = re.search(r'<form method="post" action="/pause"[^>]*>(.*?)</form>', html, re.S).group(1)
    for name in ('text_en', 'text_sw', 'start', 'start_at', 'older', 'end', 'for', 'end_at', 'platforms', 'from', 'to',
                 'share', 'devices', 'id', 'csrf', '_form'):
        assert f'name="{name}"' in form, name
    pid = propose(t, '/pause', '/pause', text_en='Back soon', end='for', **{'for': '1h'})
    review = t.client.get(f'/confirm/{pid}').text
    # The check: the steps behind, this one now, the result next.
    assert re.search(r'<li class="done"><span class="st-n"><svg[^>]*>.*?</svg></span><span class="st-t">Your choices</span>', review)
    assert '<li class="on" aria-current="step"><span class="st-n">2</span><span class="st-t">Check &amp; confirm</span>' in review
    assert 'Here is what will change' in review and 'Every app is paused, showing “Back soon”' in review
    assert '<button class="btn danger big" data-busy>Confirm and publish</button>' in review, 'a pause is a stop: red'
    assert 'Cancel: change nothing' in review and 'data-publish' in review
    # What only a developer needs is there, folded away.
    assert '<details class="tech">' in review and '&quot;version&quot;' in review


def test_after_the_code_the_result_says_plainly_what_changed():
    t = Owner(state=True, control={'version': 3})
    t.sign_in()
    pid = propose(t, '/notice', '/notice', text_en='New lyrics are here')
    review = t.client.get(f'/confirm/{pid}').text
    assert '<button class="btn primary big" data-busy>Confirm and publish</button>' in review, 'an announcement is not a stop'
    done = confirm(t, pid, t.next_code())
    assert done.status_code == 200
    html = done.text
    assert 'Done. Here is what changed' in html and 'Published · version 4' in html
    assert 'Everyone sees once: “New lyrics are here”' in html, 'the lines that changed, in words'
    assert '<li class="on done" aria-current="step"><span class="st-n"><svg' in html, 'every step ticked'
    assert 'href="/history"' in html and 'Back to Home' in html
    # Another session has nothing to say about it, and says it from the file.
    other = t.new_client()
    t.sign_in(other, address='198.51.100.4')
    assert 'Notice: New lyrics are here' in other.get('/published/4').text


def test_the_home_page_starts_with_friendly_status_cards():
    t = Owner(state=True, control={'version': 5, 'off': {'downloads': {}, 'share': {}}})
    t.web.answers[STATS] = (200, rich_stats(online=6, applied={'5': 2}))
    for video in ('aaaaaaaaaaa', 'bbbbbbbbbbb'):
        sent = t.new_client().post('/api/lyrics', content=json.dumps(submission(video_id=video)).encode(),
                                   headers={'authorization': f'Bearer {TOKEN}', 'content-type': 'application/json'})
        assert sent.status_code == 202
    t.sign_in()
    html = t.client.get('/').text
    stats = html.split('<div class="stats">', 1)[1].split('What would you like to do?', 1)[0]
    assert '<span class="tile-l">Apps online now</span><span class="tile-v">6</span>' in stats
    assert '5 listening together in 2 rooms' in stats and 'data-refresh="online"' in stats
    assert '<span class="tile-l">Newest version</span><span class="tile-v">v4.16.0</span>' in stats
    assert 'Most apps online run 5.0.0 (5)' in stats
    assert '<span class="tile-l">Paused now</span><span class="tile-v">2 parts</span>' in stats and 'Downloads, Sharing' in stats
    assert '<span class="tile-l">Lyrics to review</span><span class="tile-v">2</span>' in stats
    # Then what to do, in plain words; the developer's details folded away.
    assert html.index('What would you like to do?') < html.index('In force right now') < html.index('Technical details')
    assert '<details class="tech"><summary>' in html and 'The next file is version' in html


def test_the_menu_is_plain_words_with_tabs_along_the_bottom_on_a_phone():
    t = Owner(state=True)
    t.new_client().post('/api/lyrics', content=json.dumps(submission()).encode(),
                        headers={'authorization': f'Bearer {TOKEN}', 'content-type': 'application/json'})
    t.sign_in()
    html = t.client.get('/lyrics').text
    for words in ('Home', 'Pause apps', 'Switch parts off', 'Announcements', 'Updates', 'Lyrics', 'Plans &amp; timeline',
                  'History', 'Room limits', 'Offline time', 'Servers', 'Security', 'Settings'):
        assert f'<span>{words}</span>' in html, words
    tabs = html.split('<nav class="tabbar"', 1)[1].split('</nav>', 1)[0]
    assert 'href="/lyrics" aria-current="page"' in tabs and '<label for="nav-toggle" class="tab-link more">' in tabs
    assert tabs.count('class="badge"') == 1 and '>1</span>' in tabs, 'lyrics waiting, on the tab'
    # A page that is not a tab lights up "More" instead.
    tabs = t.client.get('/limits').text.split('<nav class="tabbar"', 1)[1]
    assert 'class="tab-link more on"' in tabs


def test_light_or_dark_follows_the_device_unless_the_owner_picks_one():
    t = Owner()
    t.sign_in()
    page = t.client.get('/').text
    assert 'data-theme="auto"' in page and '<meta name="color-scheme" content="light dark">' in page
    assert page.count('<meta name="theme-color"') == 2
    done = t.post('/settings', '/settings', tz='Africa/Nairobi', motion='auto', theme='dark')
    assert done.status_code == 303 and 'tz:Africa/Nairobi|m:auto|t:dark' in done.headers['set-cookie']
    page = t.client.get('/').text
    assert 'data-theme="dark"' in page and '<meta name="color-scheme" content="dark">' in page
    assert 'name="theme" value="dark" checked' in t.client.get('/settings').text
    bad = t.post('/settings', '/settings', tz='Africa/Nairobi', motion='auto', theme='purple')
    assert bad.status_code == 303 and 'set-cookie' not in bad.headers
    # A choice saved before the redesign (no theme) still counts, as "as the device says".
    t.client.cookies.set('__Host-dn-prefs', 'tz:America/New_York|m:reduce')
    page = t.client.get('/').text
    assert 'data-theme="auto"' in page and 'data-tz="America/New_York"' in page and 'data-motion="reduce"' in page
    css = t.client.get('/static/style.css').text
    assert '@media (prefers-color-scheme: dark)' in css and ':root[data-theme="dark"]' in css
    assert ':root:not([data-theme="light"])' in css


def test_the_apps_online_card_keeps_itself_fresh():
    t = Owner()
    t.web.answers[STATS] = (200, rich_stats(online=9))
    t.sign_in()
    body = t.client.get('/api/fragment/online')
    assert body.status_code == 200 and 'data-fragment-body="online"' in body.text
    assert '<span class="tile-v">9</span>' in body.text
    t.web.answers[STATS] = (503, b'')
    t.sources.forget()
    assert 'The relay is not answering' in t.client.get('/api/fragment/online').text
    assert 'Asking the relay' in pages.online_tile(None)
    assert 'does not count apps yet' in pages.online_tile({'rooms': 1, 'people': 0, 'away': 0})
    assert t.new_client().get('/api/fragment/online').status_code == 401


def test_quiet_pages_say_so_kindly():
    t = Owner(state=True)
    t.sign_in()
    assert 'All caught up' in t.client.get('/lyrics').text
    assert 'None approved yet' in t.client.get('/lyrics?tab=approved').text
    assert 'No plans' in t.client.get('/timeline').text
    assert 'Every part is on' in t.client.get('/parts').text
    assert 'No announcement is showing' in t.client.get('/notice').text
    assert 'Nothing published yet' in t.client.get('/history').text


def test_pausing_while_paused_offers_three_plain_choices():
    t = Owner(control={'version': 2, 'pause': {'id': 'p', 'until': int(START + 3600)}})
    t.sign_in()
    html = t.client.get('/pause').text
    assert html.count('<details class="choice" name="pause-what"') == 3
    assert 'Resume every app' in html and 'Make it longer' in html and 'Change when it ends' in html
    assert 'Start a different pause instead' in html, 'a new pause, folded away'


def visible_words(html: str) -> str:
    """What a reader sees: no tags, attributes, scripts or code."""

    html = re.sub(r'<(script|pre|code|textarea)\b.*?</\1>', ' ', html, flags=re.S)
    return re.sub(r'<[^>]+>', ' ', html)


def test_the_owner_reads_apps_never_copies_while_the_records_keep_their_words():
    t = Owner(state=True, control={'version': 3, 'off': {'share': {'percent': 10}}, 'lease': {'days': 30},
                                   'pause': {'id': 'p', 'until': int(START + 3600)}})
    t.sign_in()
    pid = propose(t, '/pause/end', '/pause', end='for', **{'for': '6h'})
    assert confirm(t, pid, t.next_code()).status_code == 200
    pid = propose(t, '/resume', '/pause')
    review = t.client.get(f'/confirm/{pid}').text
    # The record says what it always said; the page says "apps".
    assert 'Recorded as “Resume all copies (owner)”' in review
    assert 'Every app runs again: the pause ends.' in review
    assert confirm(t, pid, t.next_code()).status_code == 200
    assert t.publisher.published[-1][1].splitlines()[0] == 'Resume all copies (owner)', 'the commit is unchanged'
    history = t.client.get('/history').text
    assert '<b>Resume all apps</b>' in history and 'Resume all copies' not in visible_words(history)
    for path in ('/', '/pause', '/parts', '/parts?part=share', '/notice', '/updates', '/lease', '/limits', '/timeline',
                 '/history', '/account', '/settings', '/lyrics'):
        words = visible_words(t.client.get(path).text)
        assert not re.search(r'\bcopies\b|\bcopy\b', words, re.I), (path, re.findall(r'.{40}\bcop(?:y|ies)\b.{20}', words, re.I))
    assert describe.on_screen('Pause 10% of copies: copies of the songs') == 'Pause 10% of apps: copies of the songs', \
        'only the phrases the site wrote, never the owner’s own words'
    assert describe.on_screen('Emergency fix 5.1.1 for copies from 5.0.0: x') == 'Emergency fix 5.1.1 for apps from 5.0.0: x'


def test_a_long_title_is_never_cut_short():
    t = Owner(state=True)
    t.sign_in()
    pid = propose(t, '/notice', '/notice', text_en='Hello')
    assert '<h1 class="page-title">Check and confirm</h1>' in t.client.get(f'/confirm/{pid}').text
    css = t.client.get('/static/style.css').text
    rule = re.search(r'\.page-title \{[^}]*\}', css).group(0)
    assert 'text-overflow' not in rule and 'nowrap' not in rule and '-webkit-line-clamp: 2' in rule
    js = t.client.get('/static/app.js').text
    assert 'TOAST_FOR = 4400' in js and 'function placeToasts' in js, 'toasts fade in about 4 s, clear of the buttons'
    assert 'toast-out 0.4s 4s' in css


def test_the_stepper_and_the_empty_state_escape_what_they_are_given():
    html = ui.stepper(['<b>one</b>', 'two'], 1, finished=True)
    assert '&lt;b&gt;one&lt;/b&gt;' in html and '<li class="on done" aria-current="step">' in html
    assert '&lt;script&gt;' in ui.empty('<script>')
    assert ui.flow([('A', '', 'x'), ('B', '', 'y')], finish='<go>').count('&lt;go&gt;') == 1

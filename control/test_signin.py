"""Signing in, end to end through the site: right, wrong, locked out; a
code used twice; forms from elsewhere; sessions that end."""

from __future__ import annotations

import re

from control.conftest import PASSWORD, PHRASE, SITE, USER, Owner
from control.web import COOKIE, HEADERS


def test_the_owner_signs_in_in_two_steps_with_a_new_session_id_after_each():
    t = Owner()
    assert t.client.get('/').headers['location'] == '/signin', 'nothing without signing in'
    page = t.client.get('/signin')
    assert page.status_code == 200 and 'Security phrase' in page.text
    visitor = t.cookie()
    cookie = page.headers['set-cookie']
    assert cookie.startswith(f'{COOKIE}=') and 'Secure' in cookie and 'HttpOnly' in cookie
    assert 'SameSite=strict' in cookie or 'SameSite=Strict' in cookie
    assert 'Path=/' in cookie and 'Domain' not in cookie
    done = t.client.post('/signin', data={'csrf': t.csrf(page.text), 'username': USER, 'password': PASSWORD, 'phrase': PHRASE})
    assert done.status_code == 303 and done.headers['location'] == '/signin/code'
    waiting = t.cookie()
    assert waiting != visitor
    assert t.client.get('/').headers['location'] == '/signin', 'not signed in after the first step'
    page = t.client.get('/signin/code')
    done = t.client.post('/signin/code', data={'csrf': t.csrf(page.text), 'code': t.next_code()})
    assert done.status_code == 303 and done.headers['location'] == '/'
    owner = t.cookie()
    assert owner not in (visitor, waiting)
    overview = t.client.get('/')
    assert overview.status_code == 200 and 'Every app is running' in overview.text
    # The old ids are dead.
    assert t.new_client().get('/', headers={'cookie': f'{COOKIE}={owner}'}).status_code == 200
    assert t.new_client().get('/', headers={'cookie': f'{COOKIE}={waiting}'}).status_code == 303


def test_a_wrong_part_says_nothing_about_which_part_was_wrong():
    t = Owner()
    answers = [
        t.first_step(user='someone-else'),
        t.first_step(password='not the password at all'),
        t.first_step(phrase='not the phrase at all either'),
    ]
    for done in answers:
        assert done.status_code == 401
        assert 'That did not match. Check all three and try again.' in done.text
    bodies = {a.text.replace(t.csrf(a.text), '') for a in answers}
    assert len(bodies) == 1, 'the same page whichever was wrong'


def test_five_wrong_tries_lock_the_address_out_even_for_the_right_answer():
    t = Owner()
    for _ in range(5):
        assert t.first_step(password='wrong password here').status_code == 401
    locked = t.first_step()
    assert locked.status_code in (200, 429) and 'Too many wrong tries from here' in locked.text
    assert '/signin/code' not in locked.headers.get('location', '')
    # Another address is not locked out.
    other = t.new_client()
    assert t.first_step(other, address='198.51.100.9').status_code == 303
    # After the wait, the right answer works again.
    t.clock.advance(15 * 60 + 1)
    assert t.first_step().status_code == 303


def test_wrong_tries_behind_the_same_render_proxy_lock_out_only_whoever_made_them():
    # Render hands every request on from a few private addresses of its own:
    # those are not the visitor, and the owner is not locked out by them.
    t = Owner()
    for n in range(5):
        t.first_step(password='wrong password here', address=f'198.51.100.{n}, 192.0.2.66, 172.70.1.2, 10.24.198.78')
    locked = t.first_step(address='192.0.2.66, 172.70.1.2, 10.24.198.78')
    assert 'Too many wrong tries from here' in locked.text
    owner = t.new_client()
    assert t.first_step(owner, address='203.0.113.7, 172.70.1.2, 10.24.198.78').status_code == 303


def test_twenty_wrong_tries_lock_everyone_out():
    t = Owner()
    for n in range(20):
        t.first_step(t.new_client(), password='wrong password here', address=f'192.0.2.{n + 1}')
    shut = t.first_step(t.new_client(), address='198.51.100.200')
    assert 'Signing in is closed for now' in shut.text and shut.status_code in (200, 429)
    t.clock.advance(3601)
    assert t.first_step(t.new_client(), address='198.51.100.200').status_code == 303


def test_a_code_already_used_is_refused():
    t = Owner()
    t.sign_in()
    used = t.code()
    page = t.client.get('/')
    t.client.post('/signout', data={'csrf': t.csrf(page.text)})
    assert t.client.get('/').status_code == 303
    assert t.first_step().status_code == 303
    page = t.client.get('/signin/code')
    again = t.client.post('/signin/code', data={'csrf': t.csrf(page.text), 'code': used})
    assert again.status_code == 401 and 'Each code works once' in again.text
    page = t.client.get('/signin/code')
    assert t.client.post('/signin/code', data={'csrf': t.csrf(page.text), 'code': t.next_code()}).status_code == 303


def test_three_wrong_codes_end_the_attempt():
    t = Owner()
    t.first_step()
    for _ in range(2):
        page = t.client.get('/signin/code')
        assert t.client.post('/signin/code', data={'csrf': t.csrf(page.text), 'code': '000000'}).status_code == 401
    page = t.client.get('/signin/code')
    done = t.client.post('/signin/code', data={'csrf': t.csrf(page.text), 'code': '000000'})
    assert 'Too many wrong codes' in done.text
    assert t.client.get('/signin/code').headers['location'] == '/signin'


def test_forms_from_anywhere_else_are_refused():
    t = Owner()
    page = t.client.get('/signin')
    form = {'csrf': t.csrf(page.text), 'username': USER, 'password': PASSWORD, 'phrase': PHRASE}
    assert t.client.post('/signin', data={**form, 'csrf': 'x' * 43}).status_code == 403
    assert t.client.post('/signin', data={k: v for k, v in form.items() if k != 'csrf'}).status_code == 403
    assert t.client.post('/signin', data=form, headers={'origin': 'https://evil.example'}).status_code == 403
    assert t.client.post('/signin', data=form, headers={'sec-fetch-site': 'cross-site'}).status_code == 403
    # No Origin and no Sec-Fetch-Site: nothing says it is from here.
    bare = t.new_client()
    del bare.headers['origin']
    del bare.headers['sec-fetch-site']
    assert bare.post('/signin', data=form, headers={'cookie': f'{COOKIE}={t.cookie()}'}).status_code == 403
    # "Origin: null" (what no-referrer makes a browser send) with the
    # browser's own Sec-Fetch-Site: same-origin is from here.
    done = t.client.post('/signin', data=form, headers={'origin': 'null'})
    assert done.status_code == 303
    # Signed in, a change from elsewhere is refused too, and nothing is proposed.
    page = t.client.get('/signin/code')
    t.client.post('/signin/code', data={'csrf': t.csrf(page.text), 'code': t.next_code()})
    page = t.client.get('/pause')
    refused = t.client.post('/pause', data={'csrf': t.csrf(page.text), 'text_en': 'x'}, headers={'origin': 'https://evil.example'})
    assert refused.status_code == 403
    assert t.client.post('/pause', data={'csrf': 'wrong', 'text_en': 'x'}).status_code == 403
    assert not t.publisher.published


def test_a_session_ends_after_fifteen_idle_minutes_and_after_eight_hours():
    t = Owner()
    t.sign_in()
    t.clock.advance(14 * 60)
    assert t.client.get('/').status_code == 200
    t.clock.advance(15 * 60 + 1)
    assert t.client.get('/').headers['location'] == '/signin'
    t.sign_in()
    for _ in range(8 * 6 - 1):
        t.clock.advance(10 * 60)
        assert t.client.get('/pause').status_code == 200
    t.clock.advance(10 * 60 + 1)
    assert t.client.get('/pause').headers['location'] == '/signin'


def test_signing_out_ends_the_session():
    t = Owner()
    t.sign_in()
    page = t.client.get('/')
    done = t.client.post('/signout', data={'csrf': t.csrf(page.text)})
    assert done.headers['location'] == '/signin' and 'Max-Age=0' in done.headers['set-cookie']
    assert t.client.get('/').headers['location'] == '/signin'


def test_every_answer_carries_the_security_headers():
    t = Owner()
    for answer in (t.client.get('/signin'), t.client.get('/nowhere'), t.client.get('/static/style.css'),
                   t.client.get('/'), t.client.get('/healthz')):
        for name, value in HEADERS.items():
            assert answer.headers.get(name) == value, (answer.request.url, name)
        assert 'server' not in answer.headers
    csp = HEADERS['Content-Security-Policy']
    assert "default-src 'none'" in csp and "script-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert "require-trusted-types-for 'script'" in csp and 'unsafe' not in csp
    page = t.client.get('/signin').text
    assert 'http://' not in page and 'fonts.' not in page
    scripts = re.findall(r'<script[^>]*>(.*?)</script>', page, re.S)
    assert scripts == [''] and re.search(r'<script src="/static/app\.js\?v=[0-9a-f]{12}" integrity="sha384-', page)
    assert ' style=' not in page and '<style' not in page, 'no inline style either'


def test_only_the_sites_own_host_is_served():
    t = Owner()
    assert t.client.get('/signin', headers={'host': 'evil.example'}).status_code == 421
    assert t.client.get('/healthz', headers={'host': 'internal'}).status_code == 200
    assert SITE.endswith('testserver')

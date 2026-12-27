"""Every page, as the owner sees it: it is there, it keeps to the CSP (no
inline script or style), every form that changes something carries the
CSRF token, the script and stylesheet are this site's own and pinned, the
times are in the owner's zone, and the QR code is a real one."""

from __future__ import annotations

import hashlib
import re

import pytest

from control import qr, timefmt
from control.conftest import START, Owner

PAGES = (
    '/', '/pause', '/parts', '/parts?part=downloads', '/notice', '/updates', '/required', '/emergency', '/lease',
    '/timeline', '/timeline?span=1d', '/timeline?span=30d', '/history', '/account', '/account/password',
    '/account/2fa', '/account/recovery', '/account/sessions', '/settings', '/limits', '/services', '/lyrics',
    '/lyrics?tab=approved', '/lyrics?tab=rejected',
)


def hygiene(html: str) -> None:
    assert re.findall(r'<script[^>]*>(.*?)</script>', html, re.S) == [''], 'one script, from a file'
    assert not re.search(r'\sstyle\s*=', html) and '<style' not in html, 'no inline style (the CSP forbids it)'
    assert not re.search(r'\son[a-z]+\s*=', html), 'no inline event handlers'
    assert 'javascript:' not in html
    for form in re.findall(r'<form method="post"[^>]*>.*?</form>', html, re.S):
        assert 'name="csrf"' in form, form[:120]
    ids = re.findall(r'\sid="([^"]+)"', html)
    assert len(ids) == len(set(ids)), [i for i in ids if ids.count(i) > 1]


@pytest.mark.parametrize('state', [False, True])
def test_every_page_is_there_and_keeps_to_the_csp(state):
    t = Owner(state=state, control={'version': 4, 'pause': {'id': 'p', 'until': int(START + 3600), 'text': {'en': 'Hi'}},
                                    'off': {'share': {'from': int(START + 7200)}},
                                    'notice': {'id': 'n', 'text': {'en': 'News'}}, 'welcome': {'id': 'back-1', 'text': {'en': 'Back!'}},
                                    'lease': {'days': 30, 'fresh': True}, 'signed_at': int(START - 86400)})
    t.sign_in()
    for path in PAGES:
        page = t.client.get(path)
        assert page.status_code == 200, (path, page.status_code)
        hygiene(page.text)
        assert 'aria-current="page"' in page.text or path.startswith('/parts?'), path
    overview = t.client.get('/').text
    assert 'Every app is paused' in overview and 'Celebrating' in overview and 'Sharing will be switched off' in overview
    assert '<svg class="chart gantt"' in overview and '<svg class="chart bars"' in overview and '<svg class="chart ring"' in overview
    assert 'data-ts="' in overview, 'live countdowns'
    for path in ('/signin',):
        hygiene(t.new_client().get(path).text)


def test_the_script_and_stylesheet_are_pinned_and_cached_only_when_named_by_their_version():
    t = Owner()
    page = t.client.get('/signin').text
    for name in ('style.css', 'app.js'):
        found = re.search(rf'/static/{re.escape(name)}\?v=([0-9a-f]{{12}})" integrity="(sha384-[A-Za-z0-9+/=]+)"', page)
        assert found, name
        body = t.client.get(f'/static/{name}?v={found.group(1)}')
        assert body.headers['cache-control'] == 'public, max-age=31536000, immutable'
        import base64
        assert 'sha384-' + base64.b64encode(hashlib.sha384(body.content).digest()).decode() == found.group(2)
        assert t.client.get(f'/static/{name}').headers['cache-control'] == 'no-store'
    js = t.client.get('/static/app.js').text
    assert 'eval(' not in js and 'new Function' not in js and "createPolicy('dn'" in js
    assert 'http://' not in js and 'https://' not in js, 'nothing from elsewhere'
    assert t.client.get('/static/../web.py').status_code == 404


def test_the_owners_time_zone_is_kept_and_used_everywhere():
    t = Owner(control={'version': 2, 'pause': {'id': 'p', 'until': int(START + 3600)}})
    t.sign_in()
    page = t.client.get('/').text
    assert 'EAT · ' in page and 'UTC' in page, 'Nairobi by default, with UTC beside it'
    done = t.post('/settings', '/settings', tz='America/New_York', motion='reduce')
    assert done.status_code == 303 and '__Host-dn-prefs=' in done.headers['set-cookie']
    assert 'SameSite=strict' in done.headers['set-cookie'] or 'SameSite=Strict' in done.headers['set-cookie']
    page = t.client.get('/').text
    assert 'EST · ' in page and 'data-motion="reduce"' in page
    bad = t.post('/settings', '/settings', tz='../../etc', motion='auto')
    assert bad.status_code == 303 and 'EST · ' in t.client.get('/').text, 'refused; the zone stays'
    # A cookie made up by hand is ignored.
    t.client.cookies.set('__Host-dn-prefs', 'tz:Nowhere/Land|m:auto')
    assert 'EAT · ' in t.client.get('/').text


def test_the_script_has_what_it_needs_and_nothing_without_signing_in():
    t = Owner(control={'version': 2, 'pause': {'id': 'p'}})
    assert t.new_client().get('/api/status').status_code == 401
    t.sign_in()
    status = t.client.get('/api/status').json()
    assert status['status'] == 'paused' and status['next'] == 3 and status['version'] == 2
    rooms = t.client.get('/api/fragment/rooms')
    assert rooms.status_code == 200 and 'data-fragment-body="rooms"' in rooms.text and '>5<' in rooms.text
    assert t.client.get('/api/fragment/history').status_code == 200
    assert t.client.get('/api/fragment/secrets').status_code == 404
    assert t.client.get('/api/delivery/99').status_code == 404


def test_the_qr_code_is_a_real_one():
    # Checked once against an independent decoder (zxing-cpp); kept here as fingerprints.
    text = ('otpauth://totp/Dannify%20control%3Aowner?secret=JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP&issuer=Dannify%20control'
            '&algorithm=SHA1&digits=6&period=30')
    for content, size, fingerprint in (
        (text, 49, '2f9d3418d8efb991528f53f645aa856053d56f35b4951ec824981693ca11eaf6'),
        ('HELLO WORLD', 21, 'f516d851861750f4deffb7514598d7058ab57a40b130409930189536174c89aa'),
    ):
        matrix = qr.matrix(content)
        assert len(matrix) == size
        bits = ''.join('1' if cell else '0' for row in matrix for cell in row)
        assert hashlib.sha256(bits.encode()).hexdigest() == fingerprint
    # The finder patterns are where a reader looks for them, and the Reed-Solomon code is the standard's.
    m = qr.matrix('HELLO WORLD')
    for x0, y0 in ((0, 0), (14, 0), (0, 14)):
        assert all(m[y0][x0 + i] for i in range(7)) and not m[y0 + 1][x0 + 1] and m[y0 + 3][x0 + 3]
    data = [32, 91, 11, 120, 209, 114, 220, 77, 67, 64, 236, 17, 236, 17, 236, 17]
    assert qr._rs_remainder(data, qr._rs_divisor(10)) == [196, 35, 39, 119, 235, 215, 231, 226, 93, 23]
    svg = qr.svg('hi <there>', label='a "label"')
    assert svg.startswith('<svg class="qr"') and '&quot;label&quot;' in svg and '<there>' not in svg
    with pytest.raises(ValueError):
        qr.matrix('x' * 500)


def test_the_overview_still_answers_when_slow_things_are_slow():
    t = Owner()
    t.sign_in()
    import time as real_time

    slow = t.sources.rooms_now

    def sleepy():
        real_time.sleep(2)
        return slow()

    t.sources.rooms_now = sleepy
    page = t.client.get('/').text
    assert 'data-fragment="rooms"' in page, 'a skeleton, filled in by the script'
    assert timefmt.both(START, 'UTC', START) == 'Today 08:00 UTC'


def test_the_new_pages_with_something_on_them_keep_to_the_csp_too():
    import json as _json

    from control.conftest import FakeRender, rich_stats
    from control.test_lyrics import TOKEN, submission

    t = Owner(state=True, render=FakeRender(), RENDER_API_KEY=FakeRender.KEY,
              control={'version': 3, 'limits': {'edit_window': 45}, 'off': {'share': {'percent': 10}}})
    t.web.answers['https://dannify-relay.onrender.com/stats'] = (200, rich_stats(online=3, applied={'3': 2}))
    lid = t.new_client().post('/api/lyrics', content=_json.dumps(submission()).encode(),
                              headers={'authorization': f'Bearer {TOKEN}', 'content-type': 'application/json'}).json()['id']
    t.sign_in()
    for path in ('/', '/lyrics', f'/lyrics/{lid}', '/services', '/services/srv-relay00001/suspend',
                 '/services/srv-store00001/resume', '/limits', '/parts?part=share', '/notice'):
        page = t.client.get(path)
        assert page.status_code == 200, (path, page.status_code)
        hygiene(page.text)
    form = t.client.get('/notice')
    done = t.client.post('/notice', data={'csrf': t.csrf(form.text), 'text_en': 'Hi', 'link': 'https://dannify.app/x'})
    review = t.client.get(done.headers['location'])
    hygiene(review.text)
    sent = t.client.post(done.headers['location'], data={'csrf': t.csrf(review.text), 'code': t.next_code()})
    published = t.client.get(sent.headers['location'])
    assert published.status_code == 200 and 'Confirmed by' in published.text
    hygiene(published.text)

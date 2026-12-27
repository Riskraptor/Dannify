"""The owner's account through the site: password, phrase and username
changes, a new authenticator, recovery codes, sessions, the site lock;
every change needing a fresh code, saved sealed in the state repository
before it is used, and still there after a restart. Without a state
repository nothing can be changed (a restart would undo it)."""

from __future__ import annotations

import base64
import json
import re

from control import security
from control.conftest import PASSWORD, PHRASE, TOTP_SECRET, USER, Owner
from control.statestore import MemoryBackend, unseal
from control.conftest import STATE_KEY


def owner_doc(t: Owner) -> dict:
    return unseal(STATE_KEY, 'owner.json', t.backend.files['owner.json'])[1]


def recovery_codes(page: str) -> list[str]:
    return re.findall(r'<li><code>([0-9]-[A-Z0-9]{4}-[A-Z0-9]{4}-[A-Z0-9]{4})</code></li>', page)


def test_without_a_state_repository_the_account_is_shown_and_nothing_can_be_changed():
    t = Owner()
    t.sign_in()
    page = t.client.get('/account/password')
    assert page.status_code == 200 and 'Account changes are off' in page.text
    assert 'STATE_KEY and STATE_DEPLOY_KEY are not set' in page.text and 'make_owner --state' in page.text
    assert '<fieldset disabled' in page.text
    done = t.post('/account/password', '/account/password', current=PASSWORD, new='a whole new password here',
                  repeat='a whole new password here', code=t.next_code())
    assert done.status_code == 400 and 'Account changes are off' in done.text
    assert t.site.account.first_step(USER, PASSWORD, PHRASE), 'nothing changed'
    for path in ('/account', '/account/2fa', '/account/recovery', '/account/sessions'):
        assert t.client.get(path).status_code == 200


def test_changing_the_password_needs_the_old_one_and_a_fresh_code_and_signs_out_the_rest():
    t = Owner(state=True)
    t.sign_in()
    other = t.new_client()
    t.sign_in(other, address='198.51.100.4')
    assert len(t.site.sessions.owners()) == 2
    new = 'river stone lantern seventy'
    # The wrong password now: refused, nothing saved.
    wrong = t.post('/account/password', '/account/password', current='not my password', new=new, repeat=new, code=t.next_code())
    assert wrong.status_code == 400 and 'Your password now is not that' in wrong.text and 'owner.json' not in t.backend.files
    # No code: refused.
    no_code = t.post('/account/password', '/account/password', current=PASSWORD, new=new, repeat=new, code='')
    assert no_code.status_code == 400 and 'That code was not accepted' in no_code.text
    # Too weak, or not the same twice: said so.
    weak = t.post('/account/password', '/account/password', current=PASSWORD, new='short', repeat='short', code=t.next_code())
    assert 'at least 12 characters' in weak.text
    before = t.cookie()
    done = t.post('/account/password', '/account/password', current=PASSWORD, new=new, repeat=new, code=t.next_code())
    assert done.status_code == 303 and done.headers['location'] == '/account/password'
    assert t.cookie() != before, 'a new session id after the change'
    assert t.client.get('/account/password').status_code == 200, 'this session goes on'
    assert other.get('/').headers['location'] == '/signin', 'every other session is signed out'
    doc = owner_doc(t)
    assert doc['user'] == USER and doc['pass_hash'].startswith('scrypt:32768:8:1:')
    assert security.check_secret(new, security.parse_hash(doc['pass_hash']))
    assert new.encode() not in t.backend.files['owner.json'], 'only a hash, sealed'
    assert any('Password changed' == a['w'] for a in t.site.account.audit)
    # The new password signs in; the old one does not.
    fresh = t.new_client()
    assert t.first_step(fresh, password=PASSWORD).status_code == 401
    t.sign_in(t.new_client(), password=new)
    # And after a restart, from the state repository: the environment's password no longer works.
    again = Owner(backend=t.backend)
    assert again.first_step(password=PASSWORD).status_code == 401
    again.sign_in(password=new)
    assert 'Riskraptor/dannify-owner-state (private), sealed with STATE_KEY' in again.client.get('/account').text


def test_the_phrase_and_the_username_change_too():
    t = Owner(state=True)
    t.sign_in()
    new_phrase = 'seven green kites over the lake'
    done = t.post('/account/phrase', '/account/password', current=PHRASE, new=new_phrase, repeat='seven  green kites over the lake',
                  code=t.next_code())
    assert done.status_code == 303
    done = t.post('/account/username', '/account/password', current=PASSWORD, new='Riskraptor', code=t.next_code())
    assert done.status_code == 303
    assert t.first_step(t.new_client(), user='Riskraptor', phrase=PHRASE).status_code == 401
    t.sign_in(t.new_client(), user='Riskraptor', phrase=new_phrase)
    bad = t.post('/account/username', '/account/password', current=PASSWORD, new='<script>', code=t.next_code())
    assert bad.status_code == 400 and 'no &lt; or &gt;' in bad.text
    same = t.post('/account/phrase', '/account/password', current=new_phrase, new=PASSWORD, repeat=PASSWORD, code=t.next_code())
    assert 'must not be the same' in same.text


def test_a_new_authenticator_replaces_the_old_only_once_a_code_from_it_is_right():
    t = Owner(state=True)
    t.sign_in()
    page = t.client.get('/account/2fa')
    assert 'Make a new key' in page.text
    started = t.post('/account/2fa/start', '/account/2fa', code=t.next_code())
    assert started.headers['location'] == '/account/2fa'
    page = t.client.get('/account/2fa').text
    assert '<svg class="qr"' in page and 'otpauth://totp/Dannify%20control%3Aowner-test?secret=' in page
    secret = re.search(r'secret=([A-Z2-7]+)', page).group(1)
    new_secret = security.parse_totp_secret(secret)
    assert new_secret != TOTP_SECRET
    # The old key still works meanwhile (a step-up with it is fine), and a code from it does not switch.
    wrong = t.post('/account/2fa/finish', '/account/2fa', code=t.next_code())
    assert wrong.status_code == 400 and 'not from the new key' in wrong.text
    done = t.post('/account/2fa/finish', '/account/2fa', code=t.next_code(new_secret))
    assert done.status_code == 303
    assert owner_doc(t)['totp'] == secret.rstrip('=')
    # Now only the new one signs in, here and after a restart.
    fresh = t.new_client()
    t.first_step(fresh)
    page = fresh.get('/signin/code')
    assert fresh.post('/signin/code', data={'csrf': t.csrf(page.text), 'code': t.next_code()}).status_code == 401
    t.sign_in(t.new_client(), secret=new_secret)
    again = Owner(backend=t.backend)
    again.sign_in(secret=new_secret)


def test_recovery_codes_are_shown_once_and_each_works_once():
    t = Owner(state=True)
    t.sign_in()
    made = t.post('/account/recovery', '/account/recovery', code=t.next_code())
    assert made.headers['location'] == '/account/recovery/show'
    page = t.client.get('/account/recovery/show').text
    codes = recovery_codes(page)
    assert len(codes) == 10 and len(set(codes)) == 10 and 'Shown once' in page
    assert t.client.get('/account/recovery/show').headers['location'] == '/account/recovery', 'not shown again'
    stored = t.backend.files['owner.json']
    assert all(c.encode() not in stored for c in codes)
    doc = owner_doc(t)
    assert len(doc['recovery']) == 10 and all(r['h'].startswith('scrypt:') and r['used'] is None for r in doc['recovery'])
    # Signing in with one instead of a code (typed loosely).
    use = codes[2].lower().replace('-', ' ')
    fresh = t.new_client()
    t.first_step(fresh)
    page = fresh.get('/signin/code')
    done = fresh.post('/signin/code', data={'csrf': t.csrf(page.text), 'recovery': use})
    assert done.status_code == 303 and done.headers['location'] == '/'
    assert 'recovery code #3' in fresh.get('/').text
    assert sum(1 for r in owner_doc(t)['recovery'] if r['used']) == 1, 'marked used in the state repository'
    # The same one again: refused.
    again = t.new_client()
    t.first_step(again)
    page = again.get('/signin/code')
    assert again.post('/signin/code', data={'csrf': t.csrf(page.text), 'recovery': use}).status_code == 401
    # Another one confirms a change instead of a code.
    pid_page = t.post('/notice', '/notice', text_en='Hello')
    pid = pid_page.headers['location'].rsplit('/', 1)[1]
    page = t.client.get(f'/confirm/{pid}')
    done = t.client.post(f'/confirm/{pid}', data={'csrf': t.csrf(page.text), 'recovery': codes[5]})
    assert done.status_code == 303 and done.headers['location'].startswith('/published/')
    assert t.site.account.recovery_left() == 8
    signins = [e['r'] for e in t.site.account.signins]
    assert 'ok (recovery code #3)' in signins and 'wrong recovery code' in signins


def test_sessions_can_be_seen_and_signed_out_and_every_sign_in_is_recorded():
    t = Owner(state=True)
    t.first_step(password='a wrong password here')
    t.sign_in()
    phone = t.new_client(**{'user-agent': 'Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/130 Mobile Safari/537.36'})
    t.sign_in(phone, address='198.51.100.23')
    page = t.client.get('/account/sessions').text
    assert 'Chrome on Android' in page and '198.51.100.23' in page and 'This one' in page
    assert 'New sign-in: Chrome on Android from 198.51.100.23' in page, 'the other session is told'
    handle = next(s.handle for s in t.site.sessions.owners() if s.address == '198.51.100.23')
    t.post('/account/sessions/end', '/account/sessions', session=handle)
    assert phone.get('/').headers['location'] == '/signin'
    results = [e['r'] for e in t.site.account.signins]
    assert results.count('ok') == 2 and 'wrong details' in results
    activity = unseal(STATE_KEY, 'activity.json', t.backend.files['activity.json'])[1]
    assert [e['r'] for e in activity['signins']] == results, 'kept in the state repository'
    assert all(PASSWORD not in json.dumps(e) for e in activity['signins'])
    t.sign_in(t.new_client(), address='192.0.2.50')
    done = t.post('/account/sessions/others', '/account/sessions')
    assert done.status_code == 303 and len(t.site.sessions.owners()) == 1


def test_the_site_lock_refuses_every_sign_in_until_it_is_lifted():
    t = Owner(state=True)
    t.sign_in()
    done = t.post('/account/lock', '/account', end='none', code=t.next_code())
    assert done.headers['location'] == '/account'
    page = t.client.get('/account').text
    code = re.search(r'<code class="big">([A-Z2-7]{10})</code>', page).group(1)
    assert 'UNLOCK_SITE=' + code in page
    closed = t.first_step(t.new_client())
    assert 'Signing in is switched off by the owner' in closed.text and 'name="password"' not in closed.text
    assert t.client.get('/').status_code == 200, 'this session keeps working'
    # A restart keeps it locked; with UNLOCK_SITE set to its code, the lock is lifted at start.
    still = Owner(backend=t.backend)
    assert 'switched off by the owner' in still.first_step().text
    wrong = Owner(backend=t.backend, UNLOCK_SITE='AAAAAAAAAA')
    assert 'switched off by the owner' in wrong.first_step().text
    lifted = Owner(backend=t.backend, UNLOCK_SITE=code)
    lifted.sign_in()
    assert owner_doc(lifted)['lock'] is None
    # Lock and unlock from the site itself.
    t2 = Owner(state=True)
    t2.sign_in()
    t2.post('/account/lock', '/account', end='none', code=t2.next_code())
    done = t2.post('/account/unlock', '/account', code=t2.next_code())
    assert done.headers['location'] == '/account'
    t2.sign_in(t2.new_client())


def test_when_the_state_repository_cannot_be_read_signing_in_waits():
    backend = MemoryBackend()
    backend.fail = 'no answer'
    t = Owner(backend=backend)
    page = t.first_step()
    assert 'Signing in waits for your account' in page.text
    t.clock.advance(30)
    backend.fail = None
    t.sign_in()


def test_a_public_state_repository_is_not_used():
    backend = MemoryBackend()
    t = Owner(backend=backend)
    t.web.answers['https://api.github.com/repos/Riskraptor/dannify-owner-state'] = (200, b'{"private": false}')
    assert 'Signing in waits for your account' in t.first_step().text
    assert 'is public on GitHub' in t.site.account.problem
    t.web.answers['https://api.github.com/repos/Riskraptor/dannify-owner-state'] = (200, b'{"private": true}')
    t.clock.advance(30)
    t.sign_in()


def test_make_owner_makes_a_state_key_and_a_deploy_key_the_site_takes(capsys):
    from control import config, make_owner
    from control.conftest import environment

    assert make_owner.main(['--no-password', '--state']) == 0
    out = capsys.readouterr().out
    found = dict(line.split('=', 1) for line in out.splitlines() if line.startswith(('STATE_KEY=', 'STATE_DEPLOY_KEY=')))
    assert config.from_env(environment(**found)).state_configured
    assert any(line.strip().startswith('ssh-ed25519 ') and line.endswith('dannify-owner-state') for line in out.splitlines())


def test_three_wrong_codes_at_an_account_change_sign_the_owner_out():
    t = Owner(state=True)
    t.sign_in()
    for _ in range(2):
        done = t.post('/account/recovery', '/account/recovery', code='000000')
        assert done.status_code == 400
    out = t.post('/account/recovery', '/account/recovery', code='000000')
    assert 'Signed out after three wrong codes' in out.text
    assert t.client.get('/').headers['location'] == '/signin'
    assert any('wrong codes' in a['w'] for a in t.site.account.audit)


def test_a_damaged_or_foreign_owner_file_stops_sign_in_rather_than_fall_back():
    backend = MemoryBackend()
    t = Owner(backend=backend)
    t.sign_in()
    t.post('/account/username', '/account/password', current=PASSWORD, new='someone', code=t.next_code())
    raw = json.loads(backend.files['owner.json'])
    raw['sealed'] = base64.b64encode(b'x' * 64).decode()
    backend.files['owner.json'] = json.dumps(raw).encode()
    again = Owner(backend=backend)
    assert 'Signing in waits for your account' in again.first_step().text, 'never the environment values instead'

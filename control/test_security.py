"""The locks on their own: hashes, one-time codes, the limits, the
sessions, and the settings the site refuses to start without."""

from __future__ import annotations

import base64

import pytest

from control import config, security
from control.conftest import TOTP_SECRET, Clock, environment


def test_codes_are_rfc_6238():
    # RFC 6238, appendix B (SHA-1), the last six digits of each.
    for when, expected in ((59, '287082'), (1111111109, '081804'), (1111111111, '050471'),
                           (1234567890, '005924'), (2000000000, '279037'), (20000000000, '353130')):
        assert security.totp(TOTP_SECRET, when // 30) == expected
    assert security.totp(TOTP_SECRET, 59 // 30, digits=8) == '94287082'


def test_a_code_works_once_and_only_near_its_time():
    clock = Clock(1_800_000_000)
    codes = security.OneTimeCodes(TOTP_SECRET, clock)
    clock.advance(30)
    now = int(clock() // 30)
    assert not codes.check(security.totp(TOTP_SECRET, now + 2)), 'too far ahead'
    assert not codes.check('12345'), 'five digits'
    assert not codes.check('abcdef')
    assert codes.check(security.totp(TOTP_SECRET, now)[:3] + ' ' + security.totp(TOTP_SECRET, now)[3:])
    assert not codes.check(security.totp(TOTP_SECRET, now)), 'the same code again'
    assert not codes.check(security.totp(TOTP_SECRET, now - 1)), 'an older code after a newer one'
    assert codes.check(security.totp(TOTP_SECRET, now + 1)), 'the next step, one either side'
    clock.advance(90)
    assert not codes.check(security.totp(TOTP_SECRET, now + 1)), 'too old now'


def test_codes_shown_before_a_restart_are_not_taken():
    clock = Clock(1_800_000_000)
    codes = security.OneTimeCodes(TOTP_SECRET, clock)
    assert not codes.check(security.totp(TOTP_SECRET, int(clock() // 30)))
    clock.advance(30)
    assert codes.check(security.totp(TOTP_SECRET, int(clock() // 30)))


def test_secrets_are_kept_only_as_scrypt_hashes():
    stored = security.hash_secret('a long enough password')
    parts = stored.split(':')
    assert parts[:4] == ['scrypt', str(2**15), '8', '1'] and len(bytes.fromhex(parts[4])) == 16
    assert 'a long enough password' not in stored
    parsed = security.parse_hash(stored)
    assert security.check_secret('a long enough password', parsed)
    assert not security.check_secret('a long enough passwore', parsed)
    assert 'hidden' in repr(parsed)
    # A phrase does not care how many spaces are between its words.
    phrase = security.parse_hash(security.hash_secret('blue  kettle on   tuesday', phrase=True))
    assert security.check_secret(' blue kettle on tuesday ', phrase, phrase=True)
    assert not security.check_secret('Blue kettle on tuesday', phrase, phrase=True)
    # Weaker settings are refused.
    weak = stored.replace(f':{2**15}:', ':1024:')
    with pytest.raises(ValueError):
        security.parse_hash(weak)
    with pytest.raises(ValueError):
        security.parse_hash('plain text')


def test_wrong_tries_lock_an_address_for_longer_each_time():
    clock = Clock()
    limits = security.Limiter(clock)
    for _ in range(4):
        limits.failed('a')
    assert limits.locked('a') is None
    limits.failed('a')
    kind, until = limits.locked('a')
    assert kind == 'address' and until == clock() + 15 * 60
    assert limits.locked('b') is None, 'others are not locked out'
    clock.advance(15 * 60 + 1)
    assert limits.locked('a') is None
    for _ in range(5):
        limits.failed('a')
    assert limits.locked('a')[1] == clock() + 30 * 60, 'the second lockout is longer'
    clock.advance(30 * 60 + 1)
    limits.succeeded('a')
    for _ in range(5):
        limits.failed('a')
    assert limits.locked('a')[1] == clock() + 15 * 60, 'forgiven after signing in'


def test_twenty_wrong_tries_from_anywhere_lock_everyone_out_for_an_hour():
    clock = Clock()
    limits = security.Limiter(clock)
    for n in range(19):
        limits.failed(f'10.0.0.{n}')
    assert limits.locked('192.0.2.1') is None
    limits.failed('10.0.1.1')
    assert limits.locked('192.0.2.1') == ('everyone', clock() + 3600)
    clock.advance(3601)
    assert limits.locked('192.0.2.1') is None


def test_sessions_end_when_idle_after_eight_hours_and_at_most_five_at_a_time():
    clock = Clock()
    sessions = security.Sessions(clock)
    token, session = sessions.new(security.OWNER)
    assert sessions.get(token) is session and token not in repr(session)
    clock.advance(14 * 60)
    assert sessions.get(token) is session
    clock.advance(15 * 60 + 1)
    assert sessions.get(token) is None, 'idle too long'
    token, session = sessions.new(security.OWNER)
    start = clock()
    while sessions.get(token) is not None:  # busy all the while
        clock.advance(10 * 60)
        assert clock() - start <= 8 * 3600 + 10 * 60
    assert 8 * 3600 < clock() - start <= 8 * 3600 + 10 * 60, 'eight hours at most'
    tokens = []
    for _ in range(6):
        clock.advance(1)
        tokens.append(sessions.new(security.OWNER, '192.0.2.1', 'Firefox on Linux')[0])
    assert sessions.get(tokens[0]) is None, 'a sixth ends the least recently used'
    assert all(sessions.get(t) is not None for t in tokens[1:]) and len(sessions.owners()) == 5
    keep = sessions.get(tokens[-1])
    assert sessions.end_others(keep) == 4 and sessions.owners() == [keep]
    second = tokens[-1]
    new, _ = sessions.rotate(second, security.OWNER)
    assert sessions.get(second) is None and sessions.get(new) is not None
    assert sessions.get('not-a-token') is None and sessions.get(None) is None


def test_the_site_will_not_start_without_every_secret():
    assert config.from_env(environment()).owner_user == 'owner-test'
    for name in config.SECRETS:
        with pytest.raises(config.ConfigError) as caught:
            config.from_env(environment(**{name: None}))
        assert f'{name} is missing' in str(caught.value)
    env = environment()
    for name, bad in (
        ('OWNER_PASS_HASH', 'scrypt:1:1:1:00:00'),
        ('OWNER_TOTP_SECRET', base64.b32encode(b'short').decode()),
        ('OWNER_TOTP_SECRET', 'not base32!'),
        ('CONTROL_SIGNING_KEY', 'ab' * 31),
        ('DEPLOY_KEY', '-----BEGIN OPENSSH PRIVATE KEY-----\nnonsense\n-----END OPENSSH PRIVATE KEY-----'),
        ('ROOMS_STATS_TOKEN', 'short'),
        ('ROOMS_URL', 'http://dannify-rooms.onrender.com'),
        ('PUBLIC_REPO', 'not a repo'),
        ('CONTROL_BRANCH', 'main'),
        ('SITE_URL', 'http://example.com'),
    ):
        with pytest.raises(config.ConfigError) as caught:
            config.from_env({**env, name: bad})
        assert name in str(caught.value)
        if name in config.SECRETS:
            assert bad not in str(caught.value), 'never the value'
    with pytest.raises(config.ConfigError):
        config.from_env({**env, 'OWNER_PHRASE_HASH': env['OWNER_PASS_HASH']})


def test_settings_never_print_a_secret():
    found = config.from_env(environment())
    shown = repr(found) + str(found)
    for name in ('OWNER_PASS_HASH', 'OWNER_TOTP_SECRET', 'CONTROL_SIGNING_KEY', 'ROOMS_STATS_TOKEN'):
        assert environment()[name] not in shown
    assert 'PRIVATE KEY' not in shown


def test_a_deploy_key_with_its_newlines_written_as_backslash_n_is_taken():
    env = environment()
    flat = env['DEPLOY_KEY'].strip().replace('\n', '\\n')
    assert config.from_env({**env, 'DEPLOY_KEY': flat}).deploy_key == env['DEPLOY_KEY'].strip() + '\n'


def test_who_is_asking_is_read_past_cloudflare_and_render_not_from_what_they_wrote():
    # Render's own proxies (10.x) and Cloudflare's are passed over; whatever
    # the client wrote into the header sits to the left of its own address.
    assert security.client_address('203.0.113.9, 172.70.1.2, 10.24.198.78', '10.30.89.5') == '203.0.113.9'
    assert security.client_address('198.51.100.1, 203.0.113.9, 10.24.198.78', '10.30.89.5') == '203.0.113.9'
    assert security.client_address('2001:db8::7, 2606:4700::1', '10.0.0.1') == '2001:db8::7'
    assert security.client_address('198.51.100.1', '203.0.113.50') == '203.0.113.50'
    assert security.client_address('', '10.30.89.5') == '10.30.89.5'
    assert security.client_address('203.0.113.9', 'testclient') == '203.0.113.9'

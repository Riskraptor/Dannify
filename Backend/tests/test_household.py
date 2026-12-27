"""A household's key: kept, and used to seal what its devices say
(dannify/household.py). Expected values are worked out here from the labels
written down in docs/superpowers/plans/2026-10-28-device-control.md §2, not
with the module's own helpers."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time

import pytest

from dannify import household

CODE = 'ABCDEFGHJKLMNPQR'


def now_ms() -> int:
    return int(time.time() * 1000)


def peer_of(h: household.Household, me: str = '0123456789abcdef') -> household.Household:
    """Another device of the same household."""

    return household.Household(key=h.key, me=me, made=h.made, seen={})


def unpack(box: str) -> bytes:
    return base64.urlsafe_b64decode(box + '=' * (-len(box) % 4))


def test_a_box_makes_the_round_trip(tmp_path):
    h = household.create(tmp_path)
    peer = peer_of(h)
    before = now_ms()
    box = household.seal(h, {'k': 'cmd', 'to': peer.me, 'c': 'seek', 'pos': 61.5, 'title': 'Sauti — ñ'})
    got = household.open_box(peer, box, now_ms())
    assert {k: got[k] for k in ('v', 'k', 'to', 'c', 'pos', 'title', 'f')} == {
        'v': 1, 'k': 'cmd', 'to': peer.me, 'c': 'seek', 'pos': 61.5, 'title': 'Sauti — ñ', 'f': h.me,
    }
    assert re.fullmatch(r'[0-9a-f]{16}', got['i']) and before <= got['ts'] <= now_ms()


def test_a_box_is_sealed_as_written_down(tmp_path):
    h = household.create(tmp_path)
    box = household.seal(h, {'k': 'look', 'to': '*', 'q': True})
    assert re.fullmatch(r'[A-Za-z0-9_-]+', box)
    raw = unpack(box)
    nonce, ct, tag = raw[:16], raw[16:-16], raw[-16:]
    ke = hmac.new(h.key, b'dannify/dev/enc', hashlib.sha256).digest()
    km = hmac.new(h.key, b'dannify/dev/mac', hashlib.sha256).digest()
    assert tag == hashlib.blake2b(nonce + ct, key=km, person=b'dn-dev-mac', digest_size=16).digest()
    seed = hashlib.blake2b(nonce, key=ke, person=b'dn-dev-enc', digest_size=32).digest()
    stream = b''.join(
        hashlib.blake2b(n.to_bytes(8, 'little'), key=seed, digest_size=64).digest() for n in range(len(ct) // 64 + 1)
    )
    payload = json.loads(bytes(a ^ b for a, b in zip(ct, stream)))
    assert (payload['k'], payload['q'], payload['f'], payload['v']) == ('look', True, h.me, 1)


@pytest.mark.parametrize('where', [0, 15, 16, 30, -17, -1])
def test_one_changed_byte_opens_as_none(tmp_path, where):
    h = household.create(tmp_path)
    raw = bytearray(unpack(household.seal(h, {'k': 'cmd', 'to': '*', 'c': 'play'})))
    raw[where] ^= 0x01
    box = base64.urlsafe_b64encode(bytes(raw)).decode().rstrip('=')
    assert household.open_box(peer_of(h), box, now_ms()) is None


def test_a_box_from_another_household_or_no_box_opens_as_none(tmp_path):
    mine, theirs = household.create(tmp_path / 'a'), household.create(tmp_path / 'b')
    box = household.seal(theirs, {'k': 'state', 'to': '*'})
    assert household.open_box(peer_of(mine), box, now_ms()) is None
    for nothing in ('', 'not a box!', 'AAAA', None, 12):
        assert household.open_box(peer_of(mine), nothing, now_ms()) is None


def test_the_same_box_twice_opens_once(tmp_path):
    h = household.create(tmp_path)
    peer = peer_of(h)
    box = household.seal(h, {'k': 'cmd', 'to': peer.me, 'c': 'next'})
    assert household.open_box(peer, box, now_ms()) is not None
    assert household.open_box(peer, box, now_ms()) is None
    # A new box with the same words is a new box.
    assert household.open_box(peer, household.seal(h, {'k': 'cmd', 'to': peer.me, 'c': 'next'}), now_ms())


def test_a_command_a_minute_old_is_refused_and_a_state_nine_minutes_old_opens(tmp_path):
    h = household.create(tmp_path)
    peer = peer_of(h)
    now = now_ms()
    for kind in ('cmd', 'move'):
        assert household.open_box(peer, household.seal(h, {'k': kind, 'to': '*'}), now + 61_000) is None
        assert household.open_box(peer, household.seal(h, {'k': kind, 'to': '*'}), now - 61_000) is None
        assert household.open_box(peer, household.seal(h, {'k': kind, 'to': '*'}), now + 50_000) is not None
    assert household.open_box(peer, household.seal(h, {'k': 'state', 'to': '*'}), now + 9 * 60_000) is not None
    assert household.open_box(peer, household.seal(h, {'k': 'state', 'to': '*'}), now + 11 * 60_000) is None


def test_what_a_box_says_about_itself_is_what_seal_stamped(tmp_path):
    h = household.create(tmp_path)
    box = household.seal(h, {'k': 'here', 'v': 9, 'i': 'x', 'f': 'someone-else', 'ts': 1})
    got = household.open_box(peer_of(h), box, now_ms())
    assert got['v'] == 1 and got['f'] == h.me and got['i'] != 'x' and got['ts'] > 1


def test_the_stored_file_keeps_no_key_and_loads_back(tmp_path):
    h = household.create(tmp_path)
    h.seen['ab' * 8] = {'name': 'Living room PC', 'plat': 'windows', 'last': 1798000000.0}
    household.save(tmp_path, h)
    data = (tmp_path / 'household').read_bytes()
    stored = json.loads(data)
    wrapped = base64.b64decode(stored['key'])
    for form in (h.key, h.key.hex().encode(), base64.b64encode(h.key), base64.urlsafe_b64encode(h.key).rstrip(b'=')):
        assert form not in data and form not in wrapped
    back = household.load(tmp_path)
    assert (back.key, back.me, back.made, back.seen) == (h.key, h.me, h.made, h.seen)
    household.forget(tmp_path)
    assert household.load(tmp_path) is None
    household.forget(tmp_path)  # nothing to forget is fine


def test_a_damaged_file_is_no_household(tmp_path):
    (tmp_path / 'household').write_text('{"v": 1, "key": "AAAA"', encoding='utf-8')
    assert household.load(tmp_path) is None


def test_create_gives_a_new_route_proof(tmp_path):
    first = household.create(tmp_path)
    proof = household.route_proof(first)
    assert proof == hmac.new(first.key, b'dannify/dev/route', hashlib.sha256).digest()[:16].hex()
    assert re.fullmatch(r'[0-9a-f]{32}', proof) and re.fullmatch(r'[0-9a-f]{16}', first.me)
    again = household.create(tmp_path)
    assert household.route_proof(again) != proof and again.me != first.me
    assert household.load(tmp_path).key == again.key


@pytest.mark.parametrize('text', [
    'ABCDEFGHJKLMNPQR',
    'abcd-efgh jklm-npqr',
    '  ABCD-EFGH-JKLM-NPQR\n',
    'https://dannify-app.vercel.app/pair/#ABCD-EFGH-JKLM-NPQR',
    'https://dannify-app.vercel.app/pair#abcdefghjklmnpqr',
    'dannify://pair/ABCDEFGHJKLMNPQR',
    'dannify://pair/abcd-efgh-jklm-npqr',
])
def test_a_code_is_read_however_it_comes(text):
    assert household.clean_code(text) == CODE


@pytest.mark.parametrize('text', [
    '', 'ABCDEFGHJKLMNPQ', 'ABCDEFGHJKLMNPQRS', 'OBCDEFGHJKLMNPQR', '0BCDEFGHJKLMNPQR', '1BCDEFGHJKLMNPQR',
    'IBCDEFGHJKLMNPQR', 'http://dannify-app.vercel.app/pair/#ABCDEFGHJKLMNPQR',
    'https://dannify-app.vercel.app/r/ABCDEFGHJKLMNPQR', 'dannify://join/ABCDEFGHJKLMNPQR', None,
])
def test_what_is_not_a_code_is_refused(text):
    assert household.clean_code(text) == ''


def test_a_new_code_is_sixteen_letters_and_never_the_same():
    codes = {household.new_code() for _ in range(50)}
    assert len(codes) == 50
    for code in codes:
        assert re.fullmatch(r'[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{16}', code) and household.clean_code(code) == code


def test_the_pairing_key_and_mailbox_are_pinned():
    assert household.pair_key(CODE).hex() == '0b455a896b67f1548191a246506cf0f501b8b8bcb85398618fd792cd0c8d3a85'
    assert household.pair_id(CODE) == '5e9a52804f548df5d971f95e9feed3f6'


def test_both_sides_work_out_the_same_number():
    kp = household.pair_key(CODE)
    nonce = secrets.token_hex(16)
    mine = household.match_number(kp, nonce)
    theirs = household.match_number(household.pair_key('abcd-efgh-jklm-npqr'.upper().replace('-', '')), nonce)
    expected = 10 + int.from_bytes(hmac.new(kp, bytes.fromhex(nonce), hashlib.sha256).digest()[:2], 'big') % 90
    assert mine == theirs == expected and 10 <= mine <= 99


def test_a_pairing_box_opens_with_its_key_only():
    kp, other = household.pair_key(CODE), household.pair_key('ZBCDEFGHJKLMNPQR')
    box = household.seal_with(kp, {'k': 'join', 'name': 'Pixel 8', 'n': 'ab' * 16})
    assert household.open_with(kp, box) == {'k': 'join', 'name': 'Pixel 8', 'n': 'ab' * 16}
    assert household.open_with(other, box) is None
    assert household.open_with(kp, box[:-2]) is None
    assert household.open_with(kp, '') is None

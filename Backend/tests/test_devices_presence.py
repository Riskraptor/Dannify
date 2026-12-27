"""Devices finding each other and staying true to each other, over the real
relay's code: what the owner met after days away. Devices that could not see
each other when both were on; a device removed on one that stayed listed on
the other and could not work; a clock that is wrong on one of them."""

import json
import time

import pytest

from dannify import devices, household
from tests.test_devices import Copy, pair, relay_server, settle


@pytest.fixture
def relay():
    return relay_server.Relay()


def paired(relay, tmp_path, *names):
    copies = [Copy(relay, tmp_path, name, i + 1) for i, name in enumerate(names)]
    settle(*copies)
    for other in copies[1:]:
        pair(copies[0], other, *copies)
    settle(*copies)
    return copies


def online(copy):
    return {x['name'] for x in copy.dev.status()['list'] if x['online']}


def listed(copy):
    return {x['name'] for x in copy.dev.status()['list']}


# --- Removing ------------------------------------------------------------------------------


def test_a_device_removed_while_it_was_off_is_told_when_it_comes_back(relay, tmp_path):
    pc, phone = paired(relay, tmp_path, 'pc', 'phone')
    gone = phone.me
    phone.wire.down()
    settle(pc)
    assert pc.dev.drop(gone) is True
    assert 'phone' not in listed(pc)

    phone.wire.up()
    settle(pc, phone)
    assert phone.dev.status()['paired'] is False, 'it knows it was removed'
    assert phone.dev.status()['list'] == []
    told = [m for m in phone.told if m.get('ev') == 'removed']
    assert told and told[-1]['by'] == 'pc'
    assert 'phone' not in listed(pc), 'and it does not list itself again'
    assert household.load(phone.dir) is None


def test_a_device_removed_cannot_list_itself_again(relay, tmp_path):
    pc, phone = paired(relay, tmp_path, 'pc', 'phone')
    gone, key = phone.me, phone.dev.house.key
    phone.wire.down()
    settle(pc)
    pc.dev.drop(gone)
    # It says it is here, with the key it still has.
    box = household.seal_with(key, household.stamp(household.Household(key=key, me=gone, made=0, seen={}),
                                                   {'k': 'here', 'to': '*', 'name': 'phone', 'plat': 'android'}))
    pc.wire.tell({'t': 'dev', 'c': 'aaaaaaaa', 'b': box})
    assert 'phone' not in listed(pc)


def test_removing_works_with_this_device_off_the_line(relay, tmp_path):
    pc, phone = paired(relay, tmp_path, 'pc', 'phone')
    gone = phone.me
    pc.wire.down()
    assert pc.dev.drop(gone) is True
    assert 'phone' not in listed(pc)
    # Kept across a restart.
    assert gone in household.load(pc.dir).gone


def test_the_others_learn_of_a_removal_they_were_off_for(relay, tmp_path):
    pc, phone, tablet = paired(relay, tmp_path, 'pc', 'phone', 'tablet')
    gone = phone.me
    tablet.wire.down()
    settle(pc, phone)
    pc.dev.drop(gone)
    settle(pc, phone)
    assert phone.dev.status()['paired'] is False

    tablet.wire.up()
    settle(pc, tablet)
    assert 'phone' not in listed(tablet), 'the tablet heard it from the pc'
    assert 'pc' in online(tablet)


def test_a_device_added_again_after_being_removed_is_a_new_one(relay, tmp_path):
    pc, phone = paired(relay, tmp_path, 'pc', 'phone')
    pc.dev.drop(phone.me)
    settle(pc, phone)
    assert phone.dev.status()['paired'] is False
    pair(pc, phone)
    settle(pc, phone)
    assert 'phone' in online(pc)
    assert 'pc' in online(phone)


def test_a_devices_name_outlives_its_household(relay, tmp_path):
    pc, phone = paired(relay, tmp_path, 'pc', 'phone')
    assert phone.dev.rename('Kitchen phone')
    pc.dev.drop(phone.me)
    settle(pc, phone)
    assert phone.dev.status()['paired'] is False
    assert phone.dev.status()['me']['name'] == 'Kitchen phone'
    pair(pc, phone)
    settle(pc, phone)
    assert 'Kitchen phone' in online(pc)


def test_naming_a_device_does_not_put_it_in_a_household(relay, tmp_path):
    copy = Copy(relay, tmp_path, 'alone', 1)
    settle(copy)
    assert copy.dev.rename('Mine')
    assert copy.dev.status()['paired'] is False
    assert copy.dev.status()['me']['name'] == 'Mine'


def test_leaving_while_the_other_is_off_reaches_it_later(relay, tmp_path):
    pc, phone = paired(relay, tmp_path, 'pc', 'phone')
    me = pc.me
    phone.wire.down()
    settle(pc)
    assert pc.dev.leave() is True
    kept = devices.farewells(pc.dir)
    assert len(kept) == 1 and kept[0]['b'] and kept[0]['r']

    phone.wire.up()
    settle(pc, phone)
    assert 'pc' in listed(phone), 'nothing has told it yet'
    # The visit: on the old route for a moment, the sealed goodbye said there.
    visitor = Copy(relay, tmp_path, 'visitor', 9)
    settle(visitor)
    visitor.wire.listeners.clear()  # a bare line, as hub.visit_route opens
    visitor.wire.say_now({'t': 'dev-sub', 'v': 1, 'r': kept[0]['r']})
    settle(visitor, phone)
    visitor.wire.say_now({'t': 'dev', 'b': kept[0]['b']})
    settle(visitor, phone)
    assert 'pc' not in listed(phone)
    assert me in household.load(phone.dir).gone


# --- Finding each other --------------------------------------------------------------------


def test_a_here_that_was_lost_is_healed_by_the_next_beat(relay, tmp_path):
    pc, phone = paired(relay, tmp_path, 'pc', 'phone')
    # phone's line came up, and its word to the pc never reached it.
    pc.dev.tags.clear()
    assert 'phone' not in online(pc)
    phone.dev.tick(now=time.monotonic() + devices.BEAT + 1)
    settle(pc, phone)
    assert 'phone' in online(pc)


def test_it_says_again_soon_when_someone_is_there_and_has_not_answered(relay, tmp_path):
    pc, phone = paired(relay, tmp_path, 'pc', 'phone')
    phone.wire.down()
    settle(pc)
    phone.wire.up()
    phone.wire.deliver()
    # The relay said someone else is there; nothing of them heard yet.
    pc_box = list(pc.wire.inbox)
    pc.wire.inbox.clear()
    assert pc_box, 'phone said here once'
    sent = len([m for m in phone.wire.sent if m['t'] == 'dev'])
    phone.dev.tick(now=time.monotonic() + 4)
    assert len([m for m in phone.wire.sent if m['t'] == 'dev']) == sent + 1
    settle(pc, phone)
    assert 'phone' in online(pc) and 'pc' in online(phone)


def test_a_beat_is_not_answered_by_one_already_known(relay, tmp_path):
    pc, phone = paired(relay, tmp_path, 'pc', 'phone')
    settle(pc, phone)
    sent = len(pc.wire.sent)
    phone.dev.tick(now=time.monotonic() + devices.BEAT + 1)
    settle(pc, phone)
    assert len(pc.wire.sent) == sent, 'no answer to a beat: the relay counts every byte'


def test_one_that_stopped_beating_is_no_longer_online(relay, tmp_path):
    pc, phone = paired(relay, tmp_path, 'pc', 'phone')
    start = time.monotonic()
    phone.dev.tick(now=start + devices.BEAT + 1)
    settle(pc, phone)
    assert 'phone' in online(pc)
    pc.dev.tick(now=time.monotonic() + devices.BEAT * 4)
    assert 'phone' not in online(pc)
    assert any(m.get('ev') == 'left' for m in pc.told)


def test_being_looked_at_is_answered_by_the_backend(relay, tmp_path):
    pc, phone = paired(relay, tmp_path, 'pc', 'phone')
    pc.told.clear()
    assert phone.dev.post(pc.me, 'look', {})
    settle(pc, phone)
    assert [m for m in phone.frames('here') if m['msg']['to'] == phone.me], 'said to the one who asked'


def test_looking_again_checks_the_line(relay, tmp_path):
    pc, = paired(relay, tmp_path, 'pc')
    asked = []
    pc.wire.check_line = lambda: asked.append(1)
    pc.dev.attach({})
    assert asked == [1]


def test_a_household_that_would_not_open_at_the_start_is_tried_again(relay, tmp_path, monkeypatch):
    pc, phone = paired(relay, tmp_path, 'pc', 'phone')
    phone.wire.down()
    real = household.load
    monkeypatch.setattr(household, 'load', lambda d: None)
    again = devices.Devices(phone.dir, phone.wire, phone.told.append, name='phone', platform='windows', version='5.0.0')
    assert again.status()['paired'] is False
    monkeypatch.setattr(household, 'load', real)
    assert again.status()['paired'] is True
    phone.dev = again


def test_a_household_that_will_not_open_is_never_written_over(relay, tmp_path, monkeypatch):
    pc, phone = paired(relay, tmp_path, 'pc', 'phone')
    path = phone.dir / household.FILE_NAME
    before = path.read_bytes()
    real = household.load
    monkeypatch.setattr(household, 'load', lambda d: None)
    again = devices.Devices(phone.dir, phone.wire, phone.told.append, name='phone', platform='windows', version='5.0.0')
    again.house = None
    again._make_house()
    monkeypatch.setattr(household, 'load', real)
    assert (phone.dir / (household.FILE_NAME + '.unopened')).read_bytes() == before


def test_coming_back_after_days_they_find_each_other(relay, tmp_path):
    # Six days away is nothing special: no word from then is needed, and each
    # one's first word is answered.
    pc, phone = paired(relay, tmp_path, 'pc', 'phone')
    pc.wire.down()
    phone.wire.down()
    pc.wire.up()
    settle(pc)
    assert 'phone' not in online(pc)
    phone.wire.up()
    settle(pc, phone)
    assert 'phone' in online(pc) and 'pc' in online(phone)


# --- Clocks --------------------------------------------------------------------------------


def _box(h, k, off_ms, **body):
    return household.seal_with(h.key, household.stamp(h, {'k': k, 'to': '*', **body}, int(time.time() * 1000) + off_ms))


def test_presence_is_true_whatever_a_clock_says(tmp_path):
    h = household.create(tmp_path)
    other = household.Household(key=h.key, me='ab' * 8, made=0, seen={})
    now = int(time.time() * 1000)
    for k in household.LASTING:
        payload, why = household.read_box(h, _box(other, k, -3_600_000), now)
        assert payload is not None and why == '', k


def test_a_command_with_a_wrong_clock_is_still_never_run_late(tmp_path):
    h = household.create(tmp_path)
    other = household.Household(key=h.key, me='ab' * 8, made=0, seen={})
    payload, why = household.read_box(h, _box(other, 'cmd', -120_000), int(time.time() * 1000))
    assert why == 'stale' and payload is not None


def test_both_devices_use_the_time_the_hub_keeps(relay, tmp_path):
    pc, phone = paired(relay, tmp_path, 'pc', 'phone')
    # The pc's own clock is two hours out; the time from the hub is right.
    real = int(time.time() * 1000)
    pc.wire.now_ms = lambda: real
    phone.wire.now_ms = lambda: real
    assert pc.dev.post(phone.me, 'cmd', {'c': 'play'})
    settle(pc, phone)
    frames = phone.frames('cmd')
    assert frames and abs(frames[-1]['msg']['ts'] - real) < 5
    assert json.dumps(frames[-1]['msg'])

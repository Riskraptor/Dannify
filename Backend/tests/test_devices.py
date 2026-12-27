"""Device control between copies of Dannify (dannify/devices.py).

Each copy here is a Devices with a line of its own (Wire), standing in for
hub.py's: it says what hub.py says to the relay and takes back what hub.py
takes. The relay is the real one (rooms/server.py), driven without a network:
its line handling is the same code a deployed relay runs, so routes, tags,
pairing mailboxes and their refusals behave here as they do there.
"""

from __future__ import annotations

import asyncio
import base64
import collections
import json
import re
import sys
import time
from pathlib import Path

import pytest

from dannify import devices, household
from dannify.routes import devices as device_routes

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'rooms'))
import server as relay_server  # noqa: E402  (the relay as deployed)


class Box:
    """A connection's outbox on the relay: what is put in it reaches its wire."""

    def __init__(self, wire: 'Wire') -> None:
        self.wire = wire

    def put(self, message, droppable=False):
        self.wire.inbox.append(message if isinstance(message, str) else json.dumps(message))
        return True

    def close(self, code, reason):
        pass

    def stop(self):
        pass


class Wire:
    """One copy's line to the relay, as hub.py keeps it."""

    def __init__(self, relay, data_dir: Path, n: int) -> None:
        self.relay, self.data_dir, self.n = relay, data_dir, n
        self.ws = None
        self.inbox: collections.deque[str] = collections.deque()
        self.listeners = []
        self._features = frozenset()
        self.sent = []

    # What devices.py uses (hub.py's names).
    def connected(self):
        return self.ws is not None

    def features(self):
        return self._features if self.ws is not None else frozenset()

    def say_now(self, message):
        if self.ws is None:
            return False
        self.sent.append(message)
        self.relay.on_line(self.ws, message['t'], json.loads(json.dumps(message)), '127.0.0.1')
        return True

    def on_frame(self, listener):
        self.listeners.append(listener)
        return lambda: self.listeners.remove(listener)

    def rejoin(self):
        if 'dev' not in self.features():
            return False
        h = household.load(self.data_dir)
        return self.say_now({'t': 'dev-sub', 'v': 1, 'r': household.route_proof(h)} if h else {'t': 'dev-unsub'})

    # The test's.
    def up(self):
        self.ws = object()
        self.relay.outboxes[self.ws] = Box(self)
        app = {'id': f'{self.n:032x}', 'platform': 'windows', 'version': '5.0.0'}
        self.relay.on_line(self.ws, 'hello', {'t': 'hello', 'v': 3, 'app': app}, '127.0.0.1')

    def down(self):
        ws, self.ws = self.ws, None
        self.relay.line_gone(ws)
        self.relay.apps.pop(ws, None)
        self.relay.outboxes.pop(ws, None)
        self.inbox.clear()
        self._features = frozenset()
        self.tell({'t': 'dev-line', 'up': False})

    def tell(self, frame):
        for listener in list(self.listeners):
            listener(frame)

    def deliver(self):
        while self.inbox:
            msg = json.loads(self.inbox.popleft())
            if msg['t'] == 'hi':
                self._features = frozenset(msg.get('features') or [])
                h = household.load(self.data_dir) if 'dev' in self._features else None
                if h is not None:
                    self.say_now({'t': 'dev-sub', 'v': 1, 'r': household.route_proof(h)})
                self.tell({'t': 'dev-line', 'up': True, 'features': sorted(self._features)})
            elif msg['t'].startswith(('dev', 'pair')) or msg['t'] == 'error':
                self.tell(msg)


class Copy:
    """A copy of Dannify: its devices, its line, and what its window was told."""

    def __init__(self, relay, root: Path, name: str, n: int) -> None:
        self.dir = root / name
        self.wire = Wire(relay, self.dir, n)
        self.told = []
        self.dev = devices.Devices(self.dir, self.wire, self.told.append, name=name, platform='windows',
                                   version='5.0.0')
        self.wire.up()

    def frames(self, k=None):
        return [m for m in self.told if m.get('ev') == 'frame' and (k is None or m['msg']['k'] == k)]

    @property
    def me(self):
        return household.load(self.dir).me


def settle(*copies):
    while any(c.wire.inbox for c in copies):
        for c in copies:
            c.wire.deliver()


def now_ms():
    return int(time.time() * 1000)


@pytest.fixture
def relay():
    return relay_server.Relay()


def pair(door: Copy, visitor: Copy, *everyone: Copy) -> None:
    """*visitor* added to *door*'s household, as a person does it."""

    group = (door, visitor, *everyone)
    opened = door.dev.open_pairing()
    settle(*group)
    joined = visitor.dev.join_pairing(opened['code'])
    settle(*group)
    assert door.dev.answer(joined['number'])
    settle(*group)


def test_a_full_pairing_works_and_the_door_offers_the_visitor_s_number(tmp_path, relay):
    desk, phone = Copy(relay, tmp_path, 'Desk', 1), Copy(relay, tmp_path, 'Pixel 8', 2)
    settle(desk, phone)
    assert desk.dev.status()['paired'] is False and desk.dev.status()['line'] == 'up'
    opened = desk.dev.open_pairing()
    code = opened['code']
    assert re.fullmatch(r'[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{16}', code)
    assert opened['link'] == f'https://dannify.kavangi.co.ke/pair/#{code}'
    assert opened['svg'].startswith('<svg') and opened['ends'] > now_ms() + 290_000
    settle(desk, phone)
    assert desk.dev.status()['pair']['state'] == 'open' and desk.dev.status()['paired'] is True
    # Scanned: the visitor comes by the link.
    joined = phone.dev.join_pairing(opened['link'])
    assert joined['ok'] is True and 10 <= joined['number'] <= 99
    settle(desk, phone)
    asked = desk.dev.status()['pair']
    assert asked['state'] == 'choose' and asked['name'] == 'Pixel 8'
    assert joined['number'] in asked['choices'] and len(set(asked['choices'])) == 3
    assert phone.dev.status()['pair'] == {**phone.dev.status()['pair'], 'state': 'joining', 'number': joined['number']}
    assert desk.dev.answer(joined['number']) is True
    settle(desk, phone)
    assert desk.dev.status()['pair']['state'] == phone.dev.status()['pair']['state'] == 'done'
    assert household.load(phone.dir).key == household.load(desk.dir).key
    assert household.load(phone.dir).me != household.load(desk.dir).me
    # One route, both on it, each listing the other as there now.
    assert len(relay.routes) == 1 and len(next(iter(relay.routes.values()))) == 2
    assert [(d['name'], d['plat'], d['online']) for d in desk.dev.status()['list']] == [('Pixel 8', 'windows', True)]
    assert [(d['name'], d['online']) for d in phone.dev.status()['list']] == [('Desk', True)]
    assert any(m['type'] == 'device' and m['ev'] == 'pair' and m['pair']['state'] == 'done' for m in phone.told)
    # Nothing secret reaches either window.
    key = household.load(desk.dir).key
    for told in (desk.told, phone.told):
        text = json.dumps(told)
        assert base64.urlsafe_b64encode(key).decode().rstrip('=') not in text and key.hex() not in text


def test_a_wrong_number_fails_on_both_sides_and_spends_the_code(tmp_path, relay):
    desk, phone, other = (Copy(relay, tmp_path, name, n) for n, name in enumerate(('Desk', 'Phone', 'Other'), 1))
    settle(desk, phone, other)
    opened = desk.dev.open_pairing()
    settle(desk, phone, other)
    joined = phone.dev.join_pairing(opened['code'])
    settle(desk, phone, other)
    wrong = next(n for n in desk.dev.status()['pair']['choices'] if n != joined['number'])
    assert desk.dev.answer(wrong) is False
    settle(desk, phone, other)
    assert (desk.dev.status()['pair']['state'], desk.dev.status()['pair']['why']) == ('failed', 'wrong')
    assert (phone.dev.status()['pair']['state'], phone.dev.status()['pair']['why']) == ('failed', 'wrong')
    assert household.load(phone.dir) is None
    assert desk.dev.answer(joined['number']) is False  # one try
    other.dev.join_pairing(opened['code'])
    settle(desk, phone, other)
    assert (other.dev.status()['pair']['state'], other.dev.status()['pair']['why']) == ('failed', 'used')


def test_a_second_join_gets_pair_used(tmp_path, relay):
    desk, phone, other = (Copy(relay, tmp_path, name, n) for n, name in enumerate(('Desk', 'Phone', 'Other'), 1))
    settle(desk, phone, other)
    opened = desk.dev.open_pairing()
    settle(desk, phone, other)
    phone.dev.join_pairing(opened['code'])
    settle(desk, phone, other)
    other.dev.join_pairing(opened['code'].lower())
    settle(desk, phone, other)
    assert (other.dev.status()['pair']['state'], other.dev.status()['pair']['why']) == ('failed', 'used')
    assert desk.dev.status()['pair']['name'] == 'Phone'  # the first visitor's, still to choose
    assert phone.dev.status()['pair']['state'] == 'joining'


def test_a_code_that_is_not_one_or_a_line_that_is_down_joins_nothing(tmp_path, relay):
    phone = Copy(relay, tmp_path, 'Phone', 1)
    settle(phone)
    assert phone.dev.join_pairing('ABCD-EFGH-JKLM-NPQ') == {'ok': False, 'why': 'code'}
    phone.wire.down()
    assert phone.dev.join_pairing('ABCD-EFGH-JKLM-NPQR') == {'ok': False, 'why': 'offline'}
    assert phone.dev.open_pairing() is None
    assert phone.dev.status()['line'] == 'down'


def test_sending_while_the_line_is_down_returns_sent_false(tmp_path, relay, monkeypatch):
    desk, phone = Copy(relay, tmp_path, 'Desk', 1), Copy(relay, tmp_path, 'Phone', 2)
    settle(desk, phone)
    pair(desk, phone)
    monkeypatch.setattr(devices, '_default', desk.dev)
    desk.wire.down()
    answer = asyncio.run(device_routes.devices_send_endpoint({'to': '*', 'k': 'look', 'body': {'q': True}}))
    assert answer == {'sent': False, 'i': ''}
    assert desk.dev.send(phone.me, 'cmd', {'c': 'pause'}) is False
    desk.wire.up()
    settle(desk, phone)
    answer = asyncio.run(device_routes.devices_send_endpoint({'to': phone.me, 'k': 'cmd', 'body': {'c': 'play'}}))
    assert answer['sent'] is True and re.fullmatch(r'[0-9a-f]{16}', answer['i'])
    settle(desk, phone)
    cmds = phone.frames('cmd')
    assert [(m['msg']['c'], m['msg']['i'], m['d']) for m in cmds] == [('play', answer['i'], desk.me)]
    assert not phone.frames('look')  # what was said while down never came


def test_what_the_window_may_send_and_what_reaches_the_other_window(tmp_path, relay):
    desk, phone, tv = (Copy(relay, tmp_path, name, n) for n, name in enumerate(('Desk', 'Phone', 'TV'), 1))
    settle(desk, phone, tv)
    pair(desk, phone, tv)
    pair(desk, tv, phone)
    # Only the kinds the window has words for, to one device or all.
    assert desk.dev.send('*', 'bye', {}) is False
    assert desk.dev.send('*', 'settings', {'x': 1}) is False
    assert desk.dev.send('nobody', 'cmd', {'c': 'play'}) is False
    # One device's command is for that device's window only.
    assert desk.dev.send(phone.me, 'cmd', {'c': 'pause', 'f': tv.me, 'ts': 1})
    settle(desk, phone, tv)
    got = phone.frames('cmd')[-1]
    assert got['msg']['f'] == desk.me and got['msg']['to'] == phone.me and got['msg']['ts'] > 1
    assert not tv.frames('cmd')
    # A look to everyone reaches everyone else.
    assert desk.dev.send('*', 'look', {'q': True})
    settle(desk, phone, tv)
    assert phone.frames('look') and tv.frames('look') and not desk.frames('look')


def test_a_command_too_old_is_answered_stale_and_never_reaches_the_window(tmp_path, relay):
    desk, phone = Copy(relay, tmp_path, 'Desk', 1), Copy(relay, tmp_path, 'Phone', 2)
    settle(desk, phone)
    pair(desk, phone)
    h = household.load(phone.dir)
    old = household.seal_with(h.key, {
        'v': 1, 'i': '0123456789abcdef', 'f': h.me, 'ts': now_ms() - 70_000, 'k': 'cmd', 'to': desk.me, 'c': 'play',
    })
    tag = next(c for c, d in desk.dev.tags.items() if d == h.me)
    before = len(desk.frames())
    desk.dev.on_frame({'t': 'dev', 'c': tag, 'b': old})
    settle(desk, phone)
    assert len(desk.frames()) == before
    ack = phone.frames('ack')[-1]['msg']
    assert (ack['re'], ack['ok'], ack['why'], ack['to']) == ('0123456789abcdef', False, 'stale', h.me)


def test_dev_left_maps_the_tag_to_the_device_it_was(tmp_path, relay):
    desk, phone = Copy(relay, tmp_path, 'Desk', 1), Copy(relay, tmp_path, 'Phone', 2)
    settle(desk, phone)
    pair(desk, phone)
    gone = phone.me
    phone.wire.down()
    settle(desk, phone)
    assert {'type': 'device', 'ev': 'left', 'd': gone} in desk.told
    listed = desk.dev.status()['list']
    assert [(d['d'], d['online']) for d in listed] == [(gone, False)] and listed[0]['last'] > 0
    # Back: listed as there again once it says so.
    phone.wire.up()
    settle(desk, phone)
    assert desk.dev.status()['list'][0]['online'] is True


def test_drop_makes_the_dropped_device_forget(tmp_path, relay):
    desk, phone, tv = (Copy(relay, tmp_path, name, n) for n, name in enumerate(('Desk', 'Phone', 'TV'), 1))
    settle(desk, phone, tv)
    pair(desk, phone, tv)
    pair(desk, tv, phone)
    dropped = phone.me
    assert desk.dev.drop(dropped) is True
    settle(desk, phone, tv)
    assert household.load(phone.dir) is None and phone.dev.status()['paired'] is False
    for still in (desk, tv):
        assert dropped not in [d['d'] for d in still.dev.status()['list']]
    assert len(next(iter(relay.routes.values()))) == 2
    assert desk.dev.drop(desk.me) is False  # leaving is leave()


def test_leave_says_bye_and_forgets(tmp_path, relay):
    desk, phone = Copy(relay, tmp_path, 'Desk', 1), Copy(relay, tmp_path, 'Phone', 2)
    settle(desk, phone)
    pair(desk, phone)
    assert phone.dev.leave() is True
    settle(desk, phone)
    assert household.load(phone.dir) is None and desk.dev.status()['list'] == []
    assert len(relay.routes) == 1 and len(next(iter(relay.routes.values()))) == 1


def test_after_start_over_the_old_instance_s_boxes_no_longer_open(tmp_path, relay):
    desk, phone = Copy(relay, tmp_path, 'Desk', 1), Copy(relay, tmp_path, 'Phone', 2)
    settle(desk, phone)
    pair(desk, phone)
    old = household.load(phone.dir)
    before = household.load(desk.dir)
    assert desk.dev.start_over() is True
    settle(desk, phone)
    now = household.load(desk.dir)
    assert now.key != before.key and now.me != before.me and len(relay.routes) == 2
    count = len(desk.frames())
    phone.dev.send('*', 'look', {})
    desk.dev.on_frame({'t': 'dev', 'c': 'abcd1234', 'b': household.seal(old, {'k': 'cmd', 'to': '*', 'c': 'play'})})
    settle(desk, phone)
    assert len(desk.frames()) == count
    assert desk.dev.status()['list'] == []


def test_a_rename_is_kept_and_told(tmp_path, relay):
    desk, phone = Copy(relay, tmp_path, 'Desk', 1), Copy(relay, tmp_path, 'Phone', 2)
    settle(desk, phone)
    pair(desk, phone)
    assert desk.dev.rename('  Living room PC\x07 ') is True
    settle(desk, phone)
    assert desk.dev.status()['me']['name'] == 'Living room PC'
    assert [d['name'] for d in phone.dev.status()['list']] == ['Living room PC']
    assert desk.dev.rename('   ') is False


def test_attach_says_what_this_device_is_ready_for(tmp_path, relay):
    desk, phone = Copy(relay, tmp_path, 'Desk', 1), Copy(relay, tmp_path, 'Phone', 2)
    settle(desk, phone)
    pair(desk, phone)
    status = phone.dev.attach({'ready': 'open-app', 'room': 'guest', 'caps': ['cmd', 'vol'], 'name': 'ignored'})
    assert status['paired'] is True
    settle(desk, phone)
    here = desk.frames('here')[-1]['msg']
    assert (here['ready'], here['room'], here['caps'], here['name']) == ('open-app', 'guest', ['cmd', 'vol'], 'Phone')


def test_the_routes_answer_while_nothing_is_started(monkeypatch):
    monkeypatch.setattr(devices, '_default', None)
    status = asyncio.run(device_routes.devices_status_endpoint())
    assert (status['on'], status['paired'], status['line']) == (False, False, 'down')
    assert asyncio.run(device_routes.devices_send_endpoint({'to': '*', 'k': 'look'})) == {'sent': False, 'i': ''}
    assert asyncio.run(device_routes.devices_pair_open_endpoint()) == {'ok': False, 'why': 'offline'}
    assert asyncio.run(device_routes.devices_leave_endpoint()) == {'ok': False}


def test_the_api_has_the_device_routes():
    from dannify import api

    paths = {route.path for route in api.router.routes}
    for path in ('/api/devices', '/api/devices/attach', '/api/devices/send', '/api/devices/pair/open',
                 '/api/devices/pair/join', '/api/devices/pair/answer', '/api/devices/pair/close',
                 '/api/devices/leave', '/api/devices/drop', '/api/devices/start-over', '/api/devices/rename'):
        assert path in paths

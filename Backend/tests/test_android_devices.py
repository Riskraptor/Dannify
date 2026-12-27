"""The Android app hears device control from the backend itself
(shell/android/host.py watch_devices): every message the window is told, so a
page out of sight can be handed it at once."""

from __future__ import annotations

import json

import pytest

from dannify import devices
from dannify.shell.android import host


class Listener:
    def __init__(self):
        self.told = []

    def message(self, text):
        self.told.append(json.loads(text))


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(devices, '_also', [])


def test_every_window_message_is_handed_to_the_app_too():
    listener = Listener()
    host.watch_devices(listener)
    frame = {'type': 'device', 'ev': 'frame', 'd': 'a' * 16, 'c': 't1', 'at': 5,
             'msg': {'k': 'cmd', 'c': 'play', 'i': 'x1', 'name': 'Café “ünïcödé”  '}}
    devices._to_window(frame)
    devices._to_window({'type': 'device', 'ev': 'left', 'd': 'b' * 16})
    assert listener.told == [frame, {'type': 'device', 'ev': 'left', 'd': 'b' * 16}]


def test_only_device_messages_are_handed_over():
    listener = Listener()
    host.watch_devices(listener)
    devices._to_window({'type': 'progress', 'id': 1})
    devices._to_window('not a message')
    assert listener.told == []


def test_the_apps_trouble_never_stops_the_window_from_hearing():
    class Broken:
        def message(self, text):
            raise RuntimeError('the app is closing')

    host.watch_devices(Broken())
    later = Listener()
    devices.also_tell(lambda m: later.message(json.dumps(m)))
    devices._to_window({'type': 'device', 'ev': 'line', 'status': {}})
    assert later.told == [{'type': 'device', 'ev': 'line', 'status': {}}]


def test_a_listener_is_added_once():
    def listener(_):
        return None

    devices.also_tell(listener)
    devices.also_tell(listener)
    assert devices._also == [listener]

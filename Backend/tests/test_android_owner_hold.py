"""The Android app hears of the owner's pause from the backend itself
(shell/android/host.py), so its notification and widgets follow it with the
page gone: once at once, then whenever it changes, and only then."""

from __future__ import annotations

import json

import pytest

from dannify import control, live
from dannify.shell.android import host


class Listener:
    def __init__(self):
        self.told = []

    def changed(self, text):
        self.told.append(json.loads(text))


@pytest.fixture
def state(monkeypatch):
    monkeypatch.setattr(live, '_listeners', [])
    monkeypatch.setattr(live, '_tick_listeners', [])
    now = {'pause': None, 'off': {}, 'welcome': None}
    monkeypatch.setattr(control, 'status', lambda: dict(now))
    return now


def test_the_state_is_the_pause_and_the_parts_switched_off(state):
    state['pause'] = {'id': 'p1', 'text': {'en': 'Back soon'}, 'until': 1900000000}
    state['off'] = {'streaming': {'text': {}}}
    assert json.loads(host.owner_state()) == {
        'pause': {'id': 'p1', 'text': {'en': 'Back soon'}, 'until': 1900000000},
        'off': {'streaming': {'text': {}}},
    }


def test_the_app_is_told_at_once_then_only_of_changes(state):
    listener = Listener()
    host.watch_owner(listener)
    assert listener.told == [{'pause': None, 'off': {}}]

    # A look that found nothing new says nothing.
    for tick in list(live._tick_listeners):
        tick()
    assert len(listener.told) == 1

    state['pause'] = {'id': 'p1', 'text': {'en': 'Back soon'}}
    for tick in list(live._tick_listeners):
        tick()
    assert listener.told[-1]['pause']['id'] == 'p1'

    # A new signed file is heard of too.
    state['pause'] = None
    for change in list(live._listeners):
        change({'version': 9})
    assert listener.told[-1] == {'pause': None, 'off': {}}
    assert len(listener.told) == 3


def test_a_state_that_cannot_be_read_tells_nothing(state, monkeypatch):
    listener = Listener()
    host.watch_owner(listener)

    def broken():
        raise RuntimeError('no')

    monkeypatch.setattr(control, 'status', broken)
    for tick in list(live._tick_listeners):
        tick()
    assert len(listener.told) == 1

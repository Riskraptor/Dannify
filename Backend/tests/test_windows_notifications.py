"""Windows' notifications from the app: what they say, and that a click ends
up where the notification was about (shell/windows/notify.py), by the toast
or by the tray's balloon."""

from __future__ import annotations

import ast
import json
import os
import threading
from typing import Any, Callable
from xml.etree import ElementTree
from urllib.parse import parse_qs, urlencode
from xml.sax.saxutils import escape, quoteattr

from loguru import logger

from tests._shell_source import windows_tree


def _load(*names: str, **extra: Any) -> dict:
    wanted = [
        node for node in windows_tree().body
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name in names
    ]
    namespace: dict = {
        'Any': Any, 'Callable': Callable, 'escape': escape, 'quoteattr': quoteattr, '_REPLY_BOX': 'reply', 'parse_qs': parse_qs, 'urlencode': urlencode, '_FROZEN': False, 'os': os, 'json': json,
        'logger': logger, 'threading': threading, **extra,
    }
    exec(compile(ast.Module(body=wanted, type_ignores=[]), 'shell', 'exec'), namespace)
    return namespace


NS = _load('toast_xml', 'pressed', 'Notifier', 'Toasts', '_Tray', _track_label=str, _tray_tooltip=str, _write_prefs=dict, APP_TITLE='Dannify')
toast_xml = NS['toast_xml']


class FakeToasts:
    def __init__(self, shows: bool = True, off: bool = False) -> None:
        self.shows, self.off, self.shown = shows, off, []

    def turned_off(self) -> bool:
        return self.off

    def show(self, title: str, text: str, tag: str = '', reply: Any = None) -> bool:
        self.shown.append((title, text, tag))
        return self.shows



class FakeApi:
    _close_to_tray = True
    _hidden = True

    def __init__(self, tray: Any = None) -> None:
        self._tray = tray
        self.shown = 0
        self.scripts: list[str] = []
        self.done = threading.Event()

    def _show_from_tray(self) -> None:
        self.shown += 1

    def _eval(self, script: str) -> None:
        self.scripts.append(script)
        self.done.set()

    def _ui(self, fn: Callable, wait: bool = False) -> Any:
        return fn()


class FakeTray:
    available = True

    def __init__(self) -> None:
        self.balloons: list[tuple] = []
        self.answer: Any = None

    def balloon(self, title: str, text: str, on_click: Any = None, tag: str = '') -> bool:
        self.balloons.append((title, text, tag))
        self.answer = (lambda: on_click(tag)) if on_click else None
        return True


def notifier(api: Any, toasts: Any) -> Any:
    made = NS['Notifier'].__new__(NS['Notifier'])
    made._api = api
    made._toasts = toasts
    return made


def test_a_toast_says_its_words_safely():
    xml = toast_xml('Ana & co <3', 'a "quote" </text><text>more', 'room-chat')
    words = [e.text for e in ElementTree.fromstring(xml).iter('text')]
    assert words == ['Ana & co <3', 'a "quote" </text><text>more']


def test_a_notification_with_nothing_more_to_say_has_no_empty_line():
    xml = toast_xml('Dannify 5.1 is ready', '', 'update-ready')
    assert [e.text for e in ElementTree.fromstring(xml).iter('text')] == ['Dannify 5.1 is ready']


def test_a_room_makes_one_sound_and_an_update_keeps_windows_own():
    assert ElementTree.fromstring(toast_xml('Ana', 'hi', 'room-chat')).find('audio').get('silent') == 'true'
    assert ElementTree.fromstring(toast_xml('Dannify', 'ready', 'update-ready')).find('audio') is None


def test_a_click_brings_the_window_back_then_tells_the_page_which():
    api = FakeApi()
    notifier(api, FakeToasts())._clicked('room-chat')
    assert api.done.wait(2)
    assert api.shown == 1
    assert json.dumps({'tag': 'room-chat'}) in api.scripts[0]
    assert 'dannify:notification-click' in api.scripts[0]


def test_the_balloon_goes_where_the_toast_would_have():
    tray = FakeTray()
    api = FakeApi(tray)
    assert notifier(api, FakeToasts(shows=False)).show('Ana', 'hi', 'room-mention') is True
    assert tray.balloons == [('Ana', 'hi', 'room-mention')]
    tray.answer()
    assert api.done.wait(2)
    assert api.shown == 1 and '"room-mention"' in api.scripts[0]


def test_nothing_is_put_up_when_windows_has_them_turned_off():
    tray = FakeTray()
    toasts = FakeToasts(off=True)
    assert notifier(FakeApi(tray), toasts).show('Ana', 'hi', 'room-chat') is False
    assert toasts.shown == [] and tray.balloons == []


def test_the_toast_is_tried_first_and_the_balloon_stays_out_of_it():
    tray = FakeTray()
    toasts = FakeToasts()
    assert notifier(FakeApi(tray), toasts).show('  Ana\n ', ' hi ', 'room-chat') is True
    assert toasts.shown == [('Ana', 'hi', 'room-chat')] and tray.balloons == []


def tray(api: Any) -> Any:
    made = NS['_Tray'].__new__(NS['_Tray'])
    made._api = api
    made._on_balloon = None
    return made


def test_the_trays_own_hint_just_opens_the_window():
    api = FakeApi()
    tray(api)._balloon_clicked()
    assert api.shown == 1 and api.scripts == []


def test_a_balloon_about_something_is_answered_once():
    api = FakeApi()
    icon = tray(api)
    told: list[str] = []
    icon._on_balloon = lambda: told.append('room-chat')
    icon._balloon_clicked()
    assert told == ['room-chat'] and api.shown == 0
    # The next balloon, the tray's own hint, is not taken for this one.
    icon._balloon_clicked()
    assert told == ['room-chat'] and api.shown == 1


BOX = {'word': 'Re"ply <now>', 'room': 'B4TJSU', 're': 'm1'}


def test_a_rooms_toast_has_a_box_to_answer_in_and_others_do_not():
    plain = toast_xml('Ann', 'hello', 'room-chat')
    assert '<input' not in plain and '<actions>' not in plain
    # What Windows reads must stay well formed whatever the words say.
    root = ElementTree.fromstring(toast_xml('Ann', 'hello', 'room-chat', BOX))
    field = root.find('actions/input')
    action = root.find('actions/action')
    assert field.get('id') == action.get('hint-inputId') == 'reply'
    assert field.get('placeHolderContent') == action.get('content') == 'Re"ply <now>'


def test_a_press_says_what_it_was_for():
    root = ElementTree.fromstring(toast_xml('Ann', 'hello', 'room-chat', BOX))
    opened, answered = root.get('launch'), root.find('actions/action').get('arguments')
    # As Windows hands them over, seen on a real press: the box is there, empty.
    assert NS['pressed'](opened, {'reply': ''}) == ('room-chat', None)
    assert NS['pressed'](answered, {'reply': '  on my way '}) == ('room-chat', {'room': 'B4TJSU', 're': 'm1', 'text': 'on my way'})
    # The button with nothing typed is only a press.
    assert NS['pressed'](answered, {'reply': '   '}) == ('room-chat', None)
    assert NS['pressed']('', {}) == ('', None)


def test_an_answer_typed_on_a_toast_goes_to_the_room_and_the_window_stays_where_it_is():
    api = FakeApi()
    api._eval = lambda script: (api.scripts.append(script), api.done.set())
    notifier = NS['Notifier'](api)
    notifier._pressed(ElementTree.fromstring(toast_xml('Ann', 'hi', 'room-chat', BOX)).find('actions/action').get('arguments'), {'reply': 'on my "way"'})
    assert api.done.wait(2)
    assert api.shown == 0
    name, detail = api.scripts[0].split("new CustomEvent('")[1].split("', { detail: ")
    assert name == 'dannify:room-reply'
    assert json.loads(detail.split(' }))')[0]) == {'text': 'on my "way"', 're': 'm1', 'room': 'B4TJSU'}


def test_a_plain_press_brings_the_window_and_tells_the_page_which():
    api = FakeApi()
    api._eval = lambda script: (api.scripts.append(script), api.done.set())
    notifier = NS['Notifier'](api)
    notifier._pressed(ElementTree.fromstring(toast_xml('Ann', 'hi', 'room-chat')).get('launch'), {})
    assert api.done.wait(2)
    assert api.shown == 1
    assert 'dannify:notification-click' in api.scripts[0] and 'room-chat' in api.scripts[0]

"""The desktop shells and the owner's pause, and the desktop's icons.

While the owner has Dannify paused nothing from the system starts the music
(a media key, the tray, a taskbar button, the media panel) and nothing pops
up; a notification from the page is a toast on Windows, else the tray's
balloon; after an update brings a new icon, the shortcuts are drawn again;
and the icon is drawn for every size it is shown at.
"""

from __future__ import annotations

import ast
import hashlib
import os
import struct
import threading
from pathlib import Path
from typing import Any, Optional

import pytest

from dannify import control
from dannify.shell import owner
from urllib.parse import urlencode
from xml.sax.saxutils import quoteattr

from tests._shell_source import windows_tree

BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture()
def paused(monkeypatch):
    monkeypatch.setattr(control, 'paused', lambda now=None: {'id': 'p', 'text': {}})


# --- Nothing starts the music while paused ------------------------------------


def test_media_from_the_system_reaches_the_player_unless_paused(monkeypatch):
    monkeypatch.setattr(control, 'paused', lambda now=None: None)
    for cmd in ('toggle', 'play', 'next', 'prev', 'seek:10', 'pause'):
        assert owner.media_allowed(cmd), cmd


def test_while_paused_only_stopping_the_music_gets_through(paused):
    for cmd in ('toggle', 'play', 'next', 'prev', 'seek:10', 'like'):
        assert not owner.media_allowed(cmd), cmd
    assert owner.media_allowed('pause')
    assert owner.media_allowed('stop')


def test_a_notification_is_cleaned_and_waits_for_the_pause_to_end(monkeypatch):
    monkeypatch.setattr(control, 'paused', lambda now=None: None)
    assert owner.notice({'title': '  Room\n  chat ', 'text': 'Hi there', 'tag': 'room:AB<script>'}) == (
        'Room chat', 'Hi there', 'room:ABscript',
    )
    assert owner.notice({'title': '', 'text': ''}) is None
    assert owner.notice('not a dict') is None
    assert owner.notice({'text': 'x' * 1000})[1] == 'x' * 400
    assert owner.notice({'text': 'only words'})[0] == 'Dannify'
    monkeypatch.setattr(control, 'paused', lambda now=None: {'id': 'p'})
    assert owner.notice({'title': 'Room', 'text': 'Hi'}) is None


# --- Windows: the toast and the balloon ------------------------------------------


def _load(*names: str, **extra: Any) -> dict:
    """Single definitions out of the Windows shell, without importing it."""

    tree = windows_tree()
    wanted = [
        node for node in tree.body
        if (isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name in names)
        or (isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id in names for t in node.targets))
    ]

    class Quiet:
        def opt(self, *a, **k):
            return self

        def debug(self, *a, **k):
            pass

        info = debug

    namespace: dict = {'logger': Quiet(), 'Path': Path, 'Optional': Optional, 'Any': Any, 'quoteattr': quoteattr, 'urlencode': urlencode,
                       '_REPLY_BOX': 'reply', '_FROZEN': False, 'os': os, **extra}
    exec(compile(ast.Module(body=wanted, type_ignores=[]), 'shell.py', 'exec'), namespace)
    return namespace


def test_the_toast_says_the_words_and_nothing_else():
    from xml.sax.saxutils import escape

    from xml.dom import minidom

    ns = _load('toast_xml', escape=escape)
    toast = ns['toast_xml']('Ann & <Bo>', 'Play "this" next')
    assert '<text>Ann &amp; &lt;Bo&gt;</text>' in toast
    assert '<text>Play "this" next</text>' in toast
    minidom.parseString(toast)  # well formed


def test_with_no_toast_the_tray_balloon_says_it_and_goes_again(monkeypatch):
    timers = []

    class FakeTimer:
        def __init__(self, delay, fn):
            self.delay, self.fn, self.daemon = delay, fn, False
            timers.append(self)

        def start(self):
            pass

    class FakeThreading:
        Timer = FakeTimer
        Lock = threading.Lock

    class Toasts:
        def __init__(self, on_click, answers=False):
            self.on_click = on_click

        def turned_off(self):
            return False

        def show(self, *a):
            return False

    class Tray:
        def __init__(self):
            self.available = False
            self.said = []
            self.gone = False

        def install(self):
            self.available = True
            return True

        def balloon(self, title, text, on_click=None, tag=''):
            self.said.append((title, text))
            return True

        def dispose(self):
            self.gone = True

    class Api:
        _close_to_tray = False
        _hidden = False

        def __init__(self):
            self._tray = Tray()

        def _ui(self, fn, wait=False):
            return fn()

        def _show_from_tray(self):
            pass

    ns = _load('Notifier', Toasts=Toasts, threading=FakeThreading)
    api = Api()
    assert ns['Notifier'](api).show('Room', 'Hello', 'room:1') is True
    assert api._tray.said == [('Room', 'Hello')]
    # Put up for this alone: taken down again once the balloon has had its time.
    assert timers and timers[0].delay > 5
    timers[0].fn()
    assert api._tray.gone


def test_app_notify_shows_nothing_while_paused(paused):
    source = (BACKEND / 'dannify' / 'shell' / 'windows' / 'actions.py').read_text(encoding='utf-8')
    tree = ast.parse(source)
    method = next(
        node for cls in tree.body if isinstance(cls, ast.ClassDef)
        for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == 'app_notify'
    )
    ns: dict = {'owner': owner, 'logger': None}
    exec(compile(ast.Module(body=[method], type_ignores=[]), 'actions.py', 'exec'), ns)
    asked = []

    class Self:
        class _notifier:
            @staticmethod
            def show(*a):
                asked.append(a)
                return True

    assert ns['app_notify'](Self(), {'title': 'Room', 'text': 'Hi'}) is False
    assert asked == []


# --- The shortcuts' icon after an update -----------------------------------------


def _icons_ns(tmp_path, prefs: dict) -> dict:
    return _load(
        '_sha256', 'refresh', 'shortcuts', '_NAME', '_FOLDERS',
        _WIN=True, hashlib=hashlib, os=os, time=__import__('time'),
        _read_prefs=lambda: dict(prefs), _write_prefs=prefs.update,
        _folder=lambda csidl: tmp_path if csidl == 0x0010 else None,
        Callable=Any, _tell=lambda paths: None,
    )


def test_the_shortcuts_are_drawn_again_once_the_new_launcher_is_in(tmp_path):
    prefs: dict = {}
    ns = _icons_ns(tmp_path, prefs)
    launcher = tmp_path / 'Dannify.exe'
    bundled = tmp_path / 'launcher.exe'
    launcher.write_bytes(b'old launcher, old icon')
    bundled.write_bytes(b'new launcher, new icon')
    (tmp_path / 'Dannify.lnk').write_bytes(b'shortcut')
    told, waits = [], []

    def sleep(seconds):
        waits.append(seconds)
        # The launcher is put in place while it waits (layout.refresh_launcher).
        launcher.write_bytes(bundled.read_bytes())

    assert ns['refresh'](launcher, bundled, sleep=sleep, tell=told.append) is True
    assert waits, 'it waited for the new launcher'
    assert told == [[launcher, tmp_path / 'Dannify.lnk']]
    assert prefs['shell_icon'] == hashlib.sha256(b'new launcher, new icon').hexdigest()
    # Once per launcher: the next start says nothing.
    assert ns['refresh'](launcher, bundled, sleep=sleep, tell=told.append) is False
    assert len(told) == 1


def test_a_launcher_still_in_use_is_left_for_a_later_start(tmp_path):
    prefs: dict = {}
    ns = _icons_ns(tmp_path, prefs)
    launcher = tmp_path / 'Dannify.exe'
    bundled = tmp_path / 'launcher.exe'
    launcher.write_bytes(b'old')
    bundled.write_bytes(b'new')
    told = []
    assert ns['refresh'](launcher, bundled, patience=10, sleep=lambda s: None, tell=told.append) is False
    assert told == [] and 'shell_icon' not in prefs


# --- The icon at every size ----------------------------------------------------------


def _png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    assert data[:8] == b'\x89PNG\r\n\x1a\n'
    return struct.unpack('>II', data[16:24])


def test_the_windows_icon_has_every_size_drawn_for_itself():
    data = (BACKEND / 'assets' / 'dannify.ico').read_bytes()
    reserved, kind, count = struct.unpack('<HHH', data[:6])
    assert (reserved, kind) == (0, 1)
    sizes = set()
    for i in range(count):
        width = data[6 + 16 * i]
        sizes.add(width or 256)
    # The tray at 100 %, 125 % and 150 %, the title bar, the taskbar and Explorer.
    assert {16, 20, 24, 32, 40, 48, 64, 256} <= sizes


def test_linux_has_the_icon_at_every_size_its_desktops_ask_for():
    folder = BACKEND / 'assets' / 'icons'
    for px in (16, 22, 24, 32, 48, 64, 128, 256, 512):
        assert _png_size(folder / f'dannify-{px}.png') == (px, px), px
    assert (folder / 'dannify.svg').read_text(encoding='utf-8').startswith('<svg')
    deb = (BACKEND.parent / 'packaging' / 'linux' / 'build-deb.sh').read_text(encoding='utf-8')
    assert 'hicolor/${px}x${px}/apps/dannify.png' in deb and 'scalable/apps/dannify.svg' in deb


def test_the_splash_shows_the_mark(monkeypatch, tmp_path):
    from dannify.shell import mark

    assert mark.TILE_SVG.startswith('<svg') and mark.TILE_SVG.rstrip().endswith('</svg>')
    icon_svg = (BACKEND / 'assets' / 'icons' / 'dannify.svg').read_text(encoding='utf-8')
    assert mark.TILE_SVG.strip() == icon_svg.strip(), 'one drawing, from make_icons.py'
    monkeypatch.setenv('DANNIFY_DATA_DIR', str(tmp_path))
    from dannify.shell import core

    page = core.splash_html('dark')
    assert mark.TILE_SVG.strip() in page
    assert "<h2>" not in page
    assert mark.TILE_SVG.strip() not in core.failed_html('dark'), 'a failure says only what to do'


def test_a_box_to_answer_in_is_only_offered_for_a_room_and_is_cleaned():
    assert owner.reply_box({'title': 'Ann', 'text': 'hi'}) is None
    assert owner.reply_box({'replyWord': 'Reply'}) is None
    assert owner.reply_box('nope') is None
    assert owner.reply_box({'replyWord': ' Reply\n', 'roomId': 'B4T<JSU', 'id': 'm-1"x'}) == {'word': 'Reply', 'room': 'B4TJSU', 're': 'm-1x'}


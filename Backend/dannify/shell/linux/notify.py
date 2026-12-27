"""Notifications from the app (a message in a listening room), through the
desktop's own notification service: the freedesktop one every Linux desktop
runs, asked over D-Bus, and notify-send where that cannot be reached.
Clicking one brings the window to the front, and the page is told which one
it was (``dannify:notification-click``, with its tag)."""

from __future__ import annotations

import html
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable, Optional

from loguru import logger

from ..core import APP_TITLE
from .gtk import APP_ID, Gio, GLib, on_ui

_BUS = 'org.freedesktop.Notifications'
_PATH = '/org/freedesktop/Notifications'


def body_text(text: str) -> str:
    """A message as a notification's body, as plain words. Most services
    read the body as markup (a link, a picture, bold), so a message from
    somebody in a listening room could carry a link of its choosing, dressed
    as Dannify's own, or a picture fetched from anywhere."""

    return html.escape(str(text or ''), quote=False)


class Notifier:
    def __init__(self, icon: Path, on_click: Callable[[str], None]) -> None:
        self._icon = icon
        self._on_click = on_click
        self._proxy: Any = None
        self._tried = False
        # Whether the service reads the body as markup (most do).
        self._markup = True
        # Ours by id (with its tag), and the last id per tag: a newer one
        # with the same tag takes the older one's place instead of piling up.
        self._mine: dict[int, str] = {}
        self._tags: dict[str, int] = {}
        self._lock = threading.Lock()

    def _connect(self) -> Optional[Any]:
        """GTK thread: the service, and its click signal heard there."""

        if self._tried:
            return self._proxy
        self._tried = True
        try:
            proxy = Gio.DBusProxy.new_for_bus_sync(
                Gio.BusType.SESSION, Gio.DBusProxyFlags.DO_NOT_AUTO_START_AT_CONSTRUCTION,
                None, _BUS, _PATH, _BUS, None,
            )
            proxy.connect('g-signal', self._on_signal)
            self._proxy = proxy
            try:
                caps = proxy.call_sync('GetCapabilities', None, Gio.DBusCallFlags.NONE, 2000, None)
                self._markup = 'body-markup' in list(caps.unpack()[0])
            except Exception:
                logger.opt(exception=True).debug('notification service capabilities not read')
        except Exception:
            logger.opt(exception=True).debug('no notification service on the session bus')
        return self._proxy

    def _on_signal(self, _proxy: Any, _sender: str, signal: str, params: Any) -> None:
        if signal != 'ActionInvoked':
            return
        try:
            note_id, _action = params.unpack()
        except Exception:
            return
        with self._lock:
            ours = note_id in self._mine
            tag = self._mine.get(note_id, '')
        if ours:
            self._on_click(tag)

    def show(self, title: str, text: str, tag: str = '') -> bool:
        shown = on_ui(lambda: self._show_dbus(title, text, tag), wait=True, timeout=5.0)
        if shown:
            return True
        return self._show_command(title, text)

    def _show_dbus(self, title: str, text: str, tag: str) -> bool:
        proxy = self._connect()
        if proxy is None:
            return False
        with self._lock:
            replaces = self._tags.get(tag, 0) if tag else 0
        hints = {'desktop-entry': GLib.Variant('s', APP_ID), 'category': GLib.Variant('s', 'im.received')}
        try:
            answer = proxy.call_sync(
                'Notify',
                GLib.Variant('(susssasa{sv}i)', (
                    APP_TITLE, replaces, str(self._icon), title, body_text(text) if self._markup else text,
                    ['default', APP_TITLE], hints, -1,
                )),
                Gio.DBusCallFlags.NONE, 4000, None,
            )
            note_id = int(answer.unpack()[0])
        except Exception:
            logger.opt(exception=True).debug('notification not shown over D-Bus')
            return False
        with self._lock:
            self._mine[note_id] = tag
            if tag:
                self._tags[tag] = note_id
        return True

    def _show_command(self, title: str, text: str) -> bool:
        tool = shutil.which('notify-send')
        if not tool:
            return False
        try:
            subprocess.Popen(
                # After "--", a name or a message that starts with a dash is
                # words, not one of notify-send's options.
                [tool, '--app-name', APP_TITLE, '--icon', str(self._icon), '--', title, body_text(text)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            return True
        except OSError:
            return False

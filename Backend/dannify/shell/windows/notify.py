"""Notifications from the app (a message in a listening room): Windows' own
toast, in the notification centre under Dannify's name and icon, and the
tray icon's balloon where a toast cannot be shown (a copy run from source,
whose name Windows does not know). Clicking either brings the window to the
front, wherever it was (minimised, in the tray), and the page is told which
one it was (``dannify:notification-click``, with its tag: 'room-chat' opens
the listening room's chat, ready to type in; 'update-ready' the update).

The toast comes from Windows' own notification API, reached through .NET
(which the window already runs on): nothing new is installed for it.

A room's message has a box to answer in on the toast itself. Pressing a toast
is heard by the class Windows knows Dannify by (toast_activator.py); the words go
to the page and out to the room with the window left where it is. The box is only
there while that class is: it is what makes an answer arrive. A toast outlives
only a crash of this process: what is on screen is taken back when Dannify closes
and when it starts, since a room's message is of no use once it has left the room.
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlencode
from xml.sax.saxutils import escape, quoteattr

from loguru import logger

from .base import _FROZEN, APP_USER_MODEL_ID

_TYPES = {
    'manager': 'Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime',
    'toast': 'Windows.UI.Notifications.ToastNotification, Windows.UI.Notifications, ContentType=WindowsRuntime',
    'xml': 'Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType=WindowsRuntime',
}
# Toasts kept alive (their click is heard through them), newest last.
_KEEP = 20
_REPLY_BOX = 'reply'


def toast_xml(title: str, text: str, tag: str = '', reply: dict | None = None) -> str:
    """The toast: Dannify's name and icon come with it; these are its words,
    and with *reply* ({word, room, re}) a box to answer in and a button saying it.
    What it is pressed for comes back in its arguments (read by ``pressed``).

    A room makes its own small sound as a message arrives (model/sounds.js),
    so its toast makes none: one sound for one message."""

    words = f'<text>{escape(title)}</text>' + (f'<text>{escape(text)}</text>' if text else '')
    sound = '<audio silent="true"/>' if tag.startswith('room') else ''
    actions = ''
    if reply:
        word = quoteattr(reply['word'])
        answer = quoteattr(urlencode({'do': 'reply', 'tag': tag, 'room': reply['room'], 're': reply.get('re', '')}))
        actions = (
            f'<actions><input id="{_REPLY_BOX}" type="text" placeHolderContent={word}/>'
            f'<action content={word} arguments={answer} hint-inputId="{_REPLY_BOX}" activationType="foreground"/></actions>'
        )
    launch = quoteattr(urlencode({'do': 'open', 'tag': tag}))
    return (
        f'<toast launch={launch} activationType="foreground"><visual><binding template="ToastGeneric">'
        f'{words}</binding></visual>{actions}{sound}</toast>'
    )


def pressed(args: str, inputs: dict[str, str]) -> tuple[str, dict | None]:
    """What a toast was pressed for: (its tag, and {room, re, text} if an answer
    was typed in its box and sent with its button)."""

    said = {k: v[0] for k, v in parse_qs(str(args or ''), keep_blank_values=True).items()}
    words = str(inputs.get(_REPLY_BOX) or '').strip()
    if said.get('do') == 'reply' and words:
        return said.get('tag', ''), {'room': said.get('room', ''), 're': said.get('re', ''), 'text': words}
    return said.get('tag', ''), None


def _start_menu_knows_us() -> bool:
    """Whether Windows knows Dannify's name for toasts: the installer's Start
    menu shortcut carries it. A copy run from source has none of its own."""

    for base in (os.getenv('APPDATA'), os.getenv('PROGRAMDATA')):
        if base and (Path(base) / 'Microsoft' / 'Windows' / 'Start Menu' / 'Programs' / 'Dannify.lnk').is_file():
            return True
    return False


class Toasts:
    def __init__(self, on_click: Callable[[str], None], answers: bool = False) -> None:
        self._on_click = on_click
        # The class that hears a press is listening (toast_activator.py).
        self._answers = answers
        self._notifier: Any = None
        self._types: dict[str, Any] = {}
        self._tried = False
        self._kept: list[Any] = []
        self._lock = threading.Lock()

    def _ready(self) -> bool:
        if self._tried:
            return self._notifier is not None
        self._tried = True
        if not _start_menu_knows_us():
            return False
        try:
            import clr

            clr.AddReference('System.Runtime.WindowsRuntime')
            from System import Type

            for name, full in _TYPES.items():
                found = Type.GetType(full)
                if found is None:
                    return False
                self._types[name] = found
            from Windows.UI.Notifications import ToastNotificationManager

            self._notifier = ToastNotificationManager.CreateToastNotifier(APP_USER_MODEL_ID)
            # What an earlier run that did not get to close left up.
            self._clear()
            return True
        except Exception:
            logger.opt(exception=True).debug('toasts unavailable')
            return False

    def _clear(self) -> None:
        try:
            from Windows.UI.Notifications import ToastNotificationManager

            ToastNotificationManager.History.Clear(APP_USER_MODEL_ID)
        except Exception:
            logger.opt(exception=True).debug('notifications not taken back')

    def clear(self) -> None:
        """Take back what this run has on screen (it is closing)."""

        with self._lock:
            if self._notifier is not None:
                self._clear()
            self._kept = []

    def turned_off(self) -> bool:
        """Whether Windows has Dannify's notifications turned off (Settings,
        Notifications): asked each time, as it can change while Dannify runs.
        Then nothing is put up by any way at all."""

        with self._lock:
            if not self._ready():
                return False
            try:
                return str(self._notifier.Setting) != 'Enabled'
            except Exception:
                logger.opt(exception=True).debug('could not ask about notifications')
                return False

    def show(self, title: str, text: str, tag: str = '', reply: dict | None = None) -> bool:
        with self._lock:
            if not self._ready():
                return False
            try:
                from System import Activator, Array, Object
                from Windows.Foundation import TypedEventHandler
                from Windows.UI.Notifications import ToastNotification

                # Made by .NET's activator: pythonnet cannot make a Windows
                # Runtime object itself (and a failed try ends the process).
                doc = Activator.CreateInstance(self._types['xml'])
                doc.LoadXml(toast_xml(title, text, tag, reply if self._answers else None))
                note = Activator.CreateInstance(self._types['toast'], Array[Object]([doc]))
                if tag:
                    note.Tag = tag[:64]
                    note.Group = 'dannify'

                def clicked(_sender: Any, _args: Any) -> None:
                    try:
                        self._on_click(tag)
                    except Exception:
                        logger.opt(exception=True).debug('toast click not handled')

                # A copy without the class still hears a press where Windows
                # says it here (a banner on screen).
                if not self._answers:
                    note.Activated += TypedEventHandler[ToastNotification, Object](clicked)
                self._notifier.Show(note)
                self._kept = (self._kept + [note])[-_KEEP:]
                return True
            except Exception:
                logger.opt(exception=True).debug('toast not shown')
                return False


class Notifier:
    """A toast, else the tray's balloon (put up for the moment if there is no
    tray icon, and taken down again after)."""

    def __init__(self, api: Any) -> None:
        self._api = api
        self._toasts = Toasts(self._clicked, answers=self._listen())

    def _listen(self) -> bool:
        """Have Windows tell this process when a toast is pressed. Only an installed
        copy: the class is Dannify's, and a copy run from source is not."""

        if not (_FROZEN or os.environ.get('DANNIFY_TOAST_CLASS')):
            return False
        try:
            from . import toast_activator

            toast_activator.start(self._pressed)
            return True
        except Exception:
            logger.opt(exception=True).info('notifications: could not listen for a press')
            return False

    def _pressed(self, args: str, inputs: dict[str, str]) -> None:
        tag, answer = pressed(args, inputs)
        if answer:
            self._replied(answer, answer['text'])
        else:
            self._clicked(tag)

    def _clicked(self, tag: str) -> None:
        """A toast clicked: the window in front, and the page told which."""

        self._api._show_from_tray()
        detail = json.dumps({'tag': str(tag or '')})
        script = f"window.dispatchEvent(new CustomEvent('dannify:notification-click', {{ detail: {detail} }}))"
        threading.Thread(target=self._api._eval, args=(script,), daemon=True).start()

    def _replied(self, reply: dict, words: str) -> None:
        """An answer typed on the toast: to the room, the window left where it is."""

        detail = json.dumps({'text': words, 're': reply.get('re', ''), 'room': reply.get('room', '')})
        script = f"window.dispatchEvent(new CustomEvent('dannify:room-reply', {{ detail: {detail} }}))"
        threading.Thread(target=self._api._eval, args=(script,), daemon=True).start()

    def show(self, title: str, text: str, tag: str = '', reply: dict | None = None) -> bool:
        title = ' '.join(str(title or '').split())[:120] or 'Dannify'
        text = str(text or '').strip()[:400]
        if self._toasts.turned_off():
            logger.info('Windows has Dannify\'s notifications turned off')
            return False
        if self._toasts.show(title, text, tag, reply):
            return True
        return bool(self._api._ui(lambda: self._balloon(title, text, tag), wait=True))

    def clear(self) -> None:
        """Dannify is closing: what it has on screen goes with it."""

        self._toasts.clear()

    def _balloon(self, title: str, text: str, tag: str = '') -> bool:
        """UI thread."""

        tray = self._api._tray
        if tray is None:
            return False
        had = tray.available
        if not had and not tray.install():
            return False
        shown = tray.balloon(title, text, self._clicked if tag else None, tag)
        if not had and not self._api._close_to_tray:
            # Up only for this: down again once the balloon has had its time,
            # unless the window has gone to it meanwhile.
            self._take_down_later(tray)
        return shown

    def _take_down_later(self, tray: Any) -> None:
        def down() -> None:
            if not self._api._hidden and not self._api._close_to_tray:
                tray.dispose()

        timer = threading.Timer(12.0, lambda: self._api._ui(down))
        timer.daemon = True
        timer.start()

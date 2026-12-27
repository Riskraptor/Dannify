"""The owner's pause (control.py), as every desktop shell honours it outside
the page: nothing from the system starts the music while it is in force (a
media key, the tray, a taskbar button, the desktop's media panel, a global
shortcut), and nothing pops up from Dannify either. Only stopping the music
is passed on.

The page has its own gate (frontend/src/model/gate.js); this is the same for
what reaches the player without going through the page's keys and buttons.
"""

from __future__ import annotations

from typing import Any, Optional

# What may reach the player while paused: making it quiet, never louder.
_ALWAYS = ('pause', 'stop')


def paused() -> bool:
    try:
        from dannify import control

        return control.paused() is not None
    except Exception:
        return False


def media_allowed(cmd: str) -> bool:
    """Whether a command from outside the page may go to the player now."""

    return str(cmd) in _ALWAYS or not paused()


def reply_box(payload: Any) -> Optional[dict[str, str]]:
    """What a box to answer in on the notification needs ({word, room, re}), when
    the page's app_notify call offers one: a room's message, its words not kept in."""

    if not isinstance(payload, dict):
        return None
    word = ' '.join(str(payload.get('replyWord') or '').split())[:40]
    room = ''.join(ch for ch in str(payload.get('roomId') or '') if ch.isalnum())[:32]
    if not word or not room:
        return None
    return {'word': word, 'room': room, 're': ''.join(ch for ch in str(payload.get('id') or '') if ch.isalnum() or ch in '-_')[:64]}


def notice(payload: Any) -> Optional[tuple[str, str, str]]:
    """(title, text, tag) from the page's app_notify call, made safe to show,
    or None when there is nothing to show or it is not the time (paused)."""

    if not isinstance(payload, dict) or paused():
        return None
    title = ' '.join(str(payload.get('title') or '').split())[:120]
    text = str(payload.get('text') or '').strip()[:400]
    tag = ''.join(ch for ch in str(payload.get('tag') or '') if ch.isalnum() or ch in '-_.:')[:64]
    if not (title or text):
        return None
    return title or 'Dannify', text, tag

"""Errors this copy meets, told to the owner without anyone having to report
them: on the live line (hub.py), the hub counts the same error across copies
and the owner's site lists the most common, by version and platform.

What goes is what the error is and where in Dannify's code it happened,
with anything that could name a person taken out: no paths, no addresses, no
words anyone typed, no cookies or keys (report.scrub). Each error is told
once a run, at most MAX_A_DAY a day. A network that dropped is not an error
in Dannify, and is not told. Settings > About can turn it off
("send_errors").
"""

from __future__ import annotations

import hashlib
import re
import threading
import time
from pathlib import Path
from typing import Any, Iterable, Optional

MAX_A_DAY = 20
# Errors that are the network's or the device's, not Dannify's.
_NOT_OURS = re.compile(
    r'ConnectionError|ConnectTimeout|ReadTimeout|Timeout|URLError|gaierror|RemoteDisconnected|'
    r'SSLEOFError|SSLError|ConnectionReset|ConnectionAborted|BrokenPipe|IncompleteRead|ProtocolError|'
    r'NewConnectionError|MaxRetryError|NameResolution|No address associated|Temporary failure in name resolution|'
    r'Network is unreachable|No route to host|ENOSPC|No space left on device|CancelledError'
)
_PATHS = re.compile(r'(?:[A-Za-z]:\\|/(?:home|Users|data|storage|sdcard|mnt|media|tmp|var|private)/)[^\s\'":,)]*')
_URLS = re.compile(r'https?://[^\s\'")]+')
_EMAILS = re.compile(r'[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,}')
_NUMBERS = re.compile(r'(?<![A-Za-z_])\d[\d.:,_-]*')
_HEX = re.compile(r'\b[0-9a-fA-F]{8,}\b')
_QUOTED = re.compile(r"'[^']{0,200}'|\"[^\"]{0,200}\"")
# A file by its name (Artist/Album/Song.m4a, "Song - Artist.dnf").
_FILES = re.compile(r'[^\s\'"<>|:]*[/\\][^\s\'"<>|:]*|\S+\.(?:mp3|m4a|opus|ogg|flac|wav|webm|mp4|dnf|lrc|jpe?g|png|webp|gif|json|txt)\b', re.I)
# An 11-letter id as YouTube makes them (dQw4w9WgXcQ): mixed case, or a
# figure, a dash or an underscore in it; plain words are kept.
_IDS = re.compile(r'(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{11}(?![A-Za-z0-9_-])')

_lock = threading.Lock()
_told: set[str] = set()
_day = {'date': '', 'count': 0}
_off = {'off': False}


def tidy(message: str) -> str:
    """*message* with what could name a person or a song taken out, and what
    differs between two copies of the same error (numbers, ids) made one."""

    from . import report

    text = report.scrub(str(message or ''))
    text = _URLS.sub('<url>', text)
    text = _PATHS.sub('<path>', text)
    text = _EMAILS.sub('<email>', text)
    text = _QUOTED.sub("'…'", text)
    text = _FILES.sub('<file>', text)
    text = _IDS.sub(lambda m: '<id>' if _looks_like_id(m.group(0)) else m.group(0), text)
    text = _HEX.sub('<id>', text)
    text = _NUMBERS.sub('#', text)
    return re.sub(r'\s+', ' ', text).strip()[:200]


def _looks_like_id(word: str) -> bool:
    return bool(re.search(r'[0-9_-]', word)) or (word.lower() != word and word.upper() != word and not word.istitle())


def signature(kind: str, message: str, where: str) -> str:
    return hashlib.sha256(f'{kind}\0{tidy(message)}\0{where}'.encode('utf-8')).hexdigest()[:16]


def set_off(off: bool) -> None:
    _off['off'] = bool(off)


def note(kind: str, message: str, where: str = '') -> bool:
    """Tell the owner about this error, once a run. True when it went on
    the line."""

    if _off['off'] or not message or _NOT_OURS.search(str(message)):
        return False
    where = re.sub(r'[^A-Za-z0-9_.:/<>#-]', '', str(where or ''))[:120]
    sig = signature(kind, message, where)
    today = time.strftime('%Y-%m-%d')
    with _lock:
        if sig in _told:
            return False
        if _day['date'] != today:
            _day.update(date=today, count=0)
        if _day['count'] >= MAX_A_DAY:
            return False
        _told.add(sig)
        _day['count'] += 1
    from . import hub

    hub.say({'t': 'fault', 'k': kind[:8], 'sig': sig, 'msg': tidy(message), 'at': where})
    return True


def where_in(frames: Iterable[Any]) -> str:
    """Where in Dannify's own code it happened: the innermost frame of ours,
    as module:function (no line numbers, which change every release)."""

    ours = ''
    for frame in frames:
        filename = str(getattr(frame, 'filename', '') or '')
        name = Path(filename).stem
        if 'dannify' in filename.replace('\\', '/').split('/') or name == 'main':
            ours = f'{name}:{getattr(frame, "name", "")}'
    return ours


def _sink(message: Any) -> None:
    record = message.record
    if record['extra'].get('component') == 'window':
        return  # the window's own: told as such (routes/system.py)
    exc = record.get('exception')
    try:
        if exc is not None and exc.type is not None:
            import traceback

            frames = traceback.extract_tb(exc.traceback) if exc.traceback is not None else []
            note('py', f'{exc.type.__name__}: {exc.value}', where_in(frames) or f'{record["name"]}:{record["function"]}')
        else:
            # A line written as an error says what it is in its own words,
            # which may name a song or a file: only where it was is told.
            note('py', 'Logged error', f'{record["name"]}:{record["function"]}')
    except Exception:
        pass  # telling about an error must never make another


def install(data_dir: Optional[Path] = None) -> None:
    """Errors logged from now on are told (once), unless turned off."""

    from loguru import logger

    if _off.get('installed'):
        return
    _off['installed'] = True
    logger.add(_sink, level='ERROR', format='{message}', catch=True)

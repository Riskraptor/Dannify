"""The owner's hand on every copy: stop everything, switch parts off, and
say where updates come from.

All of it is said in the signed live file (live.py: ``config/live.json``,
signed with the release key and never rolled back), so only whoever holds
that key can say any of it. Nothing a user changes on their own machine
does: an edited file fails its signature, an older signed one is below the
newest version remembered, and a deleted one leaves a pause in force (see
live.init).

* ``pause``: everything stops. ``{"id": "security-1", "text": {"en": ...}}``,
  and, all optional, ``"until"`` (a time it ends by itself), ``"from"`` (a
  time it starts: until then the window is told it is coming, ``upcoming``),
  ``"platforms"`` (``["android"]``) and ``"versions"``
  (``{"from": "4.16.0", "to": "4.16.2"}``, both ends included). The server
  refuses everything but the few things the window needs to say so and to
  update (``PAUSE_OPEN``), downloads stop where they are, and the window
  shows the owner's words and nothing else, with the update button when
  there is an update: send a pause with an ``emergency`` fix and paused
  copies take the fix and come back.
* ``welcome``: ``{"id", "text": {"en": ...}}``, the owner's words when a
  pause is over, celebrated once per id by the window (never while paused,
  nor before a pause set for later).
* ``off``: parts switched off, ``{"downloads": {"text": {"en": ...}}}``, each
  with the same optional ``until``, ``platforms`` and ``versions``. Names are
  the keys of ``FEATURES``; the server refuses that part's requests and the
  window says it is switched off.
* ``updates``: ``{"repo": "owner/name", "page": "https://..."}``: where updates
  come from, and the page people are sent to for them. The live file is
  fetched from there too, and from the original repository as well, so a
  move can always be undone from the original.
* ``sources``: more addresses the live file is fetched from (https only; the
  signature is what is believed, not the address).
* ``rooms``: ``{"servers": ["wss://..."]}``: the relays listening rooms go
  through (rooms/server.py), in place of the one built in.
* ``lease``: ``{"days": 30}``. A copy that has not had a good answer for that
  long stops, as for a pause, until it connects once: an offline copy cannot
  hide from a pause, a switch or a required update for longer than that.
  Unset, it is DEFAULT_LEASE_DAYS; ``{"days": 0}`` turns it off. How long it
  has been is not this machine's clock alone (live.lease_age): the time the
  answering server gave, the latest the clock ever showed and the time the
  app has run since all count, so a clock stopped or turned back gains
  nothing, and a clock behind where it has been stops the copy until it is
  put right. ``"fresh": true`` also has only a file signed within the lease
  count as an answer (live._fresh_enough).

Copies from 4.16.0 on obey all of this; older ones only read ``required``,
which sends them to a version that does.

The limits, said plainly: this binds the copies the owner signs. Dannify's
source is public, and someone who builds their own copy can take any of it
out. What must never be got round (paid features, one day) has to be
served by a server that checks (see docs/CONTROL.md).
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from typing import Any, Callable, Optional

from loguru import logger

from . import live

# Each part that can be switched off, by the addresses that do it. The
# server checks a request's path against these.
FEATURES: dict[str, tuple[str, ...]] = {
    # Songs played from YouTube (saved music still plays).
    'streaming': ('/api/stream',),
    'downloads': ('/api/download/',),
    # Search, Home, artists, albums and playlists from the internet.
    'browse': (
        '/api/explore/', '/api/home', '/api/songs/search', '/api/radio', '/api/artists-online/',
    ),
    'lyrics': ('/api/lyrics',),
    'lyrics_search': ('/api/lyrics/search', '/api/lyrics/choose'),
    'lyrics_publish': ('/api/lyrics/publish',),
    # The YouTube Music account: signing in, and everything done with it.
    # Signing out always works.
    # The songs liked in Dannify itself (/api/likes) are the app's own and
    # stay, as does your Dannify profile (/api/profile).
    'account': (
        '/api/liked', '/api/account/following', '/api/account/follow', '/api/account/history',
        '/api/account/playlist/', '/api/rate', '/api/account/channel',
    ),
    # Spotify and YouTube links opened in Dannify.
    'links': ('/api/links/', '/api/preview', '/api/resolve'),
    'share': ('/api/share/',),
    'reports': ('/api/support/report/send',),
    'listenbrainz': ('/api/listenbrainz',),
    'updates': ('/api/update/download',),
    # Listening together: the window asks here where the relay is first.
    'rooms': ('/api/rooms',),
    # Your devices: adding one is refused; the window hides the button and
    # answers another device's commands 'off' (so it still sends, and can
    # still leave).
    'devices': ('/api/devices/pair/',),
    # Name that song (recognize.py): it asks a lookup that is not an offered
    # service and may change or close. Off, the window hides its button.
    'recognize': ('/api/recognize',),
    # The extra lyrics sources (lyrics_more.py): lrc.red's Apple Music
    # lyrics, KuGou and QQ Music. None of them is an offered service. They
    # have no address of their own (they are asked inside a lyrics lookup,
    # which leaves out any switched off: lyrics.extra_sources), so nothing is
    # refused; the lyrics come from LRCLIB and YouTube Music alone.
    # lyrics_more is all three at once.
    'lyrics_more': (),
    'lyrics_lrcred': (),
    'lyrics_kugou': (),
    'lyrics_qq': (),
}

# The relay listening rooms go through (rooms/server.py, on Render's free
# plan), unless the live file names others: as the live file has said since
# its version 27 (2026-12-18), when the first relay ran out of free hours.
ROOM_SERVERS = ('wss://dannify-relay-2.onrender.com/ws', 'wss://dannify-relay.onrender.com/ws')
_ROOM_SERVER = re.compile(r'^wss://[A-Za-z0-9.-]+(:\d+)?/\S*$')

# While paused: what the window needs to say so, and to update.
PAUSE_OPEN = (
    '/api/live', '/api/version', '/api/health', '/api/net', '/api/client-error',
    '/api/update/', '/api/check_update',
)
# The library's files are the app's data, not its interface.
DATA_PREFIXES = ('/api/', '/downloads/', '/opened/', '/cover', '/list', '/delete')

_REPO = re.compile(r'^[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}$')
_PAGE = re.compile(r'^https://[A-Za-z0-9.-]+(:\d+)?(/\S*)?$')
# A clock more than this far behind the newest file's signing time has been
# set back.
CLOCK_SLACK = 24 * 3600
# The lease when the live file does not set one.
DEFAULT_LEASE_DAYS = 30
# A new copy that has never had an answer: this long to connect the first time.
FIRST_DAYS = 3

_version = '0.0.0'
_platform = ''
# This copy's random id (hub.install_id): what a switch for some copies only
# (``devices``, ``percent``) is decided by.
_install = ''
# The owner's limits (``limits`` in the control file), and what holds without.
DEFAULT_LIMITS = {
    'edit_window': 60,  # seconds a chat message can be edited or unsent
    'idle_remind': 600,  # seconds of paused music before a room is reminded
    'idle_end': 1800,  # and before its music session ends
    'image_max': 1_500_000,  # bytes a picture sent to a room may be, after it is made smaller
    'file_max': 8_000_000,  # bytes a document sent to a room may be
}
_data_dir: Optional[Path] = None
_halt: list[Callable[[str], None]] = []
_told: list[Callable[[dict[str, Any]], None]] = []
_was: dict[str, Any] = {'stopped': False, 'downloads_off': False, 'repo': None}


class SwitchedOff(Exception):
    """Refused: *feature* is switched off, or everything is paused."""

    def __init__(self, feature: str, text: Optional[dict[str, str]] = None):
        # What the shells pass on to the window as the reason.
        super().__init__('switched_off')
        self.feature = feature
        self.text = text or {}


def init(version: str, data_dir: Optional[Path] = None, platform: Optional[str] = None) -> None:
    """This copy's version and platform, which a pause or a switch can name."""

    global _version, _platform, _data_dir, _install
    from . import hub, osenv

    _version = str(version or '0.0.0')
    _platform = platform or osenv.PLATFORM
    _data_dir = Path(data_dir) if data_dir else None
    _install = hub.install_id(_data_dir) if _data_dir else ''
    live.on_change(lambda _found: _changed())
    live.on_tick(_changed)


def on_halt(listener: Callable[[str], None]) -> None:
    """Call *listener* with a reason when downloads must stop now."""

    _halt.append(listener)


def _text(value: Any) -> dict[str, str]:
    if isinstance(value, str):
        return {'en': value[:500]}
    if isinstance(value, dict):
        return {str(k)[:8]: str(v)[:500] for k, v in value.items() if isinstance(v, str)}
    return {}


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _bucket(key: str) -> int:
    """0-99, the same for this copy and *key* every time: a switch for 30 %
    of copies is for the same copies at every look."""

    return int(hashlib.sha256(f'{_install}\0{key}'.encode('utf-8')).hexdigest()[:8], 16) % 100


def _applies(entry: Any, now: float, later: bool = False, key: str = '') -> bool:
    """Whether a pause or a switch is for this copy, now. With *later*, a
    start still to come does not count against it. *key* names the switch,
    for a share of copies (``percent``)."""

    from . import updates

    if entry is True:
        return True
    if not isinstance(entry, dict):
        return False
    until = entry.get('until')
    if _number(until) and until <= now:
        return False
    # Not yet: a pause or a switch set for later (from 4.18).
    start = entry.get('from')
    if _number(start) and start > now and not later:
        return False
    platforms = entry.get('platforms')
    if isinstance(platforms, list) and _platform not in {str(p).strip().lower() for p in platforms}:
        return False
    versions = entry.get('versions')
    if isinstance(versions, dict):
        low = str(versions.get('from') or '').strip().lstrip('vV')
        high = str(versions.get('to') or '').strip().lstrip('vV')
        if low and updates.is_newer(low, _version):
            return False
        if high and updates.is_newer(_version, high):
            return False
    # Some copies only, from 5.0: by their ids, or a steady share of them.
    devices = entry.get('devices')
    if isinstance(devices, list) and _install not in {str(d) for d in devices[:1000]}:
        return False
    percent = entry.get('percent')
    if _number(percent) and percent < 100 and _bucket(key or str(entry.get('id') or '')) >= percent:
        return False
    return True


def _lease(found: dict[str, Any], now: float) -> Optional[dict[str, Any]]:
    """A pause of its own when the lease has run out, or the clock was set
    back past the newest file."""

    lease = found.get('lease')
    if not isinstance(lease, dict):
        # Built in: a copy that keeps nothing (tests, a copy with no data
        # folder) has nothing to count from.
        if not live.keeps_memory():
            return None
        lease = {'days': DEFAULT_LEASE_DAYS}
    days = lease.get('days')
    if not isinstance(days, (int, float)) or isinstance(days, bool) or days <= 0:
        return None
    heard = live.last_heard()
    signed = found.get('signed_at')
    stop = {'id': 'lease', 'text': _text(lease.get('text')), 'days': days}
    if live.clock_back(now, CLOCK_SLACK) or (heard and now < heard - CLOCK_SLACK) or (
        isinstance(signed, (int, float)) and not isinstance(signed, bool) and now < signed - CLOCK_SLACK
    ):
        return {**stop, 'clock': True}
    if not heard:
        first = live.first_run()
        if first and now - first <= min(days, FIRST_DAYS) * 86400:
            return None
        return stop
    if live.lease_age(now) > days * 86400:
        return stop
    return None


def paused(now: Optional[float] = None) -> Optional[dict[str, Any]]:
    """The pause this copy is under, or None."""

    now = time.time() if now is None else now
    found = live.current()
    entry = found.get('pause')
    if _applies(entry, now):
        entry = entry if isinstance(entry, dict) else {}
        out = {'id': str(entry.get('id') or 'paused')[:40], 'text': _text(entry.get('text'))}
        # When it ends by itself, and when it began, for the window to count.
        for name in ('until', 'from'):
            if _number(entry.get(name)):
                out[name] = entry[name]
        return out
    return _lease(found, now)


def upcoming(now: Optional[float] = None) -> Optional[dict[str, Any]]:
    """A pause set for later that will be for this copy: ``{"id", "text",
    "from", "until"?}``, so the window can say when it starts and begin it
    on time by itself. None when there is none, or it has begun."""

    now = time.time() if now is None else now
    entry = live.current().get('pause')
    if not isinstance(entry, dict) or not _number(entry.get('from')) or entry['from'] <= now:
        return None
    if not _applies(entry, now, later=True):
        return None
    until = entry.get('until')
    if _number(until) and until <= entry['from']:
        return None
    out = {'id': str(entry.get('id') or 'paused')[:40], 'text': _text(entry.get('text')), 'from': entry['from']}
    if _number(until):
        out['until'] = until
    return out


def welcome(now: Optional[float] = None) -> Optional[dict[str, Any]]:
    """The owner's "we are back" words, said with the resume, while not
    paused: ``{"id", "text": {lang: words}}``, celebrated once per id by
    the window. Optional ``until`` and ``from`` as for a pause."""

    now = time.time() if now is None else now
    entry = live.current().get('welcome')
    if not isinstance(entry, dict) or not entry.get('id') or paused(now) is not None:
        return None
    # Sent with a pause set for later: it is for after that pause, not before.
    if upcoming(now) is not None:
        return None
    if not _applies(entry, now):
        return None
    return {'id': str(entry.get('id'))[:60], 'text': _text(entry.get('text'))}


def switched_off(now: Optional[float] = None) -> dict[str, dict[str, Any]]:
    """The parts switched off for this copy, each with its words."""

    now = time.time() if now is None else now
    entries = live.current().get('off')
    if isinstance(entries, list):
        entries = {name: True for name in entries if isinstance(name, str)}
    if not isinstance(entries, dict):
        return {}
    out = {}
    for name, entry in entries.items():
        if name in FEATURES and _applies(entry, now, key=name):
            out[name] = {'text': _text(entry.get('text')) if isinstance(entry, dict) else {}}
    return out


def allows(feature: str) -> bool:
    return not paused() and feature not in switched_off()


def require(feature: str) -> None:
    """Raise SwitchedOff unless *feature* may be used now."""

    stop = paused()
    if stop:
        raise SwitchedOff('pause', stop.get('text'))
    off = switched_off().get(feature)
    if off is not None:
        raise SwitchedOff(feature, off.get('text'))


def blocked(path: str, method: str = 'GET') -> Optional[tuple[int, dict[str, Any]]]:
    """What the server answers instead, when *path* may not be used now:
    (status, body), or None to let it through."""

    if not path.startswith(DATA_PREFIXES):
        return None  # the interface itself
    stop = paused()
    if stop and not (path.startswith(PAUSE_OPEN) or (path == '/api/settings' and method == 'GET')):
        return 503, {'detail': 'paused', 'pause': stop}
    off = switched_off()
    for name, entry in off.items():
        if path.startswith(FEATURES[name]):
            return 403, {'detail': 'switched_off', 'feature': name, 'text': entry['text']}
    return None


def update_repo() -> Optional[str]:
    """Where updates come from now, when the live file has moved them."""

    found = live.current().get('updates')
    repo = found.get('repo') if isinstance(found, dict) else None
    if isinstance(repo, str) and _REPO.match(repo.strip('/ ')):
        return repo.strip('/ ')
    return None


def update_page() -> Optional[str]:
    found = live.current().get('updates')
    page = found.get('page') if isinstance(found, dict) else None
    return page if isinstance(page, str) and _PAGE.match(page) else None


def room_servers() -> list[str]:
    """Where listening rooms connect: the live file's relays, or the one
    built in. A copy run from source may be pointed at one on this machine
    with DANNIFY_ROOMS_URL, for trying it."""

    import os
    import sys

    local = os.getenv('DANNIFY_ROOMS_URL', '').strip()
    if local and not getattr(sys, 'frozen', False) and re.match(r'^wss?://(127\.0\.0\.1|localhost)(:\d+)?/', local):
        return [local]
    found = live.current().get('rooms')
    servers = found.get('servers') if isinstance(found, dict) else None
    named = [s for s in servers[:5] if isinstance(s, str) and _ROOM_SERVER.match(s)] if isinstance(servers, list) else []
    return named or list(ROOM_SERVERS)


def status(now: Optional[float] = None) -> dict[str, Any]:
    """For the window: the pause it is under, one set for later, the parts
    switched off and the owner's welcome back."""

    now = time.time() if now is None else now
    return {
        'pause': paused(now), 'upcoming': upcoming(now), 'off': switched_off(now), 'welcome': welcome(now),
        'limits': limits(),
    }


def limits() -> dict[str, int]:
    """The owner's limits, each from the control file when it is sensible,
    else as built in (DEFAULT_LIMITS)."""

    found = live.current().get('limits')
    out = dict(DEFAULT_LIMITS)
    if isinstance(found, dict):
        for name in out:
            value = found.get(name)
            if _number(value) and 0 < value <= 50_000_000:
                out[name] = int(value)
    return out


def on_status(listener: Callable[[dict[str, Any]], None]) -> None:
    """Call *listener* with status() whenever it changes, so the window is
    told at once instead of on its next ask (routes/updates.py)."""

    _told.append(listener)


def _tell() -> None:
    try:
        now = status()
        key = json.dumps(now, sort_keys=True, default=str)
    except Exception:
        logger.opt(exception=True).debug('owner status not read')
        return
    if key == _was.get('told'):
        return
    _was['told'] = key
    for listener in list(_told):
        try:
            listener(now)
        except Exception:
            logger.opt(exception=True).debug('the window was not told of the owner status')


def _changed() -> None:
    """After every look and every new file: stop what has to stop now, tell
    the window, and follow a move of the update source."""

    _tell()
    stop = paused()
    downloads_off = 'downloads' in switched_off()
    if (stop and not _was['stopped']) or (downloads_off and not _was['downloads_off']):
        reason = 'paused' if stop else 'switched_off'
        logger.warning('downloads stopped by the owner ({})', reason)
        for listener in list(_halt):
            try:
                listener(reason)
            except Exception:
                logger.opt(exception=True).debug('downloads could not be stopped')
    _was['stopped'], _was['downloads_off'] = bool(stop), downloads_off

    repo = update_repo()
    if repo != _was['repo']:
        _was['repo'] = repo
        from . import updates

        # The last check was against the old place.
        updates._cache.update({'at': 0.0, 'result': None, 'tried': 0.0})
        _tell_android(repo)


def _tell_android(repo: Optional[str]) -> None:
    """The phone's twice-a-day update look runs without the backend
    (android/.../UpdateCheck.kt): it reads where to look from here."""

    if _platform != 'android' or _data_dir is None:
        return
    path = _data_dir / 'update-source.txt'
    try:
        if repo:
            path.write_text(repo, encoding='utf-8')
        else:
            path.unlink(missing_ok=True)
    except OSError:
        logger.opt(exception=True).debug('update source not passed on')

"""Fixes that reach every copy without a new version.

A signed file on the repository's main branch, ``config/live.json``, read at
start and every few hours after, kept for when there is no connection, and
believed only when its signature is the release key's (``updates.PUBLIC_KEY``)
and it is no older than the one kept: neither a changed file nor an old one
put back can tell a copy anything.

What it can say:

* ``clients``: the identities YouTube is asked with (see innertube.py). When
  YouTube changes what it accepts, songs stop playing everywhere at once; this
  puts it right everywhere at once, with no update to install.
* ``emergency``: a fix build every copy in a range should take now, said as
  ``{"version": "4.15.0.1", "from": "4.15.0", "notes": {"en": "...", ...}}``.
  A copy between ``from`` and ``version`` shows it as an important fix and
  fetches it, instead of waiting for its next check.
* ``notice``: a line for everyone (``{"id", "text": {"en": ...}, "until"}``),
  shown once per id, for something people should know (a service down).
* ``required``: the oldest version anyone may still use, said as
  ``{"version": "4.16.0", "platforms": ["windows", "android"], "notes": {...}}``
  (``platforms`` is optional: every platform when left out). A copy older
  than it shows nothing but "update to keep using Dannify", with the button
  that updates it, until it has. Kept on disk like the rest, so it holds
  offline too. Only copies from 4.16.0 on read it.

The owner's switches are in the same file and read by control.py: ``pause``
(everything stops), ``off`` (parts switched off), ``updates`` (where updates
come from), ``sources`` (more places to fetch this file from) and ``lease``.

Nothing else in the file is read. Changed with ``packaging/live_details.py``.

The owner's site (the control service) has a key of its own, the control
key, that signs a second file (``live-control``, on the repository's
``control`` branch): it can pause, switch parts off, say a notice, require a
version, send an emergency fix and set the lease (CONTROL_FIELDS), and
nothing else. It cannot move where updates, this file or listening rooms
come from: only the release key can, so a control key that leaked could
stop copies but never send them anything. The release-key file can name
the control keys believed (``control_keys``), to replace or revoke one with
no update; unnamed, the key built in (CONTROL_KEYS) is. Of the two files,
the newer says what CONTROL_FIELDS are; the rest is always the release
file's.

How fast it arrives: at start, every quarter of an hour while the app runs,
and when the window asks (it comes back to the screen, or someone presses
"Check again"), through the cache GitHub puts in front of the file (five
minutes). Asked with the last answer's ETag, so an unchanged file costs a
few bytes. The newest version ever taken is remembered beside the file
(``live.seen.json``): an older signed file put back is refused even with the
kept one deleted, and a pause in force stays in force until a newer file
says otherwise.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Optional

from loguru import logger

NAME = 'live.json'
SEEN = 'live.seen.json'
KIND = 'live'
FIELDS = (
    'clients', 'emergency', 'notice', 'required',
    'pause', 'off', 'updates', 'sources', 'lease', 'signed_at', 'rooms', 'welcome', 'limits',
)
# The whole look (every source, both files): every quarter of an hour while
# the app runs, and on demand.
EVERY = 15 * 60
# Between those, the quick look (quick_look): which commit the repository's
# main and control branches are on, asked of git itself, which no cache
# stands in front of (68 bytes), every QUICK seconds while the window is on
# screen and every QUICK_AWAY otherwise. A new commit is fetched by its hash,
# an address no cache has seen: a change reaches an open copy in under a
# minute, where the raw files' five-minute cache and the quarter-hour look
# made it up to twenty.
QUICK = 30
QUICK_AWAY = 120
# The window counts as on screen this long after it last asked (/api/live).
SEEN_FOR = 180
# While the line to the hub is open (hub.py), the owner's files arrive the
# moment they are published, and quick looks are only a backup: this often.
QUICK_LINKED = 300


def _quick_gap() -> float:
    from . import hub

    if hub.connected():
        return QUICK_LINKED
    return QUICK if time.time() - _window_seen < SEEN_FOR else QUICK_AWAY
# Where the files are served from first (from 4.18): a static site on a CDN,
# built from a private repository, with v.json saying which version of each
# it serves. The public repository's copies are read after it while they
# are there.
LIVE_SITE = 'https://dannify-live.onrender.com'
# Asked for by the window (it came back to the screen, "Check again"): at
# most this often.
SOON_GAP = 60
MAX_BYTES = 256 * 1024
# A clock this close to the time an answering server gives is right.
AGREE = 600
MAX_SOURCES = 5
_HTTPS = re.compile(r'^https://[A-Za-z0-9.-]+(:\d+)?/\S*$')

CONTROL_KIND = 'live-control'
CONTROL_NAME = 'live.control.json'
# What a file signed with a control key may say.
CONTROL_FIELDS = ('pause', 'off', 'notice', 'required', 'emergency', 'lease', 'signed_at', 'welcome', 'limits')
# The owner's site's key (its private half is on the owner's machine and
# the site, never here).
CONTROL_KEYS = ('3d0f4ce4de7717a2a76a344514245139b11326b9b9f8bd648472a4bc2d74753f',)
_HEX_KEY = re.compile(r'^[0-9a-f]{64}$')

_lock = threading.Lock()
_live: dict[str, Any] = {}
# The release-key file and the control-key file taken; _live is the two
# together (_effective).
_base: dict[str, Any] = {}
_ctl: dict[str, Any] = {}
_dir: Optional[Path] = None
_listeners: list[Callable[[dict[str, Any]], None]] = []
# After every look, changed or not: control.py checks what depends on the
# clock (a pause's end, the lease).
_tick_listeners: list[Callable[[], None]] = []
# The newest version taken, when a good answer last came, and the pause it
# carried: kept apart from the file, so deleting the file undoes neither.
# And what the lease (control.py) needs to know how long it has really been
# since that answer, whatever the clock is made to say:
# - server: the time the answering server gave (its Date), not this clock's;
# - high: the latest time this clock has ever shown;
# - ran: seconds this copy has run since that answer, counted by a clock
#   that only goes forward. A frozen or turned-back clock changes none.
# - first: when this copy first ran, for a new one's first connection.
_seen: dict[str, Any] = {'version': 0, 'heard': 0.0, 'pause': None, 'server': 0.0, 'high': 0.0, 'ran': 0.0, 'first': 0.0, 'base': 0, 'ctl': 0}
_last_mono: Optional[float] = None
# The Date the last answer came with.
_answer_date = 0.0
# Per address: the ETag of its last good answer and the version it held.
_etags: dict[str, tuple[str, int]] = {}
_refreshing = threading.Lock()
_last_try = 0.0


def accept(
    raw: bytes, signature: str, public_hex: str, newer_than: int = 0, control_keys: Optional[tuple[str, ...]] = None,
) -> Optional[dict[str, Any]]:
    """What *raw* says, if *signature* is the release key's over it and its
    version is not older than *newer_than*; else None. With *control_keys*,
    a file signed by one of them as a control file instead: only what such a
    file may say (CONTROL_FIELDS), marked ``'_by': 'control'``."""

    from . import signing

    try:
        data = json.loads(raw.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    version = data.get('version')
    if not isinstance(version, int) or isinstance(version, bool) or version < max(1, newer_than):
        return None
    digest = hashlib.sha256(raw).hexdigest()
    if control_keys is not None:
        key = next((k for k in control_keys if signing.verify_release(k, CONTROL_KIND, str(version), digest, signature)), None)
        if key is None:
            return None
        out = {k: data[k] for k in CONTROL_FIELDS if k in data}
        out['version'] = version
        out['_by'] = 'control'
        # Which key said it: a release file that stops believing that key
        # ends what it said at once (_take).
        out['_key'] = key
        return out
    if not signing.verify_release(public_hex, KIND, str(version), digest, signature):
        return None
    out = {k: data[k] for k in FIELDS if k in data}
    if isinstance(data.get('control_keys'), list):
        out['control_keys'] = [k for k in data['control_keys'][:4] if isinstance(k, str) and _HEX_KEY.match(k)]
    out['version'] = version
    return out


def control_keys() -> tuple[str, ...]:
    """The control keys believed: the ones the release file names (none, to
    revoke them all), else the one built in."""

    with _lock:
        return _believed()


def _believed() -> tuple[str, ...]:
    """control_keys(), with _lock held."""

    named = _base.get('control_keys')
    return tuple(named) if isinstance(named, list) else CONTROL_KEYS


def _effective() -> dict[str, Any]:
    """The release file, with the control file's say on CONTROL_FIELDS when
    it is the newer. Called with _lock held."""

    if not _ctl or int(_ctl.get('version') or 0) <= int(_base.get('version') or 0):
        return dict(_base)
    out = {k: v for k, v in _base.items() if k not in CONTROL_FIELDS}
    out.update({k: v for k, v in _ctl.items() if k in CONTROL_FIELDS})
    out['version'] = int(_ctl['version'])
    out['_by'] = 'control'
    return out


def _files(control: bool = False) -> tuple[Optional[Path], Optional[Path]]:
    if _dir is None:
        return None, None
    from . import signing

    path = _dir / (CONTROL_NAME if control else NAME)
    return path, path.with_name(path.name + signing.SIGNATURE_SUFFIX)


def _read_seen() -> None:
    _seen.update({'version': 0, 'heard': 0.0, 'pause': None, 'server': 0.0, 'high': 0.0, 'ran': 0.0, 'first': 0.0, 'base': 0, 'ctl': 0})
    if _dir is None:
        return
    try:
        data = json.loads((_dir / SEEN).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        # None kept. A copy that has been used before (its data is here) is
        # not a new one: deleting this file is not a fresh start, and it has
        # to connect again. Only a copy that has never run gets its first
        # days to connect in.
        if not _used_before():
            _seen['first'] = time.time()
        return
    if not isinstance(data, dict):
        return
    for name in ('server', 'high', 'ran', 'first'):
        value = data.get(name)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0:
            _seen[name] = float(value)
    # The newest of each file taken; before there were two, all was the
    # release file's.
    for name, fallback in (('base', _seen['version']), ('ctl', 0)):
        value = data.get(name)
        _seen[name] = value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else fallback
    version = data.get('version')
    if isinstance(version, int) and not isinstance(version, bool) and version > 0:
        _seen['version'] = version
    heard = data.get('heard')
    if isinstance(heard, (int, float)) and not isinstance(heard, bool):
        _seen['heard'] = float(heard)
    if isinstance(data.get('pause'), dict):
        _seen['pause'] = data['pause']


# Files in the data folder older than this belong to a copy that ran before.
_NEW_FOR = 600


def _used_before() -> bool:
    """Whether this data folder was used before this run: something in it,
    besides the live files, older than a few minutes. (A new copy makes its
    first files at start, a moment before this is asked.)"""

    if _dir is None:
        return False
    cutoff = time.time() - _NEW_FOR
    try:
        for child in _dir.iterdir():
            if child.name in (NAME, NAME + '.dsig', SEEN):
                continue
            info = child.stat()
            if min(info.st_mtime, info.st_ctime) < cutoff:
                return True
    except OSError:
        return False
    return False


def _write_seen() -> None:
    if _dir is None:
        return
    with _lock:
        text = json.dumps(_seen)
    try:
        (_dir / SEEN).write_text(text, encoding='utf-8')
    except OSError:
        logger.opt(exception=True).debug('live high-water mark not kept')


def _take(found: dict[str, Any]) -> None:
    with _lock:
        if found.get('_by') == 'control':
            _ctl.clear()
            _ctl.update(found)
            _seen['ctl'] = max(int(_seen.get('ctl') or 0), int(found.get('version') or 0))
        else:
            _base.clear()
            _base.update(found)
            _seen['base'] = max(int(_seen.get('base') or 0), int(found.get('version') or 0))
        # The owner's site's file, signed with a key the release file no
        # longer believes (it leaked, and was revoked): what it said ends
        # now, not at the next start. Its versions go with it, so a file
        # signed with the new key is taken whatever the old one claimed.
        revoked = bool(_ctl) and _ctl.get('_key') not in _believed()
        if revoked:
            _ctl.clear()
            _seen['ctl'] = 0
        effective = _effective()
        _live.clear()
        _live.update(effective)
        if revoked or int(effective.get('version') or 0) >= _seen['version']:
            _seen['version'] = int(effective.get('version') or 0)
            _seen['pause'] = effective.get('pause') if isinstance(effective.get('pause'), dict) else None
        found = dict(effective)
    _write_seen()
    for listener in list(_listeners):
        try:
            listener(dict(found))
        except Exception:
            logger.opt(exception=True).debug('a live fix could not be applied')


def _heard(server: float = 0.0) -> None:
    """A good answer came, new or not: the lease starts again from now, and
    from the answering server's own time when it gave one."""

    now = time.time()
    with _lock:
        _seen['heard'] = now
        _seen['server'] = float(server or 0)
        _seen['ran'] = 0.0
        if server and abs(now - float(server)) <= AGREE:
            # This clock and the answering server agree, so it is right now:
            # a later time it showed once was the clock set ahead and put
            # back. Held to, it stopped the copy as a clock turned back,
            # until that day came round.
            _seen['high'] = max(now, float(server))
        else:
            _seen['high'] = max(float(_seen['high'] or 0), now, float(server or 0))
    _write_seen()


def note_running() -> None:
    """While the app runs: the time it has run since the last answer, and
    the latest time its clock has shown."""

    global _last_mono
    mono = time.monotonic()
    with _lock:
        if _last_mono is not None:
            # A machine asleep in between is not running time; a long gap
            # counts as one look's worth at most.
            _seen['ran'] = float(_seen['ran'] or 0) + max(0.0, min(mono - _last_mono, 2 * EVERY))
        _seen['high'] = max(float(_seen['high'] or 0), time.time())
    _last_mono = mono
    _write_seen()


def lease_age(now: float) -> Optional[float]:
    """How long it has surely been since the last good answer, in seconds:
    by this clock, by the latest it ever showed, and by the time run since;
    whichever is longest. None for a copy that has never had one (a new copy
    counts from its first run instead, see first_run)."""

    with _lock:
        heard = float(_seen['heard'] or 0)
        if not heard:
            return None
        return max(now - heard, float(_seen['high'] or 0) - heard, float(_seen['ran'] or 0))


def first_run() -> float:
    """When a copy that has never had an answer first ran (0 for one that is
    not new)."""

    with _lock:
        return float(_seen['first'] or 0)


def clock_back(now: float, slack: float) -> bool:
    """Whether this clock is behind where it has been: before the latest it
    ever showed, or before the time the last answering server gave."""

    with _lock:
        high = float(_seen['high'] or 0)
        server = float(_seen['server'] or 0)
    return (high and now < high - slack) or (server and now < server - slack)


def init(data_dir: Path) -> None:
    """Where the kept file is; what it says is taken at once, checked again."""

    global _dir
    _dir = Path(data_dir)
    _etags.clear()
    _read_seen()
    from . import updates

    with _lock:
        _base.clear()
        _ctl.clear()
    path, sig = _files()
    try:
        raw, signature = path.read_bytes(), sig.read_text(encoding='utf-8')
    except (OSError, AttributeError):
        raw, signature = b'', ''
    found = (
        accept(raw, signature, updates.PUBLIC_KEY, newer_than=int(_seen.get('base') or _seen['version']))
        if raw and updates.PUBLIC_KEY else None
    )
    if found:
        _take(found)
    cpath, csig = _files(control=True)
    try:
        craw, csignature = cpath.read_bytes(), csig.read_text(encoding='utf-8')
    except (OSError, AttributeError):
        craw, csignature = b'', ''
    cfound = accept(craw, csignature, '', newer_than=int(_seen.get('ctl') or 0), control_keys=control_keys()) if craw else None
    if cfound:
        _take(cfound)
    if found or cfound:
        return
    if raw:
        logger.debug('the kept live file is not believed')
    # The file gone or changed while a pause was in force: the pause holds
    # until a newer signed file is fetched. Deleting a file is not a way out.
    if _seen['pause']:
        with _lock:
            _live.clear()
            _live.update({'version': _seen['version'], 'pause': dict(_seen['pause']), 'held': True})
        logger.info('live file missing: the pause it carried is kept')


def on_change(listener: Callable[[dict[str, Any]], None]) -> None:
    """Call *listener* with what the file says now, and whenever it changes."""

    _listeners.append(listener)
    with _lock:
        now = dict(_live)
    if now:
        listener(now)


def current() -> dict[str, Any]:
    """What the file says now (a copy)."""

    with _lock:
        return dict(_live)


def keeps_memory() -> bool:
    """Whether this copy keeps what it has seen (it has a data folder)."""

    return _dir is not None


def last_heard() -> float:
    """When a good answer last came (0 for never)."""

    with _lock:
        return float(_seen['heard'] or 0)


def on_tick(listener: Callable[[], None]) -> None:
    """Call *listener* after every look, whether or not anything changed."""

    _tick_listeners.append(listener)


def sources() -> list[str]:
    """Where the file is fetched from, in order: the live site, the
    repository updates come from, the original one (so a move can be undone
    from there),
    the addresses the file itself names, and a CDN copy for networks that
    cannot reach GitHub's raw files. The signature is what is believed, not
    the address, so any of them will do."""

    from . import updates

    raw = 'https://raw.githubusercontent.com/{}/main/config/' + NAME
    out = [f'{LIVE_SITE}/{NAME}', raw.format(updates.repo()), raw.format(updates.DEFAULT_REPO)]
    with _lock:
        extra = _live.get('sources')
    if isinstance(extra, list):
        out += [u for u in extra[:MAX_SOURCES] if isinstance(u, str) and _HTTPS.match(u)]
    out.append(f'https://cdn.jsdelivr.net/gh/{updates.DEFAULT_REPO}@main/config/{NAME}')
    return list(dict.fromkeys(out))


def control_sources() -> list[str]:
    """Where the owner's site puts its control file: the live site, and the
    original repository's ``control`` branch while it is there."""

    from . import updates

    return [
        f'{LIVE_SITE}/control/{NAME}',
        f'https://raw.githubusercontent.com/{updates.DEFAULT_REPO}/control/config/{NAME}',
    ]


def _date_of(info: Any) -> float:
    try:
        from email.utils import parsedate_to_datetime

        return parsedate_to_datetime(str(info.get('Date'))).timestamp() if info is not None and info.get('Date') else 0.0
    except (TypeError, ValueError, IndexError, OverflowError):
        return 0.0


def _get(url: str, etag: str = '') -> tuple[bytes, str]:
    global _answer_date
    headers = {'User-Agent': 'Dannify', 'Cache-Control': 'no-cache'}
    if etag:
        headers['If-None-Match'] = etag
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            info = getattr(response, 'headers', None)
            tag = str(info.get('ETag') or '') if info is not None else ''
            _answer_date = _date_of(info) or _answer_date
            return response.read(MAX_BYTES), tag
    except urllib.error.HTTPError as exc:
        if exc.code == 304:
            _answer_date = _date_of(exc.headers) or _answer_date
        raise


def _ask(url: str, floor: int, control: bool = False) -> Optional[tuple[dict[str, Any], bytes, str]]:
    """The file at *url* if it is good and not older than *floor*: what it
    says, with its bytes and signature (both empty when it has not changed
    since it was last fetched from there)."""

    from . import signing, updates

    known = _etags.get(url)
    try:
        raw, tag = _get(url, known[0] if known else '')
    except urllib.error.HTTPError as exc:
        if exc.code == 304 and known and known[1] >= floor:
            return {'version': known[1], **({'_by': 'control'} if control else {})}, b'', ''
        logger.debug('live file not fetched from {}: {}', url, exc)
        return None
    except Exception as exc:
        logger.debug('live file not fetched from {}: {}', url, exc)
        return None
    try:
        signature = _get(url + signing.SIGNATURE_SUFFIX)[0].decode('utf-8', 'replace')
    except Exception as exc:
        logger.debug('live signature not fetched from {}: {}', url, exc)
        return None
    found = (
        accept(raw, signature, '', newer_than=floor, control_keys=control_keys())
        if control else accept(raw, signature, updates.PUBLIC_KEY, newer_than=floor)
    )
    if not found:
        logger.debug('live file at {} not believed', url)
        return None
    if tag:
        _etags[url] = (tag, found['version'])
    return found, raw, signature


def refresh() -> bool:
    """Fetch the file and take it if it is good and at least as new as the
    newest ever taken. Whether anything changed."""

    from . import updates

    global _last_try
    path, sig = _files()
    if path is None or not updates.PUBLIC_KEY:
        return False
    with _refreshing:
        _last_try = time.time()
        with _lock:
            kept = int(_base.get('version') or 0)
            kept_ctl = int(_ctl.get('version') or 0)
            held = bool(_live.get('held'))
            floor = max(kept, int(_seen.get('base') or 0))
            floor_ctl = max(kept_ctl, int(_seen.get('ctl') or 0))
        moved = updates.repo() != updates.DEFAULT_REPO
        answers = []
        for i, url in enumerate(sources()):
            got = _ask(url, floor)
            if got is None:
                continue
            answers.append(got)
            # One answer is enough; a moved repository's is checked against
            # the original's too.
            if i >= (1 if moved else 0):
                break
        # The owner's site's file, always looked at too.
        controls = [got for got in (_ask(url, floor_ctl, control=True) for url in control_sources()) if got]
        try:
            if not answers and not controls:
                return False
            changed = False
            if answers:
                found, raw, signature = max(answers, key=lambda a: a[0]['version'])
                if _fresh_enough(found if raw else dict(_live, version=found['version']), _answer_date):
                    _heard(_answer_date)
                if raw and (found['version'] != kept or held):
                    try:
                        path.write_bytes(raw)
                        sig.write_text(signature, encoding='utf-8')
                    except OSError:
                        logger.opt(exception=True).debug('live fixes not kept on disk')
                    _take(found)
                    logger.info('live fixes version {} taken', found['version'])
                    changed = True
            if controls:
                found, raw, signature = max(controls, key=lambda a: a[0]['version'])
                if not answers and _fresh_enough(found if raw else dict(_live), _answer_date):
                    _heard(_answer_date)
                if raw and found['version'] != kept_ctl:
                    cpath, csig = _files(control=True)
                    try:
                        cpath.write_bytes(raw)
                        csig.write_text(signature, encoding='utf-8')
                    except OSError:
                        logger.opt(exception=True).debug('owner control not kept on disk')
                    _take(found)
                    logger.info('owner control version {} taken', found['version'])
                    changed = True
            return changed
        finally:
            for listener in list(_tick_listeners):
                try:
                    listener()
                except Exception:
                    logger.opt(exception=True).debug('a live check could not be applied')


def _fresh_enough(found: dict[str, Any], server: float) -> bool:
    """Whether an answer counts for the lease. When the owner asks for it
    (``"lease": {"days": 30, "fresh": true}``), only a file signed within
    the lease does: an old signed file put back, or served by someone in
    the middle, does not keep a copy going. (The owner then signs it again
    at least that often.)"""

    lease = found.get('lease')
    signed = found.get('signed_at')
    if not (isinstance(lease, dict) and lease.get('fresh') is True):
        return True
    days = lease.get('days')
    if not isinstance(days, (int, float)) or isinstance(days, bool) or days <= 0:
        return True
    if not isinstance(signed, (int, float)) or isinstance(signed, bool):
        return False
    return (server or time.time()) - signed <= days * 86400


def refresh_soon() -> bool:
    """A look now, unless one was made in the last minute."""

    if time.time() - _last_try < SOON_GAP:
        return False
    return refresh()


_heads: dict[str, str] = {}
_window_seen = 0.0


def window_seen() -> None:
    """The window asked (it is on screen): quick looks come faster."""

    global _window_seen
    _window_seen = time.time()


def _branch_heads(repo: str) -> dict[str, str]:
    """{'main': sha, 'control': sha} of *repo*, from git's own ls-refs
    (protocol version 2): never cached, a few dozen bytes."""

    global _answer_date

    def pkt(text: str) -> bytes:
        data = text.encode('utf-8')
        return f'{len(data) + 4:04x}'.encode('ascii') + data

    body = (
        pkt('command=ls-refs\n') + b'0001'
        + pkt('ref-prefix refs/heads/main\n') + pkt('ref-prefix refs/heads/control\n') + b'0000'
    )
    request = urllib.request.Request(
        f'https://github.com/{repo}.git/git-upload-pack', data=body, method='POST',
        headers={
            'Git-Protocol': 'version=2',
            'Content-Type': 'application/x-git-upload-pack-request',
            'Accept': 'application/x-git-upload-pack-result',
            'User-Agent': 'git/2.45 (Dannify)',
        },
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        data = response.read(4096)
        _answer_date = _date_of(getattr(response, 'headers', None)) or _answer_date
    heads = {}
    for match in re.finditer(rb'([0-9a-f]{40}) refs/heads/(main|control)\n', data):
        heads[match.group(2).decode('ascii')] = match.group(1).decode('ascii')
    return heads


def _site_versions() -> dict[str, int]:
    """Which version of each file the live site serves: ``{'base': n,
    'control': m}``, from a file of a few dozen bytes. Not signed: it only
    says when to look, and what is then fetched is checked as always."""

    raw, _tag = _get(f'{LIVE_SITE}/v.json')
    data = json.loads(raw.decode('utf-8'))
    out = {}
    if isinstance(data, dict):
        for name in ('base', 'control', 'lyrics'):
            value = data.get(name)
            if isinstance(value, int) and not isinstance(value, bool):
                out[name] = value
    return out


def _keep(got: tuple[dict[str, Any], bytes, str], control: bool) -> bool:
    """Take a fetched file and keep it on disk; whether it was a new one."""

    found, raw, signature = got
    if not raw:
        return False
    path, sig = _files(control=control)
    try:
        path.write_bytes(raw)
        sig.write_text(signature, encoding='utf-8')
    except OSError:
        logger.opt(exception=True).debug('live file not kept on disk')
    _take(found)
    logger.info('{} version {} taken at once', 'owner control' if control else 'live fixes', found['version'])
    return True


def _floors() -> tuple[int, int]:
    with _lock:
        return (
            max(int(_base.get('version') or 0), int(_seen.get('base') or 0)),
            max(int(_ctl.get('version') or 0), int(_seen.get('ctl') or 0)),
        )


def versions() -> dict[str, int]:
    """The version of each file in force: ``{'base': n, 'control': m}``."""

    with _lock:
        return {'base': int(_base.get('version') or 0), 'control': int(_ctl.get('version') or 0)}


def take_pushed(kind: str, raw: bytes, signature: str) -> Optional[int]:
    """A file the hub pushed (hub.py), checked exactly as a fetched one is:
    the signature, the key, never older than one already taken. Taken when
    newer, and kept on disk. Its version when it is good (taken now, or the
    one in force already); None when it is not believed."""

    from . import updates

    if _dir is None or not updates.PUBLIC_KEY or kind not in ('base', 'control'):
        return None
    control = kind == 'control'
    floor, floor_ctl = _floors()
    found = (
        accept(raw, signature, '', newer_than=floor_ctl, control_keys=control_keys())
        if control else accept(raw, signature, updates.PUBLIC_KEY, newer_than=floor)
    )
    if not found:
        logger.info('a pushed {} file was not believed', kind)
        return None
    if found['version'] != versions()[kind]:
        _keep((found, raw, signature), control=control)
    if _fresh_enough(dict(_live), time.time()):
        _heard()
    for listener in list(_tick_listeners):
        try:
            listener()
        except Exception:
            logger.opt(exception=True).debug('a live check could not be applied')
    return found['version']


def quick_look() -> bool:
    """A look between the whole ones, of a few dozen bytes: which versions
    the live site serves (v.json), and whether the public repository's
    branches moved (git's own ls-refs, never cached). A newer file is
    fetched and taken at once; a moved branch's by its commit, an address no
    cache has seen. Nothing new: the files kept are the files there, so it
    counts as an answer (as a 304 does). Whether anything was taken."""

    from . import updates

    if _dir is None or not updates.PUBLIC_KEY:
        return False
    changed = False
    heard = False
    floor, floor_ctl = _floors()
    try:
        served = _site_versions()
        heard = True
    except Exception as exc:
        logger.debug('live site not reached: {}', exc)
        served = {}
    if served.get('base', 0) > floor:
        got = _ask(f'{LIVE_SITE}/{NAME}', floor)
        changed = bool(got and _keep(got, control=False)) or changed
    if served.get('control', 0) > floor_ctl:
        got = _ask(f'{LIVE_SITE}/control/{NAME}', floor_ctl, control=True)
        changed = bool(got and _keep(got, control=True)) or changed
    # Lyrics the owner approved (owner_lyrics.py): fetched when newer.
    if served.get('lyrics', 0):
        from . import owner_lyrics

        if served['lyrics'] > owner_lyrics.version():
            owner_lyrics.look_soon(served['lyrics'])

    repo = updates.DEFAULT_REPO
    try:
        heads = _branch_heads(repo)
    except Exception as exc:
        logger.debug('branch heads not read: {}', exc)
        heads = {}
    heard = heard or bool(heads)
    moved = {name: sha for name, sha in heads.items() if _heads.get(name) != sha}
    floor, floor_ctl = _floors()
    for name, sha in moved.items():
        control = name == 'control'
        url = f'https://raw.githubusercontent.com/{repo}/{sha}/config/{NAME}'
        got = _ask(url, floor_ctl if control else floor, control=control)
        if got is None:
            # Not a newer good file there (or not reached): remembered as
            # seen only when it was a good one, so a failed fetch is tried
            # again next time.
            continue
        _heads[name] = sha
        changed = _keep(got, control=control) or changed
    if heard and _fresh_enough(dict(_live), _answer_date):
        _heard(_answer_date)
    if changed or moved:
        for listener in list(_tick_listeners):
            try:
                listener()
            except Exception:
                logger.opt(exception=True).debug('a live check could not be applied')
    return changed


def start() -> None:
    """Look for fixes now and every quarter of an hour, in the background,
    with a quick look between (quick_look)."""

    from . import updates

    def loop() -> None:
        last_full = 0.0
        while True:
            now = time.time()
            try:
                note_running()
                if now - last_full >= EVERY:
                    last_full = now
                    refresh()
                    # What the whole look found is where quick looks start.
                    try:
                        _heads.update(_branch_heads(updates.DEFAULT_REPO))
                    except Exception:
                        logger.debug('branch heads not read: quick looks wait for the next whole look')
                else:
                    quick_look()
            except Exception:
                logger.opt(exception=True).debug('live fixes check failed')
            time.sleep(_quick_gap())

    threading.Thread(target=loop, name='live-fixes', daemon=True).start()


def _text(value: Any) -> dict[str, str]:
    """``{"en": "...", ...}`` from a string or a dict of them, short."""

    if isinstance(value, str):
        return {'en': value[:500]}
    if isinstance(value, dict):
        return {str(k)[:8]: str(v)[:500] for k, v in value.items() if isinstance(v, str)}
    return {}


def required(current_version: str, platform: Optional[str] = None) -> Optional[dict[str, Any]]:
    """The version this copy has to update to before it can be used, with what
    to say about it, or None when it may go on as it is."""

    from . import osenv, updates

    with _lock:
        req = _live.get('required')
    if not isinstance(req, dict) or not isinstance(req.get('version'), str):
        return None
    target = req['version'].strip().lstrip('vV')
    platforms = req.get('platforms')
    here = platform or osenv.PLATFORM
    if isinstance(platforms, list) and here not in {str(p).strip().lower() for p in platforms}:
        return None
    if not target or not updates.is_newer(target, current_version):
        return None
    return {'version': target, 'notes': _text(req.get('notes'))}


def status(current_version: str, now: Optional[float] = None) -> dict[str, Any]:
    """What the window should know: a version it must update to, an important
    fix for this version, and a notice for everyone, each only when it
    applies."""

    from . import updates

    now = time.time() if now is None else now
    with _lock:
        live = dict(_live)
    out: dict[str, Any] = {
        'version': int(live.get('version') or 0),
        'required': required(current_version),
        'emergency': None,
        'notice': None,
    }
    em = live.get('emergency')
    if isinstance(em, dict) and isinstance(em.get('version'), str):
        target = em['version'].strip().lstrip('vV')
        start = str(em.get('from') or '').strip().lstrip('vV')
        if target and updates.is_newer(target, current_version) and (
            not start or not updates.is_newer(start, current_version)
        ):
            out['emergency'] = {'version': target, 'notes': _text(em.get('notes'))}
    notice = live.get('notice')
    # From 4.18 a notice keeps to its 'from', platforms and versions as a
    # pause does (control._applies), as well as its 'until'.
    from . import control

    if isinstance(notice, dict) and notice.get('id') and control._applies(notice, now):
        out['notice'] = {'id': str(notice['id'])[:40], 'text': _text(notice.get('text'))}
        # From 5.0 a notice can carry a link (https only), and its words.
        link = _https_link(notice.get('link'))
        if link:
            out['notice']['link'] = link
            out['notice']['link_text'] = _text(notice.get('link_text'))
    return out


def _https_link(value: Any) -> str:
    """*value* when it is a plain https address, else ''."""

    if not isinstance(value, str) or len(value) > 300 or any(c.isspace() or ord(c) < 32 for c in value):
        return ''
    try:
        parts = urllib.parse.urlsplit(value)
    except ValueError:
        return ''
    if parts.scheme != 'https' or not parts.hostname or parts.username or parts.password:
        return ''
    return value

"""Direct InnerTube ``/player`` resolution: the fast path to a playable URL.

Why this exists
---------------
yt-dlp is a general-purpose extractor. For a YouTube *web* client it must
download the ~2 MB player script and run YouTube's obfuscated signature and
``n`` challenges through a JS engine, which costs seconds of wall clock on
every cold track. Measured on this machine: 3.4 s to 20.5 s per track.

But YouTube only ciphers the *web* clients. A handful of app clients
(Apple Vision Pro, the Oculus build of YouTube VR) get plain ``url`` fields
in their ``/player`` response: no signature, no ``n`` transform, no PO token.
One JSON POST and the URL is ready. Measured on the same tracks through the
same connection: 344 ms to 890 ms, every URL serving ``206`` to an
open-ended ``Range``.

So this module speaks InnerTube directly for the common case and leaves
yt-dlp as the fallback for whatever these clients refuse (age gates, private
uploads, regional blocks). The client identity strings are the load-bearing
part: they are what makes YouTube answer with an unciphered URL, and they go
stale when Google rotates versions, so they live in ``clients.json`` next to
this file and can be replaced at runtime without a rebuild.

Credit where it is due: the client table and the fallback ordering follow
what LiMusic (github.com/oglimmer/limusic) worked out, which in turn follows
Metrolist. The measurements and the Python are ours.
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import re
import sys
import threading
import time
from collections import deque
from pathlib import Path
from typing import Any, Iterable, Optional

import requests
from loguru import logger

from . import netpool

# --- endpoints ---
_BASE = 'https://music.youtube.com/youtubei/v1/player'
_ORIGIN = 'https://music.youtube.com'
# The music host first: the connection it opens is the one /player then uses.
_VISITOR_SOURCES = ('https://music.youtube.com/sw.js_data', 'https://www.youtube.com/sw.js_data')

# How long a bootstrapped visitorData is reused. It is a soft session marker,
# not a credential, so a long life is fine and saves a round trip per launch.
# Past this a new one is fetched behind the music; the old one goes on being
# used until it has come, because no client plays a song without one.
_VISITOR_TTL = 12 * 60 * 60
# Kept on disk this long for a start with no connection yet.
_VISITOR_KEPT = 30 * 24 * 60 * 60
# At most this often when YouTube says it does not believe the one in use.
_VISITOR_RENEW_GAP = 5 * 60

# Budget for one /player POST. These answer in under a second when healthy;
# anything slower is a stall we would rather spend on the next client.
_PLAYER_TIMEOUT = 6.0
# Budget for the HEAD that proves the URL will actually serve bytes.
_VALIDATE_TIMEOUT = 5.0

# A healthy /player answers in about half a second. Past this, something else
# is asked alongside it instead of waiting out its whole time limit: on a dead
# connection that was six seconds, then six more for the next client.
_RACE_AFTER = 0.7
# However it goes, this is the most a song waits on this path.
_RACE_BUDGET = 13.0
_RACE = cf.ThreadPoolExecutor(max_workers=12, thread_name_prefix='player-race')

_state_lock = threading.Lock()
_visitor: Optional[str] = None
_visitor_ts = 0.0
_visitor_path: Optional[Path] = None
_visitor_gate = threading.Lock()
_visitor_renewed = 0.0
# The client that last gave a good address is asked first: when YouTube stops
# honouring one, every song after that does not pay to find out again.
_leader: Optional[str] = None

# What each client has done lately, kept across starts (client_health.json),
# so a client that has stopped working is not asked again by every song, and
# a new start does not pay to find out what the last one knew.
#
# A client that says no, or whose address the file servers refuse, while
# another one plays the same song is set aside for a while: ten minutes, then
# twice that each time up to six hours. One that says no when nothing else
# could play the song either may only be saying so about the song, so that
# takes a few songs in a row. No answer at all is the line's fault and counts
# against nobody. When its time is up it is asked again, once, behind a song
# that is already playing (_recheck_behind): the listener never waits on it.
_COOL_FIRST = 10 * 60
_COOL_MOST = 6 * 60 * 60
_DOUBTS = 3
# A client whose addresses have served real music lately needs no separate
# proof that they will: the fetch that follows is the proof, and a round trip
# is saved on every new song. Past this it is asked to prove itself once more.
_TRUST_FOR = 6 * 60 * 60
_health: dict[str, dict[str, Any]] = {}
_health_path: Optional[Path] = None
_health_saved = 0.0

# Clients whose /player answers with plain URLs, in the order we try them.
# Measured on a Kenyan mobile network, November 2026: both VISIONOS identities
# get whole songs with nothing to solve. The Android VR builds are last: on
# that network one says LOGIN_REQUIRED, and the other gives an address that
# stops after the first megabyte (a HEAD, or asking for more, gets 403). They
# still answer elsewhere, and cost nothing here once set aside.
_STREAM_ORDER = ('VISIONOS', 'VISIONOS_1_02', 'ANDROID_VR_1_65_10', 'ANDROID_VR_1_43_32')

# Fallback identities, used when clients.json is missing or unreadable.
_BUILTIN_CLIENTS: dict[str, dict[str, str]] = {
    'VISIONOS': {
        'clientName': 'VISIONOS',
        'clientVersion': '0.1',
        'clientId': '101',
        'userAgent': (
            'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) '
            'AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 '
            'Safari/605.1.15'
        ),
        'osName': 'visionOS',
        'osVersion': '1.3.21O771',
        'deviceMake': 'Apple',
        'deviceModel': 'RealityDevice14,1',
    },
    # The same device a version on: if one is retired the other carries on.
    'VISIONOS_1_02': {
        'clientName': 'VISIONOS',
        'clientVersion': '1.02',
        'clientId': '101',
        'userAgent': (
            'Mozilla/5.0 (Macintosh; Intel Mac OS X 15_7_3) '
            'AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 '
            'Safari/605.1.15'
        ),
        'osName': 'visionOS',
        'osVersion': '26.0',
        'deviceMake': 'Apple',
        'deviceModel': 'RealityDevice14,1',
    },
    'ANDROID_VR_1_43_32': {
        'clientName': 'ANDROID_VR',
        'clientVersion': '1.43.32',
        'clientId': '28',
        'userAgent': (
            'com.google.android.apps.youtube.vr.oculus/1.43.32 '
            '(Linux; U; Android 12; en_US; Quest 3; '
            'Build/SQ3A.220605.009.A1; Cronet/107.0.5284.2)'
        ),
        'osName': 'Android',
        'osVersion': '12',
        'deviceMake': 'Oculus',
        'deviceModel': 'Quest 3',
        'androidSdkVersion': '32',
    },
    'ANDROID_VR_1_65_10': {
        'clientName': 'ANDROID_VR',
        'clientVersion': '1.65.10',
        'clientId': '28',
        'userAgent': (
            'com.google.android.apps.youtube.vr.oculus/1.65.10 '
            '(Linux; U; Android 12L; eureka-user '
            'Build/SQ3A.220605.009.A1) gzip'
        ),
        'osName': 'Android',
        'osVersion': '12L',
        'deviceMake': 'Oculus',
        'deviceModel': 'Quest 3',
        'androidSdkVersion': '32',
    },
}

_clients: dict[str, dict[str, str]] = dict(_BUILTIN_CLIENTS)
# From the signed live file (live.py), over everything else: when YouTube
# changes what it accepts, every copy is put right without an update.
_live_clients: dict[str, dict[str, str]] = {}
_live_order: tuple[str, ...] = ()
# The full extractor's own chains from the live file (streaming.py), when its
# built-in ones have stopped working: ``_chains``, a list of lists of its
# client names. A copy that does not know the field passes over it.
_live_chains: tuple[tuple[str, ...], ...] = ()
# The table as built or as read from clients.json, before the live file.
_base_clients: dict[str, dict[str, str]] = dict(_BUILTIN_CLIENTS)


def use_live(clients: Any) -> int:
    """Take client identities from the live file. ``_order`` names the
    order streams are asked for in, ``_chains`` the full extractor's. Returns
    how many identities it set. A client whose identity has changed starts
    with a clean sheet (_health_of), and a new order is followed from the top:
    whoever was leading has no claim on it."""

    global _clients, _live_clients, _live_order, _live_chains, _leader
    if not isinstance(clients, dict):
        clients = {}
    clean: dict[str, dict[str, str]] = {}
    for key, value in clients.items():
        if not isinstance(key, str) or key.startswith('_') or not isinstance(value, dict):
            continue
        entry = {str(k): str(v) for k, v in value.items() if isinstance(v, (str, int))}
        # Each of these is sent with every request: one without would fail
        # every song it was asked for, and look like a dead connection.
        if entry.get('clientName') and entry.get('clientVersion') and entry.get('userAgent') and entry.get('clientId'):
            clean[key[:60]] = entry
    order = clients.get('_order')
    chains = clients.get('_chains')
    with _state_lock:
        before = _stream_order()
        _live_clients = clean
        _live_order = tuple(o for o in order if isinstance(o, str))[:8] if isinstance(order, list) else ()
        _live_chains = tuple(
            tuple(str(name)[:40] for name in chain[:4] if isinstance(name, str))
            for chain in chains[:6] if isinstance(chain, list) and chain
        ) if isinstance(chains, list) else ()
        _clients = {**_base_clients, **clean}
        if _stream_order() != before:
            _leader = None
    if clean or _live_order or _live_chains:
        logger.info('YouTube client identities from the live file: {}', ', '.join(clean) or 'order only')
    return len(clean)


def live_chains() -> list[list[str]]:
    """The full extractor's chains the live file names, if any."""

    with _state_lock:
        return [list(chain) for chain in _live_chains]


def _stream_order() -> tuple[str, ...]:
    order = tuple(k for k in _live_order if k in _clients)
    return order or _STREAM_ORDER


def _race_order() -> list[str]:
    """Who is asked for a song, first to last: those not set aside, the one
    that last worked first. With every one set aside, the one due back
    soonest, so a song still asks somebody before the slow way."""

    now = time.time()
    order = list(_stream_order())
    ready = [k for k in order if _health_of(k).get('until', 0) <= now]
    if not ready:
        return sorted(order, key=lambda k: _health_of(k).get('until', 0))[:1]
    if _leader in ready:
        ready.remove(_leader)
        ready.insert(0, _leader)
    return ready


# ---------------------------------------------------------------------------
# What each client has done lately
# ---------------------------------------------------------------------------

def _identity(key: str) -> str:
    client = _clients.get(key) or {}
    return f"{client.get('clientName')}/{client.get('clientVersion')}"


def _health_of(key: str) -> dict[str, Any]:
    """What is known of this client as it is now: what was learnt of another
    version under the same name (a new list from the live file) says nothing."""

    entry = _health.get(key)
    return entry if entry and entry.get('as') == _identity(key) else {}


def _health_entry(key: str) -> dict[str, Any]:
    entry = _health_of(key)
    if not entry:
        entry = _health[key] = {'as': _identity(key)}
    return entry


def _load_health(data_dir: Path) -> None:
    global _health_path, _leader
    _health_path = Path(data_dir) / 'client_health.json'
    try:
        blob = json.loads(_health_path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return
    if not isinstance(blob, dict):
        return
    clients = blob.get('clients')
    with _state_lock:
        if isinstance(clients, dict):
            _health.clear()
            _health.update({str(k): v for k, v in clients.items() if isinstance(v, dict)})
        leader = blob.get('leader')
        _leader = leader if isinstance(leader, str) else None


def _save_health(always: bool = False) -> None:
    """Written when something has changed; what only happens again (a good
    song) at most every few minutes."""

    global _health_saved
    if _health_path is None:
        return
    now = time.time()
    if not always and now - _health_saved < 300:
        return
    _health_saved = now
    with _state_lock:
        text = json.dumps({'leader': _leader, 'clients': _health})
    try:
        tmp = _health_path.with_suffix('.json.tmp')
        tmp.write_text(text, encoding='utf-8')
        tmp.replace(_health_path)
    except OSError:
        logger.opt(exception=True).debug('client health not kept')


def _note_good(key: str, *, lead: bool = True) -> None:
    global _leader
    with _state_lock:
        entry = _health_entry(key)
        changed = bool(entry.get('fails') or entry.get('until') or entry.get('doubts')) or (lead and _leader != key)
        entry.update(fails=0, until=0, doubts=[], ok=time.time())
        if lead:
            _leader = key
    if changed:
        logger.info('{} is good again' if not lead else '{} leads', key)
    _save_health(changed)


def _set_aside(entry: dict[str, Any], key: str) -> None:
    """With _state_lock held."""

    global _leader
    fails = int(entry.get('fails') or 0) + 1
    wait = min(_COOL_MOST, _COOL_FIRST * 2 ** (fails - 1))
    entry.update(fails=fails, until=time.time() + wait, served=0, doubts=[])
    if _leader == key:
        _leader = None


def _note_no(key: str, *, song: str = '') -> None:
    """This client would not play a song. With *song*, nothing else could
    either, so it may only be about that song: a few different ones in a row
    before it counts against the client."""

    with _state_lock:
        entry = _health_entry(key)
        if song:
            doubts = list(entry.get('doubts') or [])
            if song not in doubts:
                doubts.append(song)
            entry['doubts'] = doubts[-_DOUBTS:]
            if len(doubts) < _DOUBTS:
                return
        _set_aside(entry, key)
        wait = entry['until'] - time.time()
    logger.info('{} set aside for {:.0f} minutes', key, wait / 60)
    _save_health(True)


def note_served(key: Optional[str]) -> None:
    """The file servers sent real music from this client's address."""

    if not key or key not in _clients:
        return
    now = time.time()
    with _state_lock:
        entry = _health_entry(key)
        renewed = now - float(entry.get('served') or 0) > 3600
        entry['served'] = now
    _note_good(key)
    if renewed:
        _save_health(True)


def note_refused(key: Optional[str]) -> None:
    """The file servers refused an address this client has only just given.
    It said OK and it was not: the next song does not ask it first. (An old
    address being refused says nothing: they run out, and are tied to the
    network they were given on.)"""

    if key and key in _clients:
        _note_no(key)


def _trusted() -> set[str]:
    now = time.time()
    return {k for k in _clients if now - float(_health_of(k).get('served') or 0) < _TRUST_FOR}


def _recheck_behind(video_id: str, visitor: Optional[str]) -> None:
    """One client whose time away is over, asked again about the song that
    has just been found: on its own, with the music already on its way."""

    now = time.time()
    with _state_lock:
        due = None
        for key in _stream_order():
            entry = _health_of(key)
            if entry.get('until') and entry['until'] <= now and now - float(entry.get('asked') or 0) > 60:
                entry['asked'] = now
                due = key
                break
    if due is None:
        return

    def run() -> None:
        _, entry, _, failure = _attempt(due, video_id, visitor, True)
        if entry is not None:
            _note_good(due, lead=False)
        elif failure is None:
            _note_no(due)

    _RACE.submit(run)


# ---------------------------------------------------------------------------
# Setup
# ---------------------------------------------------------------------------

def _load_clients(data_dir: Optional[Path]) -> None:
    """Load client identities, preferring an override in the data dir.

    Google rotates client versions every few months and a stale version stops
    getting unciphered URLs. Keeping the table in a data file means a fix can
    ship as a config push rather than a new build.
    """

    global _clients
    candidates: list[Path] = []
    if data_dir is not None:
        candidates.append(Path(data_dir) / 'clients.json')
    candidates.append(Path(__file__).with_name('clients.json'))
    for path in candidates:
        try:
            if not path.is_file():
                continue
            loaded = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(loaded, dict) and loaded:
                merged = dict(_BUILTIN_CLIENTS)
                merged.update(loaded)
                _clients = merged
                logger.debug('innertube clients loaded from {}', path)
                return
        except Exception:
            logger.opt(exception=True).debug('bad clients.json at {}', path)

    # A shipped build keeps the table in the packed resource file rather than
    # loose on disk, so the install folder has one less readable config in it.
    # An override in the data dir still comes first: that is the config push.
    meipass = getattr(sys, '_MEIPASS', None)
    if meipass:
        from dannify import respack

        blob = respack.resource('dannify/clients.json', Path(meipass))
        if blob:
            try:
                loaded = json.loads(blob.decode('utf-8'))
                if isinstance(loaded, dict) and loaded:
                    merged = dict(_BUILTIN_CLIENTS)
                    merged.update(loaded)
                    _clients = merged
                    logger.debug('innertube clients loaded from the bundle')
                    return
            except Exception:
                logger.opt(exception=True).debug('bad clients.json in bundle')

    _clients = dict(_BUILTIN_CLIENTS)


def _with_live() -> None:
    global _clients, _base_clients
    _base_clients = dict(_clients)
    if _live_clients:
        _clients = {**_base_clients, **_live_clients}


def _http() -> requests.Session:
    """The one session shared with the stream (netpool.py): the connection
    made to prove an address is good is the one the song then starts on."""

    return netpool.session()


def init(data_dir: Optional[Path] = None) -> None:
    """Point the module at the app data dir for overrides and caching."""

    global _visitor_path
    _load_clients(data_dir)
    _with_live()
    if data_dir is None:
        return
    _load_health(Path(data_dir))
    try:
        path = Path(data_dir) / 'session.json'
        _visitor_path = path
        if path.is_file():
            blob = json.loads(path.read_text(encoding='utf-8'))
            value = blob.get('visitorData')
            stamp = float(blob.get('ts') or 0)
            if value and time.time() - stamp < _VISITOR_KEPT:
                global _visitor, _visitor_ts
                with _state_lock:
                    _visitor = value
                    _visitor_ts = stamp
    except Exception:
        logger.opt(exception=True).debug('could not read cached visitor data')


def warm() -> None:
    """Pay the visitorData bootstrap and the TLS handshake before the user
    presses play, so the first track is as fast as the tenth."""

    try:
        _visitor_data()
        _http().head(_ORIGIN, timeout=_VALIDATE_TIMEOUT)
    except Exception:
        logger.opt(exception=True).debug('innertube warm failed')


# ---------------------------------------------------------------------------
# visitorData
# ---------------------------------------------------------------------------

def _parse_visitor(text: str) -> Optional[str]:
    """Dig visitorData out of the sw.js_data blob.

    The path into that nested array is not documented and has moved before,
    so fall back to scanning for the token shape rather than trusting indices.
    """

    try:
        raw = json.loads(text.lstrip(")]}'\n"))
        return raw[0][2][0][0][13]
    except Exception:
        pass
    # Shape-based rescue: visitorData is a longish base64-ish token that
    # starts with "Cg" in every sample we have seen.
    def walk(node: Any) -> Optional[str]:
        if isinstance(node, str):
            if len(node) > 20 and node.startswith('Cg'):
                return node
            return None
        if isinstance(node, (list, tuple)):
            for item in node:
                found = walk(item)
                if found:
                    return found
        return None

    try:
        return walk(json.loads(text.lstrip(")]}'\n")))
    except Exception:
        return None


def visitor_id() -> Optional[str]:
    """The marker every request to YouTube Music can share: browsing asks here
    too (account.py) rather than download its whole front page for one."""

    return _visitor_data()


def _visitor_data() -> Optional[str]:
    now = time.time()
    with _state_lock:
        value, stamp = _visitor, _visitor_ts
    if value and now - stamp < _VISITOR_TTL:
        return value
    if value:
        # Old is good enough to go on with, and no song waits for a new one.
        if _visitor_gate.acquire(blocking=False):
            threading.Thread(target=_renew_behind, daemon=True, name='visitor').start()
        return value
    # Nothing to go on with. One fetch, however many are asking.
    with _visitor_gate:
        with _state_lock:
            if _visitor:
                return _visitor
        return _fetch_visitor()


def _renew_behind() -> None:
    try:
        _fetch_visitor()
    finally:
        _visitor_gate.release()


def _renew_visitor(in_use: Optional[str]) -> Optional[str]:
    """YouTube did not believe the marker in use: a new one, now, unless one
    was just fetched. What to try again with, or None."""

    global _visitor_renewed
    with _visitor_gate:
        with _state_lock:
            if _visitor and _visitor != in_use:
                return _visitor
        now = time.monotonic()
        if _visitor_renewed and now - _visitor_renewed < _VISITOR_RENEW_GAP:
            return None
        _visitor_renewed = now
        fresh = _fetch_visitor()
    return fresh if fresh and fresh != in_use else None


def _fetch_visitor() -> Optional[str]:
    global _visitor, _visitor_ts
    now = time.time()
    value = None
    deadline = time.monotonic() + _PLAYER_TIMEOUT
    for source in _VISITOR_SOURCES:
        left = deadline - time.monotonic()
        if left <= 0.2:
            break
        try:
            value = _parse_visitor(_http().get(source, timeout=left).text)
        except Exception:
            logger.opt(exception=True).debug('visitorData bootstrap failed')
        if value:
            break
    if not value:
        return None
    with _state_lock:
        _visitor = value
        _visitor_ts = now
    if _visitor_path is not None:
        try:
            _visitor_path.parent.mkdir(parents=True, exist_ok=True)
            _visitor_path.write_text(
                json.dumps({'visitorData': value, 'ts': now}),
                encoding='utf-8',
            )
        except Exception:
            logger.opt(exception=True).debug('could not cache visitor data')
    return value


# ---------------------------------------------------------------------------
# One /player call
# ---------------------------------------------------------------------------

_CONTEXT_KEYS = (
    'osName',
    'osVersion',
    'deviceMake',
    'deviceModel',
    'androidSdkVersion',
)


def _body(client: dict[str, str], video_id: str, visitor: Optional[str]) -> dict:
    inner: dict[str, Any] = {
        'clientName': client['clientName'],
        'clientVersion': client['clientVersion'],
        'gl': 'US',
        'hl': 'en',
    }
    for key in _CONTEXT_KEYS:
        if client.get(key):
            inner[key] = client[key]
    if visitor:
        inner['visitorData'] = visitor
    return {
        'context': {
            'client': inner,
            'request': {'internalExperimentFlags': [], 'useSsl': True},
            'user': {'lockedSafetyMode': False},
        },
        'videoId': video_id,
        'contentCheckOk': True,
        'racyCheckOk': True,
    }


def _headers(client: dict[str, str], visitor: Optional[str]) -> dict[str, str]:
    head = {
        'content-type': 'application/json',
        'accept': 'application/json',
        'accept-language': 'en-US,en;q=0.9',
        'x-goog-api-format-version': '1',
        # This carries the numeric client id, not the name. Required.
        'x-youtube-client-name': client['clientId'],
        'x-youtube-client-version': client['clientVersion'],
        'x-origin': _ORIGIN,
        'referer': _ORIGIN,
        'user-agent': client['userAgent'],
    }
    if visitor:
        head['x-goog-visitor-id'] = visitor
    return head


def _as_int(value: Any, default: int = 0) -> int:
    """These clients send numbers as JSON strings about half the time."""

    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _is_audio(fmt: dict) -> bool:
    """Audio-only formats carry no width."""

    return fmt.get('width') is None and str(
        fmt.get('mimeType', '')
    ).startswith('audio/')


def _is_dubbed(fmt: dict) -> bool:
    """YouTube now ships machine-translated audio tracks alongside the real
    one. Picking one means the user hears the wrong language over the right
    song, so they are excluded unless nothing else is on offer."""

    track = fmt.get('audioTrack') or {}
    return bool(track.get('isAutoDubbed'))


def _quality_rank(fmt: dict) -> int:
    return {
        'AUDIO_QUALITY_HIGH': 3,
        'AUDIO_QUALITY_MEDIUM': 2,
        'AUDIO_QUALITY_LOW': 1,
    }.get(str(fmt.get('audioQuality') or ''), 0)


def _pick_format(formats: Iterable[dict]) -> Optional[dict]:
    """Best audio format for our player.

    AAC in MP4 first: it is what the byte-range proxy declares as
    ``audio/mp4`` and what every target decoder handles without argument.
    Opus is ranked behind it rather than dropped, so a track that only
    publishes Opus still plays.
    """

    audio = [f for f in formats if _is_audio(f) and f.get('url')]
    if not audio:
        return None
    original = [f for f in audio if not _is_dubbed(f)]
    pool = original or audio

    def score(fmt: dict) -> tuple:
        mime = str(fmt.get('mimeType', ''))
        aac = 1 if ('mp4a' in mime or 'audio/mp4' in mime) else 0
        return (aac, _quality_rank(fmt), _as_int(fmt.get('bitrate')))

    return max(pool, key=score)


def _ext_and_codec(fmt: dict) -> tuple[str, str]:
    mime = str(fmt.get('mimeType', ''))
    codec = ''
    if 'codecs=' in mime:
        codec = mime.split('codecs=', 1)[1].strip('"; ')
    if 'audio/mp4' in mime:
        return 'm4a', codec or 'mp4a.40.2'
    if 'audio/webm' in mime:
        return 'webm', codec or 'opus'
    return 'm4a', codec or 'mp4a.40.2'


def _player(key: str, video_id: str, visitor: Optional[str]) -> Optional[dict]:
    client = _clients.get(key)
    if client is None:
        return None
    response = _http().post(
        _BASE,
        json=_body(client, video_id, visitor),
        headers=_headers(client, visitor),
        timeout=_PLAYER_TIMEOUT,
    )
    if response.status_code != 200:
        logger.debug('innertube {} -> HTTP {}', key, response.status_code)
        return None
    return response.json()


def _validate(url: str, user_agent: str) -> bool:
    """Prove the URL serves bytes before we hand it to the player.

    Not every client that answers ``OK`` hands out a URL googlevideo will
    honour. The Android VR 1.65 build, for one, answered 200 with a URL that
    then returned 403 to every request shape we tried. One HEAD costs about
    30 to 100 ms and turns that into a silent fallback instead of a track
    that fails in the user's face.

    Not to be replaced with asking for the first byte: that same address
    serves the first megabyte and nothing past it. A HEAD speaks for the whole
    file. No answer raises: that says nothing about the client.
    """

    head = _http().head(
        url,
        headers={'User-Agent': user_agent},
        timeout=_VALIDATE_TIMEOUT,
        allow_redirects=True,
    )
    return 200 <= head.status_code < 300


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

# What a client says when it wants a person to prove themselves: about this
# copy's marker or this network, not the song.
BOT_CHECK = 'BOT_CHECK'
_BOT_CHECK = re.compile(r'not a bot', re.I)


def _attempt(
    key: str, video_id: str, visitor: Optional[str], prove: bool = True,
) -> tuple[str, Optional[dict[str, Any]], str, Optional[Exception]]:
    """One client's try: ``(key, entry, what it said, network failure)``.
    Without *prove* the address is not tested first: the caller is about to
    fetch it, and that says the same a round trip sooner."""

    try:
        data = _player(key, video_id, visitor)
    except Exception as exc:  # noqa: BLE001
        logger.debug('innertube {} failed for {}: {}', key, video_id, exc)
        return key, None, '', exc
    if not data:
        return key, None, 'refused', None
    playability = data.get('playabilityStatus') or {}
    status = str(playability.get('status') or '')
    if status != 'OK':
        logger.debug('innertube {} {} -> {}', key, video_id, status)
        if _BOT_CHECK.search(str(playability.get('reason') or '')):
            return key, None, BOT_CHECK, None
        return key, None, status or 'refused', None
    streaming = data.get('streamingData') or {}
    fmt = _pick_format(streaming.get('adaptiveFormats') or [])
    if not fmt:
        return key, None, 'refused', None
    url = fmt['url']
    agent = _clients[key]['userAgent']
    if prove:
        try:
            good = _validate(url, agent)
        except Exception as exc:  # noqa: BLE001
            logger.debug('innertube {} address not tested for {}: {}', key, video_id, type(exc).__name__)
            return key, None, '', exc
        if not good:
            logger.debug('innertube {} url rejected for {}', key, video_id)
            return key, None, 'refused', None
    ext, acodec = _ext_and_codec(fmt)
    # How far below full scale YouTube mastered this track. Every client
    # that plays a YouTube mix uses it to stop a loud single following a
    # quiet album track at twice the apparent volume.
    audio_config = (data.get('playerConfig') or {}).get('audioConfig') or {}
    loudness = fmt.get('loudnessDb')
    if loudness is None:
        loudness = audio_config.get('loudnessDb')
    try:
        loudness = float(loudness) if loudness is not None else None
    except (TypeError, ValueError):
        loudness = None
    details = data.get('videoDetails') or {}
    duration = _as_int(details.get('lengthSeconds'))
    if not duration:
        duration = _as_int(fmt.get('approxDurationMs')) // 1000
    return key, {
        'url': url,
        'duration': duration,
        'acodec': acodec,
        'ext': ext,
        'ts': time.time(),
        # Kept for callers that want to age the entry against YouTube's
        # own expiry rather than our fixed TTL.
        'expires': _as_int(streaming.get('expiresInSeconds'), 0),
        'client': key,
        'loudness_db': loudness,
    }, 'OK', None


def resolve(
    video_id: str,
    notes: Optional[dict[str, Any]] = None,
    *,
    prove: bool = True,
) -> Optional[dict[str, Any]]:
    """Return ``{url, duration, acodec, ext, ts}`` for *video_id*, or None.

    None is not an error: it means this fast path did not apply and the
    caller should fall back to the full extractor. *notes*, when given, says
    why: ``network`` the last failure to reach YouTube at all, ``answers``
    what the clients that did answer said.

    The clients race. The one most likely to work goes first, alone, so a
    healthy song costs one request. If it has not answered shortly, or could
    not be reached, it is asked again on a new connection (what is stuck is
    usually the connection, not YouTube); and whenever a client says no, the
    next is asked at once. The first good address wins, and those that said
    no while it did are set aside for a while (see _health).

    Without *prove* the caller fetches the address next, so a client whose
    addresses have been serving music is not made to test this one first.
    """

    started = time.perf_counter()
    if notes is None:
        notes = {}
    answers: list[str] = notes.setdefault('answers', [])
    visitor = _visitor_data()
    waiting = deque(_race_order())
    if not waiting:
        return None
    lead = waiting[0]
    hedged = False
    running: set[cf.Future] = set()
    trusted = _trusted() if not prove else set()
    said_no: dict[str, str] = {}

    def launch(key: str) -> None:
        running.add(_RACE.submit(_attempt, key, video_id, visitor, key not in trusted))

    launch(waiting.popleft())
    deadline = started + _RACE_BUDGET
    # Longer each time nothing has come: on a slow line, a new client asked
    # every moment was five answers coming down it at once, and each slower for
    # the others.
    patience = _RACE_AFTER
    while running:
        left = deadline - time.perf_counter()
        if left <= 0:
            # Nobody answered in all that time, and the slow way has the same
            # line to work with.
            if not answers:
                notes['network'] = notes.get('network') or TimeoutError('no answer in time')
            break
        more_to_ask = bool(waiting) or not hedged
        done, running = cf.wait(
            running,
            timeout=min(patience, left) if more_to_ask else left,
            return_when=cf.FIRST_COMPLETED,
        )
        if not done:
            if left <= patience:
                continue  # that was the last of the time, not a reason to ask more
            # Nothing yet: another goes alongside it.
            patience *= 2
            if not hedged:
                hedged = True
                launch(lead)
            elif waiting:
                launch(waiting.popleft())
            continue
        unreachable = False
        for future in done:
            key, entry, status, failure = future.result()
            if entry is not None:
                _note_good(key)
                for other in said_no:
                    if other != key:
                        _note_no(other)
                logger.info(
                    'innertube resolved {} via {} in {:.0f} ms',
                    video_id, key, (time.perf_counter() - started) * 1000,
                )
                _recheck_behind(video_id, visitor)
                return entry
            if failure is not None:
                notes['network'] = failure
                unreachable = True
            elif status:
                answers.append(status)
                said_no[key] = status
        if unreachable:
            # The connection kept may be as dead as this one.
            netpool.drop_idle()
            if not hedged:
                hedged = True
                launch(lead)
                continue
        if waiting:
            launch(waiting.popleft())
    if answers:
        logger.debug('innertube gave up on {} ({}), falling back', video_id, answers)
    # Told to prove it is a person by every client that answered: that is
    # about the marker sent, so a new one, and once more from the top.
    if answers and all(a == BOT_CHECK for a in answers) and not notes.get('renewed'):
        fresh = _renew_visitor(visitor)
        if fresh:
            notes['renewed'] = True
            answers.clear()
            return resolve(video_id, notes, prove=prove)
    for key in said_no:
        _note_no(key, song=video_id)
    return None

"""What the site reads from outside: the signed files as copies fetch them
(from the live host first, and from GitHub), which versions the live host
serves (v.json), the releases and their download counts, and the rooms
relay.

Every address is fixed by the settings; nothing typed on the site becomes
a URL. Answers are kept for a short while, so a busy dashboard does not ask
every time.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import urllib.error
import urllib.request
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from . import livefile
from .config import Settings

log = logging.getLogger('control')

USER_AGENT = 'Dannify-control'
MAX_BYTES = 2 * 1024 * 1024


class FetchError(Exception):
    pass


def fetch(url: str, headers: Optional[dict[str, str]] = None, timeout: float = 12.0) -> tuple[int, bytes]:
    """(status, body) for a GET; 4xx and 5xx are answers too. FetchError
    when nothing answered (its message never holds the address)."""

    request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT, **(headers or {})})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read(MAX_BYTES)
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read(MAX_BYTES)
        except Exception:
            body = b''
        return exc.code, body
    except Exception as exc:
        raise FetchError(type(exc).__name__) from None


def post(url: str, timeout: float = 15.0) -> int:
    """POST with an empty body: the status. FetchError when nothing
    answered. For the live host's deploy hook, whose address is a secret:
    it is never put in a message or a log."""

    request = urllib.request.Request(url, data=b'', method='POST', headers={'User-Agent': USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except Exception as exc:
        raise FetchError(type(exc).__name__) from None


Fetch = Callable[..., tuple[int, bytes]]
Post = Callable[..., int]


@dataclass
class Source:
    """One place a file was read from, for the overview."""

    name: str
    which: str  # 'main' or 'control'
    version: int = 0
    believed: bool = False
    found: bool = False
    error: str = ''


@dataclass
class Snapshot:
    """The files as copies see them, and what they add up to."""

    main: livefile.LiveFile
    control: livefile.LiveFile
    fields: dict[str, Any]
    decided_by: str
    trusted_keys: tuple[str, ...]
    site_key: str
    fetched_at: float
    errors: list[str] = field(default_factory=list)
    sources: list[Source] = field(default_factory=list)
    highest: int = 0

    @property
    def ok(self) -> bool:
        return not self.errors

    @property
    def site_believed(self) -> bool:
        return self.site_key in self.trusted_keys

    @property
    def next_version(self) -> int:
        return max(livefile.next_version(self.main, self.control), self.highest + 1)


def push_to_hub(ws_url: str, token: str, kind: str, version: int, raw: bytes, sig: str,
                timeout: float = 10.0) -> tuple[str, int, str]:
    """Hand a signed file to the hub (the rooms relay), which passes it to
    every app on the line at once: ``(state, apps reached, why)``, state
    'sent', 'asleep' (nobody is on the line, so nobody to tell: the hub
    takes the file from the live host when it wakes) or 'failed'."""

    import base64

    from websockets.exceptions import WebSocketException
    from websockets.sync.client import connect

    try:
        with connect(ws_url, open_timeout=timeout, close_timeout=3, user_agent_header='Dannify control') as ws:
            ws.send(json.dumps({'t': 'owner', 'token': token}))
            if not json.loads(ws.recv(timeout)).get('ok'):
                return 'failed', 0, 'the hub did not take the token (ROOMS_STATS_TOKEN differs)'
            ws.send(json.dumps({'t': 'push', 'kind': kind, 'version': version,
                                'raw': base64.b64encode(raw).decode('ascii'),
                                'sig': base64.b64encode(sig.encode('ascii')).decode('ascii')}))
            answer = json.loads(ws.recv(timeout))
    except (OSError, TimeoutError, WebSocketException, ValueError) as exc:
        return 'asleep', 0, f'no answer in {int(timeout)} s ({type(exc).__name__})'
    if answer.get('t') == 'pushed':
        return 'sent', int(answer.get('to') or 0), ''
    if answer.get('code') == 'older':
        return 'sent', 0, 'the hub had it already'
    return 'failed', 0, f"the hub answered {answer.get('code') or answer.get('t')}"


class Sources:
    FILES_FOR = 20
    RELEASES_FOR = 600
    ROOMS_FOR = 60
    LIVE_FOR = 10

    def __init__(self, settings: Settings, clock: Callable[[], float] = time.time, get: Fetch = fetch,
                 send: Post = post, push: Optional[Callable[..., tuple[str, int, str]]] = None) -> None:
        self.settings = settings
        self.clock = clock
        self.get = get
        self.send = send
        self.push = push or push_to_hub
        self.site_key = livefile.public_hex(settings.signing_key)
        self._cache: dict[str, tuple[float, Any]] = {}
        # The newest of each file this site has seen for sure (published
        # itself, or read through git): caches in front of the files must not
        # make the site forget.
        self._known: dict[str, tuple[bytes, str]] = {}
        # v.json: each value and when this site first saw it.
        self.live_seen: dict[str, tuple[int, float]] = {}
        # The relay's answers over time, for the overview's line.
        self.rooms_samples: deque = deque(maxlen=60)
        # Apps on the hub's line over time.
        self.apps_samples: deque = deque(maxlen=60)

    def _raw_url(self, branch: str, path: str) -> str:
        return f'https://raw.githubusercontent.com/{self.settings.public_repo}/{branch}/{path}'

    def _live_url(self, path: str) -> str:
        return f'{self.settings.live_site}/{path}'

    def _cached(self, key: str, ttl: float) -> Any:
        hit = self._cache.get(key)
        if hit and self.clock() - hit[0] < ttl:
            return hit[1]
        return None

    def _keep(self, key: str, value: Any) -> Any:
        self._cache[key] = (self.clock(), value)
        return value

    def forget(self, *keys: str) -> None:
        for key in keys or tuple(self._cache):
            self._cache.pop(key, None)

    def remember(self, which: str, raw: bytes, signature: str) -> None:
        """A file seen for sure ('main' or 'control'): kept when newer."""

        if not raw:
            return
        old = self._known.get(which)
        if old is None or _version_of(raw) >= _version_of(old[0]):
            self._known[which] = (raw, signature)
        self.forget('files')

    def known(self, which: str) -> tuple[bytes, str]:
        return self._known.get(which, (b'', ''))

    # --- The files --------------------------------------------------------------

    def _pair(self, url: str) -> tuple[bytes, str]:
        """A file and its signature: (b'', '') when not there."""

        bust = f'?t={int(self.clock())}' if url.startswith(self.settings.live_site) else ''
        status, raw = self.get(url + bust, {'Cache-Control': 'no-cache'})
        if status == 404:
            return b'', ''
        if status != 200:
            raise FetchError(f'HTTP {status}')
        status, sig = self.get(url + livefile.SIGNATURE_SUFFIX + bust, {'Cache-Control': 'no-cache'})
        if status == 404:
            return raw[: livefile.MAX_BYTES], ''
        if status != 200:
            raise FetchError(f'HTTP {status}')
        return raw[: livefile.MAX_BYTES], sig.decode('utf-8', 'replace')[:4096]

    def _places(self) -> list[tuple[str, str, str]]:
        """(name, which file, address) of every place a copy reads."""

        host = self.settings.live_site.split('://', 1)[-1]
        return [
            (f'Live host ({host})', 'main', self._live_url('live.json')),
            ('GitHub, main', 'main', self._raw_url('main', livefile.PATH)),
            (f'Live host ({host})', 'control', self._live_url('control/live.json')),
            (f'GitHub, {self.settings.control_branch} branch', 'control',
             self._raw_url(self.settings.control_branch, livefile.PATH)),
        ]

    def snapshot_now(self) -> Snapshot:
        found: dict[str, list[tuple[str, bytes, str]]] = {'main': [], 'control': []}
        sources: list[Source] = []
        failures = {'main': 0, 'control': 0}
        places = self._places()

        def one(url: str):
            try:
                return self._pair(url)
            except FetchError as exc:
                return exc

        # The four places at once: a cold overview waits for the slowest, not the sum.
        with ThreadPoolExecutor(max_workers=len(places)) as pool:
            answers = list(pool.map(one, [url for _, _, url in places]))
        for (name, which, _), answer in zip(places, answers):
            if isinstance(answer, FetchError):
                sources.append(Source(name, which, error=str(answer)))
                failures[which] += 1
                continue
            found[which].append((name, *answer))
        for which in ('main', 'control'):
            raw, sig = self._known.get(which, (b'', ''))
            if raw:
                found[which].append(('kept here', raw, sig))

        mains = [(name, livefile.read_main(raw, sig)) for name, raw, sig in found['main']]
        main = _best([f for _, f in mains])
        controls = [(name, livefile.read_control(raw, sig, main)) for name, raw, sig in found['control']]
        ctl = _best([f for _, f in controls])
        for which, items in (('main', mains), ('control', controls)):
            for name, f in items:
                if name != 'kept here':
                    sources.append(Source(name, which, version=f.version, believed=f.believed, found=f.found))
        errors = []
        if failures['main'] == 2:
            errors.append('The release key’s file could not be read from the live host or from GitHub.')
        if failures['control'] == 2:
            errors.append('The control file could not be read from the live host or from GitHub.')
        highest = max([0] + [f.version for _, f in mains + controls])
        fields, decided = livefile.effective(main, ctl)
        sources.sort(key=lambda s: 0 if s.which == 'main' else 1)
        return Snapshot(
            main=main, control=ctl, fields=fields, decided_by=decided, trusted_keys=livefile.trusted_keys(main),
            site_key=self.site_key, fetched_at=self.clock(), errors=errors, sources=sources, highest=highest,
        )

    async def snapshot(self) -> Snapshot:
        hit = self._cached('files', self.FILES_FOR)
        if hit is not None:
            return hit
        found = await asyncio.to_thread(self.snapshot_now)
        return self._keep('files', found) if found.ok else found

    def snapshot_cached(self) -> Optional[Snapshot]:
        return self._cached('files', self.FILES_FOR)

    def site_control_now(self, extra: Optional[list[tuple[bytes, str]]] = None) -> tuple[bytes, str, int, list[str]]:
        """The newest control file signed with this site's own key, from
        the live host, the public control branch and *extra* (the state
        repository's history): (raw, signature, version, the places not
        reached). Version 0 when there is none."""

        best: tuple[bytes, str, int] = (b'', '', 0)
        missed = []
        for name, which, url in self._places():
            if which != 'control':
                continue
            try:
                raw, sig = self._pair(url)
            except FetchError as exc:
                missed.append(f'{name}: {exc}')
                continue
            version = livefile.signed_by(self.site_key, raw, sig) if raw else 0
            if version > best[2]:
                best = (raw, sig, version)
        for raw, sig in list(extra or []) + [self._known.get('control', (b'', ''))]:
            version = livefile.signed_by(self.site_key, raw, sig) if raw else 0
            if version > best[2]:
                best = (raw, sig, version)
        return best[0], best[1], best[2], missed

    # --- What the live host serves (v.json) ---------------------------------

    def live_versions_now(self) -> Optional[dict[str, int]]:
        """{'base': n, 'control': m, 'support': s} as the live host says now
        (past any cache), or None when it did not answer."""

        url = self._live_url('v.json') + f'?t={int(self.clock() * 1000)}'
        try:
            status, body = self.get(url, {'Cache-Control': 'no-cache'}, timeout=8)
        except FetchError:
            return None
        if status != 200:
            return None
        try:
            data = json.loads(body.decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            return None
        if not isinstance(data, dict):
            return None
        out = {}
        for key in ('base', 'control', 'support', 'lyrics'):
            value = data.get(key)
            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                out[key] = value
        now = self.clock()
        for key, value in out.items():
            if self.live_seen.get(key, (None,))[0] != value:
                self.live_seen[key] = (value, now)
        self._keep('live', out)
        return out

    async def live_versions(self) -> Optional[dict[str, int]]:
        hit = self._cached('live', self.LIVE_FOR)
        if hit is not None:
            return hit or None
        found = await asyncio.to_thread(self.live_versions_now)
        self._keep('live', found or {})
        return found

    # --- Releases -------------------------------------------------------------

    def releases_now(self) -> Optional[list[dict[str, Any]]]:
        url = f'https://api.github.com/repos/{self.settings.public_repo}/releases?per_page=20'
        try:
            status, body = self.get(url, {'Accept': 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28'})
        except FetchError:
            return None
        if status != 200:
            return None
        try:
            data = json.loads(body.decode('utf-8'))
        except ValueError:
            return None
        if not isinstance(data, list):
            return None
        out = []
        for item in data:
            if not isinstance(item, dict) or item.get('draft'):
                continue
            assets = [
                {
                    'name': str(a.get('name') or '')[:200],
                    'downloads': _count(a.get('download_count')),
                    'size': _count(a.get('size')),
                    'platform': platform_of(str(a.get('name') or '')),
                }
                for a in (item.get('assets') or []) if isinstance(a, dict)
            ]
            out.append({
                'tag_name': str(item.get('tag_name') or '')[:100],
                'name': str(item.get('name') or '')[:200],
                'prerelease': bool(item.get('prerelease')),
                'published_at': str(item.get('published_at') or '')[:40],
                'assets': assets,
            })
        return out

    async def releases(self) -> Optional[list[dict[str, Any]]]:
        hit = self._cached('releases', self.RELEASES_FOR)
        if hit is not None:
            return hit
        found = await asyncio.to_thread(self.releases_now)
        return self._keep('releases', found) if found is not None else None

    def releases_cached(self) -> Optional[list[dict[str, Any]]]:
        return self._cached('releases', self.RELEASES_FOR)

    # --- The rooms relay ------------------------------------------------------

    def rooms_now(self) -> dict[str, Any]:
        url = f'{self.settings.rooms_url}/stats'
        started = time.perf_counter()
        try:
            status, body = self.get(url, {'Authorization': f'Bearer {self.settings.rooms_stats_token}'}, timeout=8)
        except FetchError:
            return {'up': False, 'why': 'not answering (on Render’s free plan it sleeps when nobody uses it, and wakes in about a minute)'}
        took = int((time.perf_counter() - started) * 1000)
        if status == 401:
            return {'up': True, 'ms': took, 'why': 'the relay refused the stats token: set the same ROOMS_STATS_TOKEN on both'}
        if status != 200:
            return {'up': False, 'why': f'answered HTTP {status}'}
        try:
            data = json.loads(body.decode('utf-8'))
        except ValueError:
            return {'up': True, 'ms': took, 'why': 'up, but its counts are off: set ROOMS_STATS_TOKEN on the relay too'}
        if not isinstance(data, dict):
            return {'up': True, 'ms': took, 'why': 'up, but it gave no counts'}
        counts = {k: data.get(k) for k in ('rooms', 'people', 'away')}
        if not all(isinstance(v, int) and not isinstance(v, bool) and v >= 0 for v in counts.values()):
            return {'up': True, 'ms': took, 'why': 'up, but its counts make no sense'}
        now = self.clock()
        self.rooms_samples.append((now, counts['people'], counts['rooms']))
        out: dict[str, Any] = {'up': True, 'ms': took, **counts, 'at': now}
        apps = _apps(data.get('apps'))
        if apps is not None:
            out['apps'] = apps
            out['applied'] = _applied(data.get('applied'))
            out['latest'] = {k: v for k, v in (data.get('latest') or {}).items()
                             if k in _KINDS and _count(v) == v and v > 0} if isinstance(data.get('latest'), dict) else {}
            self.apps_samples.append((now, apps['online']))
        out['faults'] = _faults(data.get('faults'))
        return out

    async def rooms(self, within: Optional[float] = None) -> dict[str, Any]:
        """The relay's counts, asked again when the last answer is older
        than *within* seconds (a minute unless said)."""

        hit = self._cached('rooms', self.ROOMS_FOR if within is None else within)
        if hit is not None:
            return hit
        return self._keep('rooms', await asyncio.to_thread(self.rooms_now))

    def rooms_cached(self) -> Optional[dict[str, Any]]:
        return self._cached('rooms', self.ROOMS_FOR)


def _best(files: list[livefile.LiveFile]) -> livefile.LiveFile:
    """The newest believed file, else the newest found, else none."""

    believed = [f for f in files if f.believed]
    if believed:
        return max(believed, key=lambda f: f.version)
    there = [f for f in files if f.found]
    return max(there, key=lambda f: f.version) if there else livefile.LiveFile()


def _count(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


# What the hub says about the apps on its line, read strictly: names it may
# give, at most so many of each, counts that are whole and not negative.
_KINDS = ('control', 'base', 'support')
_PLATFORM_KEY = re.compile(r'^[a-z0-9_-]{1,20}\Z')
_APP_VERSION_KEY = re.compile(r'^\d{1,3}(\.\d{1,4}){1,3}\Z')
_APPLIED_VERSION = re.compile(r'^[1-9]\d{0,11}\Z')
MAX_COUNT = 10_000_000


def _counted(found: Any, key: re.Pattern, most: int) -> dict[str, int]:
    out: dict[str, int] = {}
    if not isinstance(found, dict):
        return out
    for name, value in found.items():
        if isinstance(name, str) and key.match(name) and _count(value) == value and value <= MAX_COUNT:
            out[name] = value
        if len(out) >= most:
            break
    return out


def _apps(found: Any) -> Optional[dict[str, Any]]:
    """``{online, platforms, versions}``; None when the hub gave none (one
    from before 5.0) or the count makes no sense."""

    if not isinstance(found, dict):
        return None
    online = found.get('online')
    if _count(online) != online or online > MAX_COUNT:
        return None
    return {'online': online, 'platforms': _counted(found.get('platforms'), _PLATFORM_KEY, 12),
            'versions': _counted(found.get('versions'), _APP_VERSION_KEY, 40)}


def _applied(found: Any) -> dict[str, dict[int, int]]:
    """Of each kind of file, how many apps applied each version."""

    out: dict[str, dict[int, int]] = {}
    if not isinstance(found, dict):
        return out
    for kind in _KINDS:
        by_version = _counted(found.get(kind), _APPLIED_VERSION, 12)
        if by_version:
            out[kind] = {int(v): n for v, n in by_version.items()}
    return out


_FAULT_SIG = re.compile(r'^[0-9a-f]{16}\Z')


def _faults(found: Any) -> list[dict[str, Any]]:
    """The errors apps met, as the hub counts them (most copies first):
    each ``{kind, msg, at, count, apps, versions, platforms, first, last}``,
    only what is well formed."""

    out: list[dict[str, Any]] = []
    for row in found[:40] if isinstance(found, list) else []:
        if not isinstance(row, dict) or not isinstance(row.get('sig'), str) or not _FAULT_SIG.match(row['sig']):
            continue
        count, apps, first, last = (row.get(k) for k in ('count', 'apps', 'first', 'last'))
        if not all(_count(v) == v for v in (count, apps, first, last)) or row.get('kind') not in ('py', 'js', 'kt'):
            continue
        out.append({
            'kind': row['kind'], 'msg': str(row.get('msg') or '')[:200], 'at': str(row.get('at') or '')[:120],
            'count': count, 'apps': apps, 'first': first, 'last': last,
            'versions': _counted(row.get('versions'), _APP_VERSION_KEY, 20),
            'platforms': _counted(row.get('platforms'), _PLATFORM_KEY, 12),
        })
    return out


# The hub answered, but counts no apps (one from before 5.0).
NO_COUNTS = (-1, -1)


def confirmed(stats: Optional[dict[str, Any]], version: int, kind: str = 'control') -> Optional[tuple[int, int]]:
    """(apps that applied *version* or a newer one, apps online now), from
    the hub's counts; NO_COUNTS when it counts no apps; None when it did not
    answer. The first can be higher than the second for a while: an app
    that applied it and then went away is still counted."""

    if not stats or not version:
        return None
    if 'apps' not in stats:
        return NO_COUNTS if 'rooms' in stats else None
    applied = (stats.get('applied') or {}).get(kind) or {}
    return sum(n for v, n in applied.items() if v >= version), stats['apps']['online']


_PLATFORM_MARKS = (
    ('android', re.compile(r'\.apk$|android', re.I)),
    ('windows', re.compile(r'\.(exe|msi|msix|appx)$|windows|win64|win32', re.I)),
    ('macos', re.compile(r'\.(dmg|pkg)$|macos|darwin', re.I)),
    ('linux', re.compile(r'\.(appimage|deb|rpm|flatpak|snap)$|linux|\.tar\.(gz|xz)$', re.I)),
)


def platform_of(name: str) -> str:
    """Which platform a release file is for ('' for signatures and the rest)."""

    if name.endswith(('.dsig', '.sig', '.sha256', '.txt', '.json', '.yml', '.yaml', '.blockmap')):
        return ''
    for platform, pattern in _PLATFORM_MARKS:
        if pattern.search(name):
            return platform
    return ''


def _version_of(raw: bytes) -> int:
    try:
        version = json.loads(raw.decode('utf-8')).get('version')
    except (ValueError, UnicodeDecodeError, AttributeError):
        return 0
    return version if isinstance(version, int) and not isinstance(version, bool) and version > 0 else 0

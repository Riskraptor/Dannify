"""Update checks against GitHub releases, and getting a new version ready.

An installed Dannify (see layout.py) updates without ever touching a file
that is in use. The new version is assembled next to the running one, in
app-next: every file that did not change is hard-linked from the running
copy (no download, no extra disk space), and only the files that changed are
pulled out of the release's package archive with HTTP range requests. Once
every file checks out against the release's list, a marker is written and
the folder is renamed into place in one step. The launcher swaps it in at
the next start, or straight away for "restart to update".

A copy that is not installed that way (run from source, or copied somewhere
by hand) cannot do that, and downloads the installer instead.

Linux and macOS update the whole app at once: the Linux package installs a
new .deb (the system asks for the password), the macOS app swaps in a new
Dannify.app. Each platform only ever looks at its own files in a release,
and each file is signed as what it is (see release_assets.py).

Point it at your repository with ``DANNIFY_UPDATE_REPO=owner/name`` (or edit
``DEFAULT_REPO``). Nothing here needs a token: public releases only.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from loguru import logger

from . import fetcher, layout, osenv, release_assets, signing

# Releases live on Dannify's own repository, which is public. Up to 4.6.1
# they came from a separate one, dannify-releases, while the source was
# private; 4.6.2 was published on both so every copy could find its way here.
# The repository moved from DANIELMWENDWA9451 to Riskraptor in October 2026.
# GitHub sends requests for the old name on to the new one, which is how
# 4.9.0 and older find their updates; this version asks the new name
# directly, so nothing depends on that forwarding lasting.
DEFAULT_REPO = 'Riskraptor/Dannify'
# Where About sends people: the page the builds are on.
SITE_URL = 'https://github.com/Riskraptor/Dannify/releases'
CHECK_TTL = 60 * 60 * 6  # re-check at most every 6 hours
# A refused check (GitHub's limit is 60 an hour per address, shared by
# everyone behind the same router) is not retried for this long.
RATE_LIMIT_HOLD = 30 * 60
_USER_AGENT = 'Dannify-Updater'
# Every release from 4.15.0 carries a description of itself under this name
# (packaging/publish.ps1). It is fetched like any download, from
# /releases/latest/download/, which GitHub's 60-an-hour limit does not touch.
LATEST_NAME = 'latest.json'
# What every release is signed with (see signing.py and
# packaging/release_key.py). The private half stays on the release machine.
# Every release from 4.7.0 on is signed; a copy with this key refuses any
# update that is not. Releases up to 4.6.2 were not signed, which is fine:
# this check only ever applies to what comes after the copy doing it.
#
# The second key. 4.7.0 and 4.8.0 were signed with the first (987db4ce…),
# whose private half was lost with the machine it was on. Copies of those
# two versions trust only that one, so they cannot take a later release by
# themselves: it has to be installed over them by hand, once.
PUBLIC_KEY = 'e6946c1597fd9f26d2c0f87da91a5cf06e318ef92af3bca9899b72c8f905f5b8'

_lock = threading.Lock()
_cache: dict[str, Any] = {'at': 0.0, 'result': None, 'tried': 0.0}
# "Check now" pressed again and again (a log showed fourteen in three
# minutes) is answered from the last check for this long.
FORCE_GAP = 20
_settings: dict[str, Any] = {'repo': '', 'channel': 'stable'}
_stage_lock = threading.Lock()


def init(data_dir: Path) -> None:
    """Read ``updates.json`` from the data folder (all keys optional).

    ``{"repo": "you/your-fork", "channel": "stable"}`` is enough to point the
    updater at your own GitHub releases without rebuilding the app. The
    ``DANNIFY_UPDATE_REPO`` environment variable still wins over the file.
    """

    from .support import config_paths

    for path in config_paths(data_dir, 'updates.json'):
        try:
            stored = json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(stored, dict):
                continue
            value = str(stored.get('repo') or '').strip('/ ')
            if value:
                _settings['repo'] = value
            channel = str(stored.get('channel') or '').strip().lower()
            if channel in ('stable', 'prerelease'):
                _settings['channel'] = channel
        except FileNotFoundError:
            continue
        except Exception:
            logger.opt(exception=True).debug('Could not read {}', path)
    logger.debug('Update channel {} on {}', _settings['channel'], repo())


def repo() -> str:
    # A shipped copy updates from where it was built to, or from where the
    # signed live file moves it (control.py), and nowhere else: a variable
    # or a file on the machine pointing it at another repository would have
    # it install whatever that one offered.
    import sys

    from . import control

    moved = control.update_repo()
    if getattr(sys, 'frozen', False):
        return moved or DEFAULT_REPO
    return (
        os.getenv('DANNIFY_UPDATE_REPO') or _settings['repo'] or moved or DEFAULT_REPO
    ).strip('/ ')


def site_url() -> str:
    """The page people are sent to for a new version by hand."""

    from . import control

    page = control.update_page()
    if page:
        return page
    here = repo()
    return SITE_URL if here == DEFAULT_REPO else f'https://github.com/{here}/releases'


def _api_base() -> str:
    # Tests point the updater at a release server on this machine. Nothing
    # else is accepted, so the variable cannot send a real copy anywhere.
    override = os.getenv('DANNIFY_UPDATE_API', '').strip().rstrip('/')
    if re.match(r'^http://(127\.0\.0\.1|localhost)(:\d+)?(/|$)', override):
        return override
    return 'https://api.github.com'


_SEMVER = re.compile(r'^\s*[vV]?(\d+(?:\.\d+)*)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]*)?\s*$')


def _version_key(value: str) -> tuple:
    """Ordering for versions, prereleases included (semver rules).

    Digits alone used to be compared, so ``4.7.0-beta.2`` read as 4.7.0.2:
    newer than 4.7.0 itself. Someone on the prerelease channel was then never
    offered the final release. A prerelease now sorts before its release, and
    prerelease parts compare numerically where they are numbers.
    """

    text = str(value or '')
    match = _SEMVER.match(text)
    if not match:
        parts = re.findall(r'\d+', text)
        return (tuple(int(p) for p in parts[:4]) or (0,), (1,))
    numbers = [int(p) for p in match.group(1).split('.')][:4]
    numbers += [0] * (4 - len(numbers))
    pre = match.group(2)
    if not pre:
        return (tuple(numbers), (1,))
    ids = tuple((0, int(p), '') if p.isdigit() else (1, 0, p) for p in pre.split('.'))
    return (tuple(numbers), (0,) + ids)


def is_newer(candidate: str, current: str) -> bool:
    return _version_key(candidate) > _version_key(current)


def _require_signatures() -> bool:
    return bool(PUBLIC_KEY)


def _check_signature(kind: str, version: str, digest: str, signature_url: str) -> None:
    """Raise unless the release signed exactly this file.

    The hashes an update is checked against come from the same release as
    the files, so they cannot tell a genuine release from a planted one. The
    signature can: only the release machine holds the key that makes it.
    """

    if not _require_signatures():
        return
    if not signature_url:
        raise RuntimeError(f'the {kind} for {version} is not signed')
    # Every mirror's copy of the signature in turn, until one holds: a mirror
    # that answers with something else (a page of its own, an old copy) is
    # not the end of the update. What is believed is unchanged: only a
    # signature the release key made over exactly this file passes.
    refused = False
    last: Optional[Exception] = None
    for candidate in alternatives(signature_url):
        try:
            _check_asset(candidate)
            text = _get_text(candidate)
        except (urllib.error.URLError, OSError, TimeoutError, ValueError) as exc:
            last = exc
            logger.info('Update signature not fetched from {} ({}); trying the next place', candidate, exc)
            continue
        if signing.verify_release(PUBLIC_KEY, kind, version, digest, text):
            return
        refused = True
        logger.info('Update signature from {} does not hold; trying the next place', candidate)
    if refused or last is None:
        raise RuntimeError(f'the {kind} for {version} has a bad signature')
    raise last


# --- The signed update manifest (5.0) ----------------------------------------
# One file says what the newest release is, what files it has (size and
# hash) and where they may be fetched (``mirrors``): signed with the release
# key, valid until ``expires``, and asked of several hosts in turn, GitHub's
# copy last, so an update is found and fetched with GitHub down. A host only
# hands the file on: what is believed is the signature, and every file the
# manifest names is still checked against its own signature as before.
MANIFEST_NAME = 'update.json'
MANIFEST_KIND = 'update'
# The website moved to its own domain on 2026-10-28; its first address
# still answers (5.0.0 asks only there).
MANIFEST_HOSTS = ('https://dannify-live.onrender.com/', 'https://dannify.kavangi.co.ke/', 'https://dannify-app.vercel.app/')
# The mirrors the last believed manifest named, in order: files of its
# release are fetched from the first that answers.
_mirror_bases: list[str] = []
_SAFE_NAME = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._+-]{0,120}$')


# A connection that failed on the way (not an answer from the server) is
# tried once more after this long: a phone's network stumbles now and then.
AGAIN_AFTER = 1.5


def _open(request: urllib.request.Request, timeout: float) -> Any:
    try:
        return urllib.request.urlopen(request, timeout=timeout)
    except urllib.error.HTTPError:
        raise
    except (urllib.error.URLError, ConnectionError, TimeoutError) as exc:
        logger.info('No answer from {} ({}); asking once more', request.full_url, exc)
        time.sleep(AGAIN_AFTER)
        return urllib.request.urlopen(request, timeout=timeout)


def _get_bytes(url: str, limit: int = 512 * 1024) -> bytes:
    request = urllib.request.Request(url, headers={'User-Agent': _USER_AGENT, 'Cache-Control': 'no-cache'})
    with _open(request, 15) as response:
        return response.read(limit)


def accept_manifest(raw: bytes, signature: str, public_hex: str, now: float) -> Optional[dict[str, Any]]:
    """What a manifest says, when *signature* is the release key's over
    exactly *raw*, it has not expired, and everything in it is well formed;
    else None."""

    try:
        data = json.loads(raw.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    version, tag, expires = data.get('version'), data.get('tag'), data.get('expires')
    files, mirrors = data.get('files'), data.get('mirrors')
    if not (isinstance(version, str) and _SEMVER.match(version)) or not isinstance(tag, str):
        return None
    if tag.lstrip('vV') != version:
        return None
    if not isinstance(expires, (int, float)) or isinstance(expires, bool) or expires <= now:
        return None
    if not isinstance(files, list) or not files or not isinstance(mirrors, list) or not mirrors:
        return None
    for item in files:
        if not isinstance(item, dict) or not _SAFE_NAME.match(str(item.get('name') or '')):
            return None
        size, digest = item.get('size'), item.get('sha256')
        if not isinstance(size, int) or isinstance(size, bool) or size < 0:
            return None
        if not (isinstance(digest, str) and re.fullmatch(r'[0-9a-f]{64}', digest)):
            return None
    for base in mirrors:
        if not (isinstance(base, str) and base.startswith('https://') and base.endswith('/') and len(base) < 300):
            return None
    if not signing.verify_release(public_hex, MANIFEST_KIND, version, hashlib.sha256(raw).hexdigest(), signature):
        return None
    return data


def _manifest_urls() -> list[str]:
    return [base + MANIFEST_NAME for base in MANIFEST_HOSTS] + [
        f'{_web_base()}/{repo()}/releases/latest/download/{MANIFEST_NAME}'
    ]


def _from_manifest() -> dict[str, Any]:
    """The newest release as its signed manifest describes it, from the
    first host whose copy is believed; the same shape as the API's."""

    if not _require_signatures():
        raise ValueError('no release key to check a manifest with')
    if _api_base().startswith('http://'):
        raise ValueError('a stand-in release server: no manifest hosts')
    now = time.time()
    for url in _manifest_urls():
        try:
            raw = _get_bytes(url)
            signature = _get_bytes(url + signing.SIGNATURE_SUFFIX, 4096).decode('ascii', 'replace').strip()
        except Exception as exc:  # noqa: BLE001  (the next host may answer)
            logger.info('Update manifest: {} did not answer ({})', url, exc)
            continue
        found = accept_manifest(raw, signature, PUBLIC_KEY, now)
        if found is None:
            logger.info('Update manifest at {} was not believed', url)
            continue
        bases = [str(base) for base in found['mirrors']]
        _mirror_bases[:] = bases
        return {
            'tag_name': found['tag'],
            'name': f"Dannify {found['version']}",
            'body': str(found.get('notes') or ''),
            'html_url': str(found.get('page') or f"https://github.com/{repo()}/releases/tag/{found['tag']}"),
            'published_at': str(found.get('published') or ''),
            'assets': [
                {'name': item['name'], 'size': item['size'], 'sha256': item['sha256'],
                 'browser_download_url': bases[0] + urllib.parse.quote(item['name'])}
                for item in found['files']
            ],
        }
    raise ValueError('no update manifest was believed')


def alternatives(url: str) -> list[str]:
    """*url*, then the same file on every other mirror the believed
    manifest named."""

    name = str(url).rsplit('/', 1)[-1]
    out = [str(url)]
    for base in _mirror_bases:
        other = base + name
        if other not in out:
            out.append(other)
    return out


def _first_answer(url: str, fetch: Callable[[str], Any]) -> Any:
    """What *fetch* gets from *url*, or from the next mirror when it fails."""

    last: Optional[Exception] = None
    for candidate in alternatives(url):
        try:
            _check_asset(candidate)
            return fetch(candidate)
        except (urllib.error.URLError, OSError, TimeoutError, ValueError) as exc:
            last = exc
            logger.info('Update file not fetched from {} ({}); trying the next place', candidate, exc)
    raise last if last is not None else RuntimeError(f'nowhere to fetch {url}')


class RateLimited(RuntimeError):
    """GitHub said no more checks for now; ``hold`` is how long to wait (s)."""

    def __init__(self, hold: float) -> None:
        super().__init__('rate_limited')
        self.hold = hold


# The last answer to each address and its ETag. Asking again with
# If-None-Match costs nothing when nothing changed: GitHub answers 304 and
# does not count it against the 60 an hour an address is allowed.
_conditional: dict[str, tuple[str, Any]] = {}


def _rate_limit_hold(headers: Any) -> Optional[float]:
    if headers is None:
        return None
    remaining = str(headers.get('X-RateLimit-Remaining') or '').strip()
    retry_after = str(headers.get('Retry-After') or '').strip()
    if retry_after.isdigit():
        return float(min(int(retry_after), 6 * 3600))
    if remaining != '0':
        return None
    reset = str(headers.get('X-RateLimit-Reset') or '').strip()
    if reset.isdigit():
        return float(max(60, min(int(reset) - time.time(), 6 * 3600)))
    return float(RATE_LIMIT_HOLD)


def _get(url: str) -> Any:
    headers = {
        'Accept': 'application/vnd.github+json',
        'User-Agent': _USER_AGENT,
    }
    known = _conditional.get(url)
    if known:
        headers['If-None-Match'] = known[0]
    request = urllib.request.Request(url, headers=headers)
    try:
        with _open(request, 12) as response:
            data = json.loads(response.read().decode('utf-8'))
            etag = response.headers.get('ETag') if response.headers else None
            if etag:
                _conditional[url] = (etag, data)
            return data
    except urllib.error.HTTPError as exc:
        if exc.code == 304 and known:
            return known[1]
        if exc.code in (403, 429):
            hold = _rate_limit_hold(exc.headers)
            if hold is not None or exc.code == 429:
                raise RateLimited(hold if hold is not None else RATE_LIMIT_HOLD) from exc
        raise


def _get_text(url: str) -> str:
    request = urllib.request.Request(url, headers={'User-Agent': _USER_AGENT})
    with _open(request, 30) as response:
        return response.read().decode('utf-8')


def _web_base() -> str:
    """Where the release pages and files are: github.com, or the test server."""

    api = _api_base()
    return api if api.startswith('http://') else 'https://github.com'


def _download_url(tag: str, name: str) -> str:
    return f'{_web_base()}/{repo()}/releases/download/{urllib.parse.quote(tag)}/{urllib.parse.quote(name)}'


def _from_api() -> dict[str, Any]:
    """The latest release from GitHub's API: everything about it, but only 60
    times an hour for each address, and a whole mobile network can share one."""

    return _get(f'{_api_base()}/repos/{repo()}/releases/latest')


def _from_description() -> dict[str, Any]:
    """The latest release as it describes itself (``LATEST_NAME``): the same
    shape as the API's, fetched like any download, so never refused for being
    asked too often."""

    data = json.loads(_get_text(f'{_web_base()}/{repo()}/releases/latest/download/{LATEST_NAME}'))
    if not isinstance(data, dict) or not data.get('tag_name') or not isinstance(data.get('assets'), list):
        raise ValueError(f'{LATEST_NAME} does not describe a release')
    # A file's hash is taken only from the signed manifest, never from here.
    for item in data['assets']:
        if isinstance(item, dict):
            item.pop('sha256', None)
    return data


def _from_page() -> dict[str, Any]:
    """The latest release from its web page, when nothing else answers: its
    tag from where /releases/latest leads, its files from the list the page
    shows. No notes and no sizes, but enough to update."""

    request = urllib.request.Request(
        f'{_web_base()}/{repo()}/releases/latest', headers={'User-Agent': _USER_AGENT}, method='HEAD'
    )
    with _open(request, 12) as response:
        landed = response.geturl()
    found = re.search(r'/releases/tag/([^/?#]+)$', landed or '')
    if not found:
        raise ValueError('there is no latest release')
    tag = urllib.parse.unquote(found.group(1))
    page = _get_text(f'{_web_base()}/{repo()}/releases/expanded_assets/{urllib.parse.quote(tag)}')
    names = sorted(set(re.findall(r'/releases/download/' + re.escape(urllib.parse.quote(tag)) + r'/([^"?#/]+)"', page)))
    if not names:
        raise ValueError(f'no files listed for {tag}')
    return {
        'tag_name': tag,
        'name': tag,
        'body': '',
        'html_url': f'https://github.com/{repo()}/releases/tag/{tag}',
        'published_at': '',
        'assets': [
            {'name': urllib.parse.unquote(n), 'size': 0, 'browser_download_url': _download_url(tag, urllib.parse.unquote(n))}
            for n in names
        ],
    }


def _fetch_latest() -> dict[str, Any]:
    if _settings['channel'] == 'prerelease':
        # /latest skips pre-releases, so early adopters read the full list.
        for release in _get(f'{_api_base()}/repos/{repo()}/releases?per_page=10') or []:
            if isinstance(release, dict) and not release.get('draft'):
                return release
        return {}
    # Up to 4.14.1 the API was the only way, and a network that had used up
    # its 60 an hour heard "Could not check for updates" all day. Now the
    # release's own description first, then the API, then the page.
    failures: list[Exception] = []
    for source in (_from_manifest, _from_description, _from_api, _from_page):
        try:
            return source()
        except Exception as exc:  # noqa: BLE001  (the next one may answer)
            failures.append(exc)
            logger.info('Update check: {} did not answer ({}); trying the next way', source.__name__, exc)
    limited = [e for e in failures if isinstance(e, RateLimited)]
    if limited and len(limited) == len(failures):
        raise limited[0]
    raise failures[-1]


# Where a release's files may come from: GitHub's own download hosts, over
# TLS, or the stand-in release server a test runs on this machine. The
# interface used to be able to hand the updater any address at all, and the
# file it fetched was then offered to run as the installer.
_ASSET_HOSTS = (
    'github.com',
    'objects.githubusercontent.com',
    'release-assets.githubusercontent.com',
)


def trusted_asset(url: str) -> bool:
    from urllib.parse import urlsplit

    try:
        parts = urlsplit(str(url or ''))
    except ValueError:
        return False
    if chr(92) in (parts.path or ''):  # a backslash: a second path, on Windows
        return False
    host = (parts.hostname or '').lower()
    if parts.scheme == 'https' and host in _ASSET_HOSTS:
        return True
    # A mirror the signed manifest named, for its release's files.
    if parts.scheme == 'https' and any(str(url).startswith(base) for base in _mirror_bases):
        return True
    base = _api_base()
    return base.startswith('http://') and str(url).startswith(base + '/')


def _check_asset(url: str) -> str:
    if not trusted_asset(url):
        raise RuntimeError(f'refusing to fetch an update from {url!r}')
    return url


def _asset(assets: list, prefix: str, suffix: str) -> str:
    """Find a release asset by name shape."""

    return str(_asset_item(assets, prefix, suffix).get('browser_download_url') or '')


def _asset_item(assets: list, prefix: str, suffix: str) -> dict:
    for item in assets or []:
        name = str(item.get('name', ''))
        if name.startswith(prefix) and name.endswith(suffix):
            return item
    return {}


def _hash_of(item: Optional[dict]) -> str:
    """A file's hash as the signed manifest gives it ('' from anywhere else)."""

    digest = str((item or {}).get('sha256') or '')
    return digest if re.fullmatch(r'[0-9a-f]{64}', digest) else ''


def check(current_version: str, force: bool = False) -> dict[str, Any]:
    """Return ``{available, version, notes, url, download_url, size, ...}``."""

    now = time.time()
    with _lock:
        cached = _cache['result']
        if cached is not None and not force and now - _cache['at'] < CHECK_TTL:
            return cached
        if cached is not None and force and now - _cache['tried'] < FORCE_GAP:
            return cached
        _cache['tried'] = now

    result: dict[str, Any] = {
        'available': False,
        'current': current_version,
        'version': '',
        'notes': '',
        'url': '',
        'download_url': '',
        'size': 0,
        'published_at': '',
        'error': '',
        # The product page. About links here rather than at a repository:
        # nothing in the app should send anyone looking for source code.
        'site_url': site_url(),
        # What an installed copy updates from: every file's hash, and an
        # archive to take the changed ones out of.
        'package_manifest_url': '',
        'package_url': '',
        'managed': layout.managed(),
        # What the downloaded file is signed as: 'installer' for the Windows
        # setup, the platform's own kind elsewhere.
        'installer_kind': release_assets.WINDOWS_INSTALLER,
        # Whether this copy can install the update itself (an installed
        # Linux package or macOS app), or only point at the download page.
        'self_update': osenv.IS_WINDOWS or self_updatable(),
    }
    hold = 60.0
    try:
        data = _fetch_latest()
        tag = str(data.get('tag_name') or data.get('name') or '').lstrip('vV')
        assets = data.get('assets') or []
        own = release_assets.own_update(tag) if tag else None
        if own is not None:
            # Linux, macOS and Android: exactly this platform's file, by its
            # full name, never something that merely looks like an update.
            installer = next((a for a in assets if str(a.get('name', '')) == own[0]), None)
            result['installer_kind'] = own[1]
        else:
            installer = next(
                (
                    a
                    for a in assets
                    if str(a.get('name', '')).lower().endswith('.exe')
                    and 'setup' in str(a.get('name', '')).lower()
                ),
                None,
            )
        available = bool(tag) and is_newer(tag, current_version)
        # A release without this platform's files (one platform built ahead of
        # the others) is not an update here. Offered anyway, it was a button
        # that could only ever say the update could not be fetched.
        if own is not None and installer is None:
            available = False
        elif own is None and installer is None and not _asset(assets, 'package-', '.json'):
            available = False
        # A version that could not start on this PC was rolled back by the
        # launcher; offering it again would only go round in circles.
        if available and tag == layout.skipped_version():
            available = False
        installer_name = str((installer or {}).get('name') or '')
        result.update(
            {
                'available': available,
                'version': tag,
                'notes': (data.get('body') or '')[:4000],
                'url': data.get('html_url') or '',
                'download_url': (installer or {}).get('browser_download_url', ''),
                'size': int((installer or {}).get('size') or 0),
                # Its hash when the signed manifest gave one: every mirror's
                # copy is then known to be the same file, so a download can
                # carry on from one to another.
                'sha256': _hash_of(installer),
                'published_at': data.get('published_at') or '',
                # Only Windows updates file by file from the package.
                'package_manifest_url': _asset(assets, 'package-', '.json') if own is None else '',
                'package_url': _asset(assets, 'package-', '.zip') if own is None else '',
                'package_size': int(_asset_item(assets, 'package-', '.zip').get('size') or 0) if own is None else 0,
                'package_sha256': _hash_of(_asset_item(assets, 'package-', '.zip')) if own is None else '',
                # The signatures that go with them (see signing.py).
                'package_signature_url': (
                    _asset(assets, 'package-', '.json' + signing.SIGNATURE_SUFFIX) if own is None else ''
                ),
                'installer_signature_url': (
                    _asset(assets, installer_name + signing.SIGNATURE_SUFFIX, '') if installer_name else ''
                ),
            }
        )
    except RateLimited as exc:
        result['error'] = 'rate_limited'
        hold = exc.hold
        logger.debug('Update check refused by the server; next try in {:.0f}s', hold)
    except Exception as exc:  # offline, no releases yet…
        result['error'] = str(exc)
        logger.info('Update check failed: {}', exc)

    with _lock:
        _cache['result'] = result
        # A failure is not an answer. Caching one for the full six hours meant
        # a single bad moment on the network left the app believing it was
        # offline until tomorrow, with nothing the user could do about it.
        # Hold a failure for a minute (a refusal for as long as the server
        # asked), then let the next check actually try.
        _cache['at'] = now if not result['error'] else now - CHECK_TTL + hold
    return result


class Progress:
    """One honest 0 to 100 for a whole update, not one per stage.

    Stages get a slice of the bar, sized roughly by how long they take. The
    number only ever goes up, and is never sent more often than it moves by a
    fifth of a percent: a thousand websocket messages help nobody. What is
    sent is a stage name, not a sentence, so the interface can say it in the
    user's language.
    """

    def __init__(self, send: Optional[Callable[..., None]]) -> None:
        self._send = send
        self._low = 0.0
        self._high = 1.0
        self._stage = ''
        self._last = -1.0

    def stage(self, name: str, low: float, high: float) -> None:
        self._stage, self._low, self._high = name, low, high
        self(0.0)

    def __call__(self, fraction: float, done: int = 0, total: int = 0) -> None:
        if self._send is None:
            return
        fraction = max(0.0, min(1.0, fraction))
        value = (self._low + (self._high - self._low) * fraction) * 100.0
        if value < self._last + 0.2 and fraction < 1.0:
            return
        self._last = value
        self._send(round(value, 1), self._stage, done, total)

    def done(self) -> None:
        self._last = -1.0
        self.__call__(1.0)

    def back(self) -> None:
        """The next number may be lower: a download that had to start again
        says so, rather than sitting still until it is back where it was."""

        self._last = -1.0


def self_updatable() -> bool:
    """Whether this Linux, macOS or Android copy can put a new version in place.

    The Linux package (DANNIFY_PACKAGED, under /opt/dannify) can, through the
    system's package manager. A macOS app can when it runs from a real
    Dannify.app, not from a source checkout or a translocated copy. The
    Android app always can, through Android's own installer.
    """

    if osenv.IS_WINDOWS:
        return False
    if osenv.IS_ANDROID:
        return True
    if osenv.IS_MAC:
        import sys  # noqa: PLC0415

        exe = Path(sys.executable).resolve()
        if not (getattr(sys, 'frozen', False) and '.app/Contents/' in exe.as_posix()):
            return False
        # A copy macOS runs from a hidden read-only place (an app opened
        # straight from Downloads), or from a folder this user cannot write
        # to, cannot put a new version where it is: the download page it is.
        app = exe.parents[2]
        return '/AppTranslocation/' not in app.as_posix() and os.access(app.parent, os.W_OK)
    return osenv.packaged() and Path('/opt/dannify').is_dir() and bool(shutil.which('dpkg'))


# The file types an update download may be saved as, per platform.
_DOWNLOAD_TYPES = {'windows': '.exe', 'linux': '.deb', 'macos': '.zip', 'android': '.apk'}


def download(
    url: str,
    dest_dir: Path,
    progress_cb: Optional[Callable[..., None]] = None,
    version: str = '',
    signature_url: str = '',
    kind: str = release_assets.WINDOWS_INSTALLER,
    size: int = 0,
    sha256: str = '',
) -> Path:
    """Download the installer (for a copy that cannot update in place), or
    on Linux, macOS and Android the whole new version.

    From every mirror the release names, the fastest first, a few pieces at
    once, carried on after a cut (see fetcher.py). *size* and *sha256* are
    the file's in the signed manifest, when it gave them.
    """

    _check_asset(url)
    if _require_signatures() and (not version or not signature_url):
        # Refused before a byte is fetched: without these it can never pass.
        raise RuntimeError('the installer is not signed')
    places = [u for u in alternatives(url) if trusted_asset(u)]
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    # The name comes from the address, so it is cut down to something that
    # can only ever be a file in this folder: no separators, no "..".
    from urllib.parse import unquote, urlsplit

    raw = unquote(urlsplit(url).path.rsplit('/', 1)[-1])
    name = re.sub(r'[^A-Za-z0-9._-]', '', raw).lstrip('.')
    suffix = _DOWNLOAD_TYPES[osenv.PLATFORM]
    if not name.lower().endswith(suffix):
        name = 'Dannify-Setup.exe' if osenv.IS_WINDOWS else f'Dannify-update{suffix}'
    target = dest_dir / name
    partial = target.with_suffix(target.suffix + '.part')
    bar = Progress(progress_cb)
    bar.stage('downloading', 0.0, 0.98)

    # Fetched whole before, and not yet installed (Dannify was closed first,
    # or the install was turned down): handed over again without fetching it
    # a second time, once its signature has been checked again. A copy that
    # does not check out is fetched afresh.
    if target.is_file() and _require_signatures() and version and signature_url:
        try:
            _check_signature(kind, version, signing.sha256_file(target), signature_url)
        except Exception:
            logger.info('The update kept from before did not check out; fetching it again')
        else:
            bar.done()
            logger.info('Update {} already downloaded at {}', version, target)
            return target

    said = {'done': 0}

    def progress(done: int, total: int) -> None:
        # The bytes really here, kept from before included; lower only when
        # the download had to start again, and then said as it is.
        if done < said['done']:
            bar.back()
        said['done'] = done
        if total:
            bar(done / total, done, total)

    def verify(path: Path) -> None:
        # Only a file the release signed is ever handed over to be run;
        # checked exactly as before, on the finished bytes.
        _check_signature(kind, version, signing.sha256_file(path), signature_url)

    # A file that fails is deleted, not kept to resume: carrying on from it
    # would only finish the same wrong file. A short one stays as a partial
    # copy for the next try to finish, and is never handed over as ready.
    fetcher.fetch(
        places, partial, size=int(size or 0), sha256=str(sha256 or ''),
        verify=verify if _require_signatures() else None,
        progress=progress, pause=AGAIN_AFTER,
    )
    partial.replace(target)
    bar.done()
    logger.info('Update downloaded to {}', target)
    return target


# ---------------------------------------------------------------------------
# Getting the next version ready beside this one
# ---------------------------------------------------------------------------


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _link_or_copy(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        # Same file, second name: no copy, no extra space. The running copy
        # never writes to its own files, so sharing them is safe.
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def stage(info: dict[str, Any], progress: Optional[Callable[..., None]] = None) -> Path:
    """Build the new version in <root>\\app-next and mark it ready.

    Raises on anything that goes wrong; a half-made folder is removed and
    nothing the running copy uses is ever touched.
    """

    from . import delta

    base, here = layout.root(), layout.app_dir()
    if base is None or here is None:
        raise RuntimeError('this copy cannot update in place')
    manifest_url = str(info.get('package_manifest_url') or '')
    zip_url = str(info.get('package_url') or '')
    if not manifest_url or not zip_url:
        raise RuntimeError('the release has no package')
    _check_asset(manifest_url)
    _check_asset(zip_url)

    with _stage_lock:
        bar = Progress(progress)
        bar.stage('reading', 0.0, 0.03)
        manifest_text = _first_answer(manifest_url, _get_text)
        manifest = json.loads(manifest_text)
        files: dict[str, Any] = manifest.get('files') or {}
        version = str(manifest.get('version') or info.get('version') or '')
        if not files or not version:
            raise RuntimeError('the release package list is empty')
        # The list names every file's hash, so signing the list signs the
        # whole update. Checked on the exact bytes that were read, and with
        # the version the list itself claims: an older release's list,
        # validly signed, cannot be passed off as this one.
        if _require_signatures():
            if version != str(info.get('version') or version):
                raise RuntimeError('the package list is for another version')
            digest = hashlib.sha256(manifest_text.encode('utf-8')).hexdigest()
            _check_signature('package', version, digest, str(info.get('package_signature_url') or ''))

        tmp = base / f'app-next.tmp-{os.urandom(4).hex()}'
        for rel in files:
            if not delta.inside(tmp, rel):
                raise ValueError(f'package entry outside the app folder: {rel!r}')

        try:
            bar.stage('checking', 0.03, 0.12)
            keep: list[str] = []
            fetch: list[str] = []
            total_bytes = sum(int(m.get('size') or 0) for m in files.values()) or 1
            seen = 0
            for rel, meta in files.items():
                local = here / rel
                seen += int(meta.get('size') or 0)
                bar(seen / total_bytes)
                try:
                    if local.is_file() and local.stat().st_size == meta['size'] and _sha256(local) == meta['sha256']:
                        keep.append(rel)
                        continue
                except OSError:
                    pass
                fetch.append(rel)

            fetch_bytes = sum(int(files[rel]['size']) for rel in fetch)
            logger.info(
                'Update {}: {} file(s) to fetch ({:.1f} MB), {} unchanged',
                version, len(fetch), fetch_bytes / 1048576, len(keep),
            )

            bar.stage('downloading', 0.12, 0.92)
            # Files fetched and checked by a try before this one (the line
            # dropped, Dannify was closed) are kept beside the app and not
            # fetched again.
            parts = _parts(base, version)
            need = [rel for rel in fetch if not _have(parts / rel, files[rel])]
            if len(need) < len(fetch):
                logger.info('Update {}: {} file(s) already fetched before', version, len(fetch) - len(need))
            if need:
                places = [u for u in alternatives(zip_url) if trusted_asset(u)]
                # The archive's size counts only from the signed manifest.
                size = int(info.get('package_size') or 0) if info.get('package_sha256') else 0
                need_bytes = sum(int(files[rel]['size']) for rel in need)
                if len(places) > 1 and need_bytes >= fetcher.RACE_MIN:
                    # A smaller probe than a whole file's: these updates are
                    # often only a few megabytes, and the race is extra data.
                    ordered, _learned = fetcher.race(places, total=size, probe=128 * 1024)
                    places = ordered or places
                delta.fetch(
                    places[0], need, parts, bar, places=places,
                    expect={rel: str(files[rel]['sha256']) for rel in need},
                    size=size, pause=AGAIN_AFTER,
                )
            for rel in fetch:
                _link_or_copy(parts / rel, tmp / rel)
            for rel in keep:
                _link_or_copy(here / rel, tmp / rel)

            bar.stage('verifying', 0.92, 0.99)
            for index, rel in enumerate(fetch):
                meta = files[rel]
                target = tmp / rel
                if not target.is_file() or target.stat().st_size != meta['size'] or _sha256(target) != meta['sha256']:
                    raise RuntimeError(f'downloaded file does not match: {rel}')
                bar((index + 1) / max(1, len(fetch)))
            for rel in keep:
                if (tmp / rel).stat().st_size != files[rel]['size']:
                    raise RuntimeError(f'kept file does not match: {rel}')

            (tmp / layout.READY).write_text(
                json.dumps(
                    {
                        'version': version,
                        'notes': str(info.get('notes') or '')[:4000],
                        'staged': datetime.now(timezone.utc).isoformat(timespec='seconds'),
                    }
                ),
                encoding='utf-8',
            )

            final = base / layout.STAGING
            if final.exists():
                # An older update that was waiting: this one replaces it.
                shutil.rmtree(final, ignore_errors=True)
                if final.exists():
                    raise RuntimeError('an older update could not be cleared away')
            os.replace(tmp, final)
            shutil.rmtree(parts, ignore_errors=True)
            bar.done()
            logger.info('Update {} is ready for the next start', version)
            return final
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            raise


# Files of an update fetched and checked, kept between tries until the
# update is ready (<root>\app-next.parts; the uninstaller removes every
# app-next.* folder, and a newer version's update clears it).
PARTS = 'app-next.parts'
_PARTS_VERSION = '.dannify-update-version'


def _parts(base: Path, version: str) -> Path:
    parts = base / PARTS
    try:
        same = (parts / _PARTS_VERSION).read_text(encoding='utf-8').strip() == version
    except OSError:
        same = False
    if not same:
        shutil.rmtree(parts, ignore_errors=True)
        parts.mkdir(parents=True, exist_ok=True)
        (parts / _PARTS_VERSION).write_text(version, encoding='utf-8')
    return parts


def _have(path: Path, meta: dict[str, Any]) -> bool:
    """Whether *path* is already exactly the file the signed list names."""

    try:
        return path.is_file() and path.stat().st_size == meta['size'] and _sha256(path) == meta['sha256']
    except (OSError, KeyError):
        return False


def discard_staged() -> None:
    folder = layout.staging()
    if folder is not None and folder.exists():
        shutil.rmtree(folder, ignore_errors=True)
    base = layout.root()
    if base is not None:
        shutil.rmtree(base / PARTS, ignore_errors=True)


_DOWNLOADED = re.compile(
    r'^(?:delta-|Dannify-Setup-|linux-dannify_|macos-Dannify-|android-Dannify-)(\d+(?:\.\d+)*)'
    r'(?:[_-](?:amd64|arm64|arm32|x64|x86_64))?(?:\.exe|\.deb|\.zip|\.apk)?(?:\.part(?:\.tag|\.map(?:\.new)?)?)?$'
)


def prune_downloads(dest_dir: Path, current: str) -> list[str]:
    """Remove update downloads for this version or older. Returns their names.

    An installer that had been run, and a partial update given up on in
    favour of one, stayed in the data folder for good: tens of megabytes an
    update, adding up. Anything for a version newer than the one running is
    left exactly where it is, because that is an update waiting for the app to
    close (or one that did not take, and will be tried again).
    """

    folder = Path(dest_dir)
    if not folder.is_dir():
        return []
    removed = []
    for item in folder.iterdir():
        match = _DOWNLOADED.match(item.name)
        if not match or is_newer(match.group(1), current):
            continue
        try:
            if item.is_dir():
                shutil.rmtree(item)
            else:
                item.unlink()
        except OSError:
            continue  # still open (an installer that has not quit yet): next start
        removed.append(item.name)
    if removed:
        logger.info('Cleared old update downloads: {}', ', '.join(sorted(removed)))
    return removed

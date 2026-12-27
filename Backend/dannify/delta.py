"""Fetching just the files that changed out of a release's package archive.

A release is about 145 MB on disk and roughly 50 MB packed, but between two
versions almost none of it moves: Python itself, the WebView2 loader, the
media encoder and every third-party package stay byte for byte identical.
What actually changes is our own code, the built interface and the
executable.

So each release carries a list of every file with its hash
(package-<version>.json) and a zip of the whole app (package-<version>.zip).
The updater compares the list against the running copy and pulls only the
entries it lacks out of the zip with HTTP range requests. GitHub serves
ranges on release assets, so this needs no special hosting and no
per-version-pair patch files: a copy five versions old fetches exactly the
same way a copy one version old does.

From 5.2 the ranges are fetched a few at once, from the fastest mirror
first, and a range that is cut off or stalls goes on from the next mirror
keeping what it had; each file is checked against the signed list as it is
unpacked, and one that does not match is fetched again from another mirror.
"""

from __future__ import annotations

import hashlib
import http.client
import struct
import threading
import time
import urllib.request
import zlib
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path
from typing import Any, Callable, Optional

from loguru import logger

_USER_AGENT = 'Dannify-Updater'
# Zip end-of-central-directory lives in the last 64 KB at worst (it can carry
# a comment), and the central directory itself is a few hundred KB here.
_EOCD_SEARCH = 66 * 1024
# Two wanted files closer together than this are fetched in one request, gap
# and all: a round trip costs more than half a megabyte of bytes.
_JOIN_GAP = 512 * 1024
# Ranges fetched at once, and how long a piece of a long run is: a run of
# wanted files much longer than this is fetched in pieces side by side.
CONNECTIONS = 4
PIECE = 4 * 1024 * 1024
# No bytes for this long, or hardly any for SLOW_WINDOW: the range goes on
# from the next mirror, keeping what it has (as fetcher.py does).
STALL = 20.0
SLOW_WINDOW = 30.0
SLOW_BYTES = 48 * 1024
# A range that failed at every mirror in turn waits this long before going
# round again (stage passes updates.AGAIN_AFTER).
PAUSE = 1.5

_EOCD_SIG = b'PK\x05\x06'
_EOCD64_LOCATOR_SIG = b'PK\x06\x07'
_EOCD64_SIG = b'PK\x06\x06'


class RangeRefused(OSError):
    """A server that answered a range with the whole file: the update takes
    its files from the next mirror instead (an OSError, as a dropped line
    is)."""


class Cut(OSError):
    """A range that stopped part way (the line dropped, the server stalled):
    what did arrive is in ``partial``, to be carried on from elsewhere."""

    def __init__(self, message: str, partial: bytes = b'') -> None:
        super().__init__(message)
        self.partial = partial


class _Stopped(Exception):
    """The update stopped (another range failed for good): drop this one."""


def _get(
    url: str,
    start: Optional[int] = None,
    end: Optional[int] = None,
    on_bytes: Optional[Callable[[int], None]] = None,
) -> bytes:
    headers = {'User-Agent': _USER_AGENT, 'Accept': '*/*'}
    if start is not None:
        headers['Range'] = f'bytes={start}-' + ('' if end is None else str(end))
    request = urllib.request.Request(url, headers=headers)
    out = bytearray()
    try:
        with urllib.request.urlopen(request, timeout=STALL) as response:
            if start is not None and response.status != 206:
                raise RangeRefused(f'range request refused ({response.status})')
            said = str(response.headers.get('Content-Range') or '') if start is not None else ''
            if said and not said.replace(' ', '').startswith(f'bytes{start}-'):
                raise RangeRefused(f'answered another range ({said})')
            # read1: whatever has arrived, so a stall is noticed between bytes.
            read = getattr(response, 'read1', None) or response.read
            mark_at, mark_len = time.monotonic(), 0
            while True:
                chunk = read(256 * 1024)
                if not chunk:
                    break
                out += chunk
                if on_bytes is not None:
                    on_bytes(len(chunk))
                now = time.monotonic()
                if now - mark_at >= SLOW_WINDOW:
                    if len(out) - mark_len < SLOW_BYTES:
                        raise TimeoutError(f'only {len(out) - mark_len} bytes in {SLOW_WINDOW:.0f}s')
                    mark_at, mark_len = now, len(out)
    except RangeRefused:
        raise
    except (OSError, http.client.HTTPException) as exc:
        if out:
            raise Cut(str(exc) or type(exc).__name__, bytes(out)) from exc
        raise
    return bytes(out)


def _content_length(url: str) -> int:
    request = urllib.request.Request(url, headers={'User-Agent': _USER_AGENT})
    request.get_method = lambda: 'HEAD'
    with urllib.request.urlopen(request, timeout=20) as response:
        return int(response.headers.get('Content-Length') or 0)


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, 'rb') as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def build_manifest(root: Path, version: str) -> dict[str, Any]:
    """Describe every file in an app folder: relative path, size and hash."""

    root = Path(root).resolve()
    files: dict[str, Any] = {}
    for path in sorted(root.rglob('*')):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        files[rel] = {'size': path.stat().st_size, 'sha256': sha256_of(path)}
    return {'version': version, 'files': files}


# ---------------------------------------------------------------------------
# Reading entries out of a remote zip
# ---------------------------------------------------------------------------


class RemoteZip:
    """Just enough zip to pull named entries out of one over HTTP.

    Deliberately not zipfile: that wants a seekable file object and will
    happily read far more than asked for. Here every read is a range request
    whose size is known in advance, which is the whole point.
    """

    def __init__(self, url: str) -> None:
        self.url = url
        self.size = _content_length(url)
        if self.size <= 0:
            raise RuntimeError('could not size the archive')
        # name -> (method, compressed size, size, local header offset)
        self.entries: dict[str, tuple[int, int, int, int]] = {}
        self.dir_offset = 0
        self._read_directory()

    def _read_directory(self) -> None:
        tail_len = min(_EOCD_SEARCH, self.size)
        tail = _get(self.url, self.size - tail_len, self.size - 1)
        at = tail.rfind(_EOCD_SIG)
        if at < 0:
            raise RuntimeError('no end-of-central-directory record')

        count, dir_size, dir_offset = struct.unpack('<HII', tail[at + 10 : at + 20])
        # Zip64: the 32-bit fields saturate and the real ones live elsewhere.
        if dir_offset == 0xFFFFFFFF or count == 0xFFFF:
            loc = tail.rfind(_EOCD64_LOCATOR_SIG)
            if loc < 0:
                raise RuntimeError('zip64 locator missing')
            eocd64_at = struct.unpack('<Q', tail[loc + 8 : loc + 16])[0]
            head = _get(self.url, eocd64_at, eocd64_at + 55)
            if head[:4] != _EOCD64_SIG:
                raise RuntimeError('bad zip64 end record')
            count = struct.unpack('<Q', head[32:40])[0]
            dir_size, dir_offset = struct.unpack('<QQ', head[40:56])
        self.dir_offset = dir_offset

        blob = _get(self.url, dir_offset, dir_offset + dir_size - 1)
        pos = 0
        for _ in range(count):
            if blob[pos : pos + 4] != b'PK\x01\x02':
                break
            # Central directory file header, by field offset. Spelled out
            # rather than packed into one format string: the layout has
            # gaps, and getting it subtly wrong reads plausible nonsense.
            head = blob[pos : pos + 46]
            method = struct.unpack('<H', head[10:12])[0]
            comp_size = struct.unpack('<I', head[20:24])[0]
            uncomp_size = struct.unpack('<I', head[24:28])[0]
            name_len = struct.unpack('<H', head[28:30])[0]
            extra_len = struct.unpack('<H', head[30:32])[0]
            comment_len = struct.unpack('<H', head[32:34])[0]
            local_offset = struct.unpack('<I', head[42:46])[0]
            name = blob[pos + 46 : pos + 46 + name_len].decode('utf-8', 'replace')
            extra = blob[pos + 46 + name_len : pos + 46 + name_len + extra_len]
            if 0xFFFFFFFF in (comp_size, uncomp_size, local_offset):
                comp_size, uncomp_size, local_offset = _zip64_extra(
                    extra, comp_size, uncomp_size, local_offset
                )
            self.entries[name] = (method, comp_size, uncomp_size, local_offset)
            pos += 46 + name_len + extra_len + comment_len


def _zip64_extra(
    extra: bytes, comp: int, uncomp: int, offset: int
) -> tuple[int, int, int]:
    """Pull the real sizes out of a zip64 extra field."""

    pos = 0
    while pos + 4 <= len(extra):
        tag, size = struct.unpack('<HH', extra[pos : pos + 4])
        body = extra[pos + 4 : pos + 4 + size]
        if tag == 0x0001:
            at = 0
            if uncomp == 0xFFFFFFFF and at + 8 <= len(body):
                uncomp = struct.unpack('<Q', body[at : at + 8])[0]
                at += 8
            if comp == 0xFFFFFFFF and at + 8 <= len(body):
                comp = struct.unpack('<Q', body[at : at + 8])[0]
                at += 8
            if offset == 0xFFFFFFFF and at + 8 <= len(body):
                offset = struct.unpack('<Q', body[at : at + 8])[0]
            break
        pos += 4 + size
    return comp, uncomp, offset


def inside(root: Path, rel: str) -> bool:
    """Whether *rel* names something within *root*, and nothing else.

    Every name here came off the network and is about to be used as a path to
    write to. Path('C:/app') / 'C:/Windows/x.dll' is 'C:/Windows/x.dll' on
    Windows: an absolute right-hand side wins outright, and '..' walks out
    just as easily.
    """

    text = str(rel or '')
    if not text or text != text.strip():
        return False
    if text.startswith(('/', '\\')) or ':' in text:
        return False
    if any(part in ('..', '.', '') for part in text.replace('\\', '/').split('/')):
        return False
    try:
        (Path(root) / text).resolve().relative_to(Path(root).resolve())
    except (ValueError, OSError):
        return False
    return True


def _range(
    places: list[str],
    start: int,
    end: int,
    on_bytes: Callable[[int], None],
    usable: Callable[[str], bool],
    refuse: Callable[[str], None],
    pause: float,
) -> tuple[bytes, set[str]]:
    """Bytes [start, end) of the archive from the first of *places* that
    gives them, carried on from where a cut left off at the next one; and
    the places they came from."""

    got = bytearray()
    came_from: set[str] = set()
    misses = 0
    turn = 0
    last: Optional[BaseException] = None
    while len(got) < end - start:
        # The next usable place from this turn on, each looked at only when
        # its turn comes (looking may ask its size, which takes a moment).
        place = next((p for k in range(len(places)) if usable(p := places[(turn + k) % len(places)])), None)
        if place is None:
            raise last if last is not None else RuntimeError('nowhere left to fetch the update from')
        turn = places.index(place)
        at = start + len(got)
        try:
            data = _get(place, at, end - 1, on_bytes=on_bytes)
        except Cut as exc:
            data, last = exc.partial, exc
            logger.info('Update range from {} stopped after {} bytes ({}); going on elsewhere',
                        place, len(exc.partial), exc)
            turn += 1
        except RangeRefused as exc:
            last = exc
            refuse(place)
            continue
        except (OSError, http.client.HTTPException) as exc:
            data, last = b'', exc
            logger.info('Update range not fetched from {} ({}); trying the next place', place, exc)
            turn += 1
        else:
            if len(data) < end - at:
                last = ConnectionError(f'closed early, {end - at - len(data)} bytes short')
                turn += 1
        data = data[: end - at]
        if data:
            got += data
            came_from.add(place)
            misses = 0
            continue
        misses += 1
        if misses % len(places) == 0:
            time.sleep(pause)
        if misses >= 2 * len(places):
            raise last if last is not None else RuntimeError('the update could not be fetched')
    return bytes(got), came_from


def _unpack(blob: bytes, start: int, members: list[str], archive: RemoteZip) -> dict[str, bytes]:
    """Each named entry, unpacked, out of the bytes of a run of the archive.
    ValueError for bytes that are not what the archive's directory says."""

    out: dict[str, bytes] = {}
    for name in members:
        method, comp_size, uncomp_size, offset = archive.entries[name]
        at = offset - start
        header = blob[at : at + 30]
        if header[:4] != b'PK\x03\x04':
            raise ValueError(f'bad local header for {name}')
        name_len, extra_len = struct.unpack('<HH', header[26:30])
        data_at = at + 30 + name_len + extra_len
        raw = blob[data_at : data_at + comp_size]
        if len(raw) != comp_size:
            raise ValueError(f'short entry {name}')
        if method == 0:
            data = raw
        elif method == 8:
            try:
                data = zlib.decompress(raw, -15)
            except zlib.error as exc:
                raise ValueError(f'damaged entry {name}') from exc
        else:
            raise RuntimeError(f'unsupported compression ({method}) for {name}')
        if len(data) != uncomp_size:
            raise ValueError(f'wrong size for {name}')
        out[name] = data
    return out


def fetch(
    zip_url: str,
    names: list[str],
    into: Path,
    progress: Optional[Callable[..., None]] = None,
    places: Optional[list[str]] = None,
    expect: Optional[dict[str, str]] = None,
    size: int = 0,
    connections: Optional[int] = None,
    pause: Optional[float] = None,
) -> None:
    """Pull *names* out of the remote zip and write them under *into*.

    Entries sit back to back in the archive, so wanted ones that are close
    together are fetched in one request: a whole update is usually a handful
    of requests rather than two for every file. Those requests run a few at
    once (a long run in pieces), each from the first of *places* (the same
    archive on every mirror, fastest first) that answers, and carry on from
    the next one where a mirror cuts off or stalls.

    *expect* (name to sha256, from the signed package list) has each file
    checked as it is unpacked: one that does not match is fetched again from
    another mirror, and only when none has it right does the update stop.
    *size* is the archive's size in the signed manifest, when it gave one:
    a mirror holding another size is not used.
    """

    into = Path(into)
    into.mkdir(parents=True, exist_ok=True)
    connections = CONNECTIONS if connections is None else max(1, connections)
    pause = PAUSE if pause is None else pause
    for name in names:
        if not inside(into, name):
            raise ValueError(f'archive entry outside the staging folder: {name!r}')
    places = list(dict.fromkeys([*(places or []), zip_url]))

    # The archive's own directory, from the first place that has the right one.
    archive: Optional[RemoteZip] = None
    last: Optional[BaseException] = None
    for place in places:
        try:
            found = RemoteZip(place)
            if size and found.size != size:
                raise ValueError(f'{found.size} bytes, not {size}')
            archive = found
            break
        except (OSError, http.client.HTTPException, ValueError, RuntimeError, struct.error) as exc:
            last = exc
            logger.info('Update archive not read from {} ({}); trying the next place', place, exc)
    if archive is None:
        raise last if last is not None else RuntimeError('nowhere to read the update from')
    missing = [n for n in names if n not in archive.entries]
    if missing:
        raise RuntimeError(f'{len(missing)} file(s) not in the archive')

    # Each entry runs from its local header to the next entry's.
    order = sorted((meta[3], name) for name, meta in archive.entries.items())
    ends: dict[str, int] = {}
    for index, (offset, name) in enumerate(order):
        ends[name] = order[index + 1][0] if index + 1 < len(order) else archive.dir_offset

    groups: list[list[Any]] = []
    for name in sorted(names, key=lambda n: archive.entries[n][3]):
        start, end = archive.entries[name][3], ends[name]
        if groups and start - groups[-1][1] <= _JOIN_GAP:
            groups[-1][1] = max(groups[-1][1], end)
            groups[-1][2].append(name)
        else:
            groups.append([start, end, [name]])

    lock = threading.Lock()
    stopped = threading.Event()
    total = sum(end - start for start, end, _ in groups) or 1
    moved = [0]
    # Mirrors that refused ranges, and the size of each one's archive: one
    # of another size holds another archive, and is not used.
    refused: set[str] = set()
    sizes: dict[str, int] = {archive.url: archive.size}

    def on_bytes(count: int) -> None:
        if stopped.is_set():
            raise _Stopped()
        with lock:
            moved[0] += count
            if progress:
                progress(min(1.0, moved[0] / total), min(moved[0], total), total)

    def refuse(place: str) -> None:
        with lock:
            refused.add(place)

    def usable(place: str) -> bool:
        with lock:
            if place in refused:
                return False
            known = sizes.get(place)
        if known is None:
            try:
                known = _content_length(place)
            except (OSError, http.client.HTTPException, ValueError):
                # Not known (and not asked again): its ranges are used, and
                # every file from them is still checked against the list.
                known = 0
            with lock:
                sizes[place] = known
        return known in (0, archive.size)

    def run(start: int, end: int, among: list[str]) -> tuple[bytes, set[str]]:
        return _range(among, start, end, on_bytes, usable, refuse, pause)

    def mismatch(files: dict[str, bytes]) -> str:
        for name, data in files.items():
            if expect and expect.get(name) and hashlib.sha256(data).hexdigest() != expect[name]:
                return name
        return ''

    def unpack(index: int, blob: bytes, came_from: set[str]) -> None:
        start, end, members = groups[index]
        try:
            files = _unpack(blob, start, members, archive)
            bad = mismatch(files)
            if bad:
                raise ValueError(f'downloaded file does not match: {bad}')
        except ValueError as exc:
            # Wrong bytes from where these came: the whole run again, from
            # the mirrors that did not send them.
            others = [p for p in places if p not in came_from]
            logger.info('Update files from {} did not check out ({}); fetching them again',
                        sorted(came_from), exc)
            if not others:
                raise RuntimeError(str(exc)) from exc
            blob, _ = run(start, end, others)
            try:
                files = _unpack(blob, start, members, archive)
            except ValueError as again:
                raise RuntimeError(str(again)) from exc
            bad = mismatch(files)
            if bad:
                raise RuntimeError(f'downloaded file does not match: {bad}') from exc
        for name, data in files.items():
            target = into / name
            target.parent.mkdir(parents=True, exist_ok=True)
            fresh = target.with_name(target.name + '.new')
            fresh.write_bytes(data)
            fresh.replace(target)

    # Runs much longer than a piece are fetched in pieces, side by side.
    pieces: list[tuple[int, int, int]] = []
    for index, (start, end, _names) in enumerate(groups):
        at = start
        while at < end:
            stop = min(end, at + PIECE) if end - at > PIECE + PIECE // 2 else end
            pieces.append((index, at, stop))
            at = stop
    got: dict[int, dict[int, tuple[bytes, set[str]]]] = {i: {} for i in range(len(groups))}
    wanted = {i: sum(1 for g, _, _ in pieces if g == i) for i in range(len(groups))}

    def arrived(index: int, start: int, result: tuple[bytes, set[str]]) -> None:
        got[index][start] = result
        if len(got[index]) == wanted[index]:
            parts = [got[index][k] for k in sorted(got[index])]
            got[index] = {}
            unpack(index, b''.join(p[0] for p in parts), set().union(*(p[1] for p in parts)))

    workers = max(1, min(connections, len(pieces)))
    if workers == 1:
        for index, start, stop in pieces:
            arrived(index, start, run(start, stop, places))
    else:
        pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix='dannify-update-range')
        jobs = {pool.submit(run, start, stop, places): (index, start) for index, start, stop in pieces}
        pending = set(jobs)
        try:
            while pending:
                finished, pending = wait(pending, return_when=FIRST_COMPLETED)
                for job in finished:
                    index, start = jobs[job]
                    arrived(index, start, job.result())  # raises what the range raised
        except BaseException:
            # One range failed for good: the others stop where they are.
            stopped.set()
            pool.shutdown(wait=False, cancel_futures=True)
            raise
        pool.shutdown(wait=True)
    if progress:
        progress(1.0, total, total)

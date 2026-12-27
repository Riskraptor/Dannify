"""Fetching one update file from the places a release is served: the
fastest place first, a few pieces at once, carried on after a cut instead
of started again, and moved to the next place when one stalls.

A release names where its files are (the mirrors in its signed manifest,
see updates.py): the website, its first address, then GitHub. Which one is
fastest changes from one network to the next (GitHub crawled at 19 KB/s on
a phone in Kenya on 2026-10-28 while the website gave 4 MB/s), so the places
first race for a few hundred kilobytes and the winner goes first.

A place that answers a byte range with 206 is read in up to CONNECTIONS
pieces at once; one that does not is read from start to end on one
connection, as before. When a connection's piece is done it takes half of
the biggest piece still going, so a slow connection never holds up the end.

What has arrived is written down beside the file (<name>.part.map) every
few seconds, so a cut (the phone left the Wi-Fi, the app was closed)
carries on where it stopped. Pieces may come from different places: when
the signed manifest gave the file's size and hash, every place serves the
same bytes for it, and the whole file is checked against that hash at the
end. A connection that stops (no bytes for STALL seconds, or hardly any for
SLOW_WINDOW) goes on from the next place, keeping what it has.

Nothing here decides what is trusted. Only the places the caller passes are
asked, and the caller's own check (the release signature, updates.py) runs
on the finished file exactly as before; a file that fails it is thrown
away, never handed over.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Optional

from loguru import logger

USER_AGENT = 'Dannify-Updater'
# Connections at once to one file. Four is what download managers settle on:
# enough to fill a line one connection cannot (a far server, a throttled
# one), few enough not to be a burden anywhere.
CONNECTIONS = 4
# A piece is split for another connection only while it has at least this
# much left: below it, a new request costs more than it saves.
SPLIT_MIN = 2 * 1024 * 1024
# No bytes at all for this long: the connection is given up and its piece
# goes on from the next place.
STALL = 20.0
# Fewer than SLOW_BYTES in SLOW_WINDOW seconds counts as stalled too (a
# server dripping a few bytes now and then never trips STALL), when there
# is another place to go to.
SLOW_WINDOW = 30.0
SLOW_BYTES = 48 * 1024
# A place that just failed is passed over for this long while others answer.
COOL = 30.0
# Files smaller than this go to the places in their order: a race would cost
# more than it could win.
RACE_MIN = 2 * 1024 * 1024
# What each place is asked for in the race, and the longest it may take.
PROBE = 256 * 1024
RACE_TIME = 6.0
RACE_GRACE = 0.25
# How much is read at a time, and how often the record of what is in is
# written down and the progress said.
CHUNK = 64 * 1024
SAVE_EVERY = 2.0
TICK = 0.25
# A connection that failed at every place in turn waits this long before
# going round again (the caller passes updates.AGAIN_AFTER).
PAUSE = 1.5

MAP_SUFFIX = '.map'
TAG_SUFFIX = '.tag'

# What a connection can fail with on the way: no answer, a dropped line, a
# server error, an answer that cannot be read.
FAILURES = (OSError, http.client.HTTPException, ValueError)


class Wrong(RuntimeError):
    """The finished file is not the one asked for. ``hash_ok``: its bytes
    were the ones the release named, and only the caller's check refused
    them, so no other place can do better."""

    def __init__(self, message: str, hash_ok: bool = False) -> None:
        super().__init__(message)
        self.hash_ok = hash_ok


class _AllWrong(RuntimeError):
    """Every place served something else than what was kept from before."""


class _WrongPlace(Exception):
    """A place serving something else: another size, another range, no file."""


class _NoRanges(Exception):
    """A place that answered a range with the whole file."""


class _Slow(OSError):
    """Hardly a byte for a while: treated as a stall."""


class _Place:
    def __init__(self, url: str) -> None:
        self.url = url
        self.ranges: Optional[bool] = None  # answers a range with 206
        self.bad = False  # serves something else
        self.cool_until = 0.0


class _Piece:
    __slots__ = ('pos', 'end', 'owner')

    def __init__(self, pos: int, end: Optional[int], owner: Optional[int] = None) -> None:
        self.pos = pos
        self.end = end  # None while the file's size is not known
        self.owner = owner

    def left(self) -> int:
        return 0 if self.end is None else max(0, self.end - self.pos)


def _int(value: Any) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return 0


def _headers(response: Any) -> Any:
    return getattr(response, 'headers', None) or {}


def _status(response: Any) -> int:
    # A stand-in answer in a test may not say; a real one always does.
    return int(getattr(response, 'status', None) or 200)


def _reader(response: Any) -> Callable[[int], bytes]:
    # read1 hands back whatever has arrived, so a slow server is noticed
    # between its bytes rather than after a whole buffer of them.
    return getattr(response, 'read1', None) or response.read


_RANGE = re.compile(r'^\s*bytes\s+(\d+)-(\d+)/(\d+|\*)\s*$')


def _content_range(headers: Any) -> tuple[int, int]:
    """(first byte, whole size) a 206 answer says it holds; size 0 if not said."""

    found = _RANGE.match(str(headers.get('Content-Range') or ''))
    if not found:
        raise _WrongPlace('a partial answer without its range')
    return int(found.group(1)), (0 if found.group(3) == '*' else int(found.group(3)))


def _close(exc: BaseException) -> None:
    # An HTTP error carries its open answer: let its connection go now.
    try:
        exc.close()  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001
        pass


# ---------------------------------------------------------------------------
# The race
# ---------------------------------------------------------------------------


def race(urls: list[str], start: int = 0, total: int = 0, probe: int = PROBE,
         limit: float = RACE_TIME) -> tuple[list[str], dict[str, Any]]:
    """*urls* in the order to use them, and what was learned on the way.

    Each is asked for *probe* bytes from *start* at the same time. The first
    to deliver them all goes first, others that finish soon after follow by
    their time, then those still going by how much they had, then those that
    failed. A place serving another size than *total* (when given), or not
    having the file, is left out. Places that answer ranges go before ones
    that do not: those can only ever be read from the start, on one
    connection.

    What was learned: ``{'ranges': {url: True/False/None}, 'bytes': (url,
    start, data) or None}``, the winner's bytes, kept so they are not
    fetched twice.
    """

    lock = threading.Condition()
    results: dict[str, dict[str, Any]] = {u: {'got': 0, 'state': 'going', 'ranges': None} for u in urls}
    stop = threading.Event()
    began = time.monotonic()

    def one(url: str) -> None:
        record = results[url]
        data = bytearray()
        state, size = 'failed', 0
        try:
            request = urllib.request.Request(
                url, headers={'User-Agent': USER_AGENT, 'Range': f'bytes={start}-{start + probe - 1}'}
            )
            with urllib.request.urlopen(request, timeout=min(STALL, limit)) as response:
                status, headers = _status(response), _headers(response)
                if status == 206:
                    first, size = _content_range(headers)
                    if first != start:
                        raise _WrongPlace('answered another range')
                    ranges = True
                elif status == 200:
                    size, ranges = _int(headers.get('Content-Length')), False
                else:
                    raise _WrongPlace(f'answered {status}')
                with lock:
                    record['ranges'] = ranges
                if total and size and size != total:
                    raise _WrongPlace(f'{size} bytes, not {total}')
                if status == 200 and start:
                    state = 'whole'  # only ever from the start: no use to carry a file on
                else:
                    read = _reader(response)
                    while len(data) < probe and not stop.is_set():
                        chunk = read(CHUNK)
                        if not chunk:
                            break
                        data += chunk
                        with lock:
                            record['got'] = len(data)
                    whole = bool(size) and start + len(data) >= size
                    state = 'done' if len(data) >= probe or whole else 'short'
        except Exception as exc:  # noqa: BLE001  (any failure only loses the race)
            if isinstance(exc, urllib.error.HTTPError):
                _close(exc)
            wrong = isinstance(exc, _WrongPlace) or (
                isinstance(exc, urllib.error.HTTPError) and exc.code in (404, 410, 416)
            )
            state = 'wrong' if wrong else 'failed'
            logger.info('Update race: {} did not answer ({})', url, exc)
        with lock:
            record['state'] = state
            record['at'] = time.monotonic() - began
            record['data'] = bytes(data[:probe]) if state == 'done' else b''
            lock.notify_all()

    for url in urls:
        threading.Thread(target=one, args=(url,), name='dannify-update-race', daemon=True).start()
    deadline = began + limit
    graced = False
    with lock:
        while True:
            now = time.monotonic()
            if all(r['state'] != 'going' for r in results.values()):
                break
            if not graced and any(r['state'] == 'done' for r in results.values()):
                graced = True
                # The winner is known; others that are nearly there get a
                # moment to show it, for the order to fall back in.
                deadline = min(deadline, now + RACE_GRACE)
            if now >= deadline:
                break
            lock.wait(min(0.1, max(0.0, deadline - now)))
        stop.set()
        seen = {u: dict(r) for u, r in results.items()}

    def key(url: str) -> tuple:
        r = seen[url]
        whole_only = 1 if r['ranges'] is False else 0
        if r['state'] == 'done':
            return (0, whole_only, 0, r['at'], urls.index(url))
        if r['state'] in ('going', 'short', 'whole'):
            return (0, whole_only, 1, -r['got'], urls.index(url))
        return (1, 0, 2, 0, urls.index(url))

    ordered = sorted((u for u in urls if seen[u]['state'] != 'wrong'), key=key)
    best = seen[ordered[0]] if ordered else {}
    learned: dict[str, Any] = {
        'ranges': {u: r['ranges'] for u, r in seen.items()},
        'bytes': (ordered[0], start, best['data']) if best.get('state') == 'done' and best.get('data') else None,
    }

    def said(url: str) -> str:
        r = seen[url]
        host = url.split('/')[2] if url.count('/') >= 2 else url
        if r['state'] == 'done':
            return f"{host} {r['at'] * 1000:.0f} ms"
        if r['state'] in ('failed', 'wrong'):
            return f'{host} {r["state"]}'
        return f"{host} {r['got'] // 1024} KB in time"

    logger.info('Update race: {}', ', '.join(said(u) for u in urls))
    return ordered, learned


# ---------------------------------------------------------------------------
# One download, in pieces
# ---------------------------------------------------------------------------


class _Job:
    def __init__(self, places: list[_Place], partial: Path, total: int, fixed: bool, sha256: str,
                 tag: str, holes: list[tuple[int, Optional[int]]], pause: float, fresh: bool,
                 want_ranges: bool) -> None:
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.stop = threading.Event()
        self.places = places
        self.total = total  # 0 while not known
        self.fixed = fixed  # the size is the signed manifest's, not a hint
        self.sha256 = sha256
        self.tag = tag  # the validator what is kept was fetched under (If-Range)
        self.want_ranges = want_ranges
        self.pieces = [_Piece(a, b) for a, b in holes]
        self.pause = pause
        self.handle = open(partial, 'w+b' if fresh or not partial.exists() else 'r+b')
        if total:
            self._reserve(total)
        self.active = 0
        self.dirty = True
        self.error: Optional[BaseException] = None
        self.restarts = 0
        self.went_back = False
        self.used: set[str] = set()

    # -- what is in --------------------------------------------------------

    def _reserve(self, size: int) -> None:
        # The whole size up front: a full disk says so now, not near the end.
        self.handle.seek(0, os.SEEK_END)
        if self.handle.tell() < size:
            self.handle.truncate(size)

    def holes(self) -> list[list[Optional[int]]]:
        return sorted(([p.pos, p.end] for p in self.pieces if p.end is None or p.pos < p.end),
                      key=lambda h: h[0] or 0)

    def done_bytes(self) -> int:
        with self.lock:
            if not self.total:
                return sum(p.pos for p in self.pieces)
            return self.total - sum(p.left() for p in self.pieces)

    def complete(self) -> bool:
        with self.lock:
            return bool(self.total) and all(p.end is not None and p.pos >= p.end for p in self.pieces)

    def save(self, mapfile: Path) -> None:
        with self.lock:
            if not self.dirty or not self.total:
                return
            self.handle.flush()
            state = {'v': 1, 'size': self.total, 'sha256': self.sha256, 'tag': self.tag, 'holes': self.holes()}
            self.dirty = False
        _write_map(mapfile, state)

    # -- connections -------------------------------------------------------

    def can_split(self) -> bool:
        with self.lock:
            return bool(self.total) and any(p.ranges for p in self.places if not p.bad)

    def take(self, owner: int) -> Optional[_Piece]:
        """A piece for a connection: one nobody has, else half of the biggest."""

        with self.lock:
            for piece in self.pieces:
                if piece.owner is None and (piece.end is None or piece.pos < piece.end):
                    piece.owner = owner
                    return piece
            if not self.total or not any(p.ranges for p in self.places if not p.bad):
                return None
            going = [p for p in self.pieces if p.owner is not None and p.end is not None]
            biggest = max(going, key=lambda p: p.left(), default=None)
            if biggest is None or biggest.left() < SPLIT_MIN:
                return None
            middle = biggest.pos + biggest.left() // 2
            piece = _Piece(middle, biggest.end, owner)
            biggest.end = middle
            self.pieces.append(piece)
            self.dirty = True
            return piece

    def give_back(self, piece: _Piece) -> None:
        with self.lock:
            piece.owner = None
            self.dirty = True
        self.wake.set()

    def finished(self, piece: _Piece) -> bool:
        with self.lock:
            return piece.end is not None and piece.pos >= piece.end

    def pick(self, piece: _Piece) -> Optional[_Place]:
        """The best place for *piece* now: the race's order, skipping places
        that serve something else, places that just failed while another is
        not resting, and (for a piece that does not start at the beginning)
        places that cannot answer a range."""

        now = time.monotonic()
        with self.lock:
            usable = [p for p in self.places if not p.bad and not (p.ranges is False and piece.pos > 0)]
        if not usable:
            return None
        ready = [p for p in usable if p.cool_until <= now]
        return ready[0] if ready else min(usable, key=lambda p: p.cool_until)

    def whole_only_left(self) -> bool:
        with self.lock:
            return any(not p.bad and p.ranges is False for p in self.places)

    def learn(self, place: _Place, size: int, ranges: Optional[bool], tag: str = '') -> None:
        """What an answer said: the file's size, whether ranges work there,
        and (with no hash to go by) which copy of the file it is."""

        with self.lock:
            if ranges is not None:
                place.ranges = ranges
            if tag and not self.sha256 and not self.tag:
                self.tag = tag
                self.dirty = True
            if not size:
                return
            if self.total and size != self.total:
                raise _WrongPlace(f'{size} bytes, not {self.total}')
            if not self.total:
                self.total = size
                for piece in self.pieces:
                    if piece.end is None:
                        piece.end = size
                self._reserve(size)
                self.dirty = True

    def write(self, piece: _Piece, data: bytes, url: str) -> bool:
        """Put *data* in at *piece*'s place. False when the piece is done
        (it may have been cut short for another connection) or the download
        stopped."""

        with self.lock:
            if self.stop.is_set():
                return False
            room = len(data) if piece.end is None else piece.end - piece.pos
            if room <= 0:
                return False
            take = data if len(data) <= room else data[:room]
            self.handle.seek(piece.pos)
            self.handle.write(take)
            piece.pos += len(take)
            self.used.add(url)
            self.dirty = True
            return piece.end is None or piece.pos < piece.end

    def ended(self, piece: _Piece) -> None:
        """A whole-file answer of no stated size came to its end: that is the size."""

        with self.lock:
            if piece.end is None:
                piece.end = piece.pos
                self.total = piece.pos
                self.dirty = True

    def from_the_start(self, piece: _Piece, size: int) -> bool:
        """Start the file again from its first byte on this connection, when
        it is the only one going: the file changed since what is kept was
        fetched, or no place can carry it on from the middle."""

        with self.lock:
            if self.active > 1 or self.restarts >= 2 * max(1, len(self.places)):
                return False
            self.restarts += 1
            self.pieces = [piece]
            piece.pos = 0
            if size and not self.fixed:
                self.total = size
            piece.end = self.total or None
            self.tag = ''
            self.went_back = True
            self.dirty = True
            return True

    def failed(self, place: _Place, exc: BaseException, wrong: bool = False) -> None:
        with self.lock:
            if wrong:
                place.bad = True
            else:
                place.cool_until = time.monotonic() + COOL
            self.error = exc
        logger.info('Update piece from {} stopped ({}); going on elsewhere', place.url, exc)

    def others_usable(self, place: _Place) -> bool:
        with self.lock:
            return any(p is not place and not p.bad for p in self.places)

    def all_wrong(self) -> bool:
        with self.lock:
            return all(p.bad for p in self.places)

    def leave(self) -> None:
        with self.lock:
            self.active -= 1
        self.wake.set()


def _stream(job: _Job, place: _Place, piece: _Piece) -> None:
    """Read *piece* from *place* until it is done, the line drops, or the
    place stalls. What arrives is kept, whatever happens after."""

    start = piece.pos
    headers = {'User-Agent': USER_AGENT}
    ranged = start > 0 or job.want_ranges or bool(job.total)
    if_range = bool(job.tag) and start > 0 and not job.sha256
    if ranged:
        end = '' if piece.end is None else str(piece.end - 1)
        headers['Range'] = f'bytes={start}-{end}'
        if if_range:
            headers['If-Range'] = job.tag
    request = urllib.request.Request(place.url, headers=headers)
    with urllib.request.urlopen(request, timeout=STALL) as response:
        status, answer = _status(response), _headers(response)
        length = _int(answer.get('Content-Length'))
        tag = str(answer.get('ETag') or answer.get('Last-Modified') or '')
        if status == 206:
            first, size = _content_range(answer)
            if first != start:
                raise _WrongPlace('answered another range')
            job.learn(place, size, True, tag)
        elif status == 200:
            if start > 0:
                # The whole file, not the range: with If-Range, the file
                # changed since the kept part was fetched (a different file
                # is never spliced on); without, this place ignores ranges.
                if not (if_range and job.from_the_start(piece, length)):
                    raise _NoRanges()
            job.learn(place, length, False if ranged else None, tag)
        else:
            raise _WrongPlace(f'answered {status}')
        read = _reader(response)
        mark_at, mark_pos = time.monotonic(), piece.pos
        while True:
            chunk = read(CHUNK)
            if not chunk:
                break
            if not job.write(piece, chunk, place.url):
                return
            now = time.monotonic()
            if now - mark_at >= SLOW_WINDOW:
                if piece.pos - mark_pos < SLOW_BYTES and job.others_usable(place):
                    raise _Slow(f'only {piece.pos - mark_pos} bytes in {SLOW_WINDOW:.0f}s')
                mark_at, mark_pos = now, piece.pos
    if piece.end is None:
        job.ended(piece)
    elif piece.pos < piece.end:
        raise ConnectionError(f'closed early, {piece.end - piece.pos} bytes short')


def _work(job: _Job, owner: int, piece: Optional[_Piece]) -> None:
    misses = 0
    try:
        if piece is None:
            piece = job.take(owner)
        while piece is not None and not job.stop.is_set():
            place = job.pick(piece)
            if place is None:
                # Nowhere can carry this piece on from where it is: from the
                # start, if a place that only sends whole files is left.
                if piece.pos > 0 and job.whole_only_left() and job.from_the_start(piece, 0):
                    continue
                job.give_back(piece)
                return
            before = piece.pos
            try:
                _stream(job, place, piece)
            except _WrongPlace as exc:
                job.failed(place, exc, wrong=True)
            except _NoRanges:
                with job.lock:
                    place.ranges = False
            except urllib.error.HTTPError as exc:
                _close(exc)
                # Not there (or not that size there) is for good; anything
                # else may pass.
                job.failed(place, exc, wrong=exc.code in (404, 410, 416))
            except FAILURES as exc:
                job.failed(place, exc)
            if job.finished(piece):
                piece = job.take(owner)
                misses = 0
                continue
            if piece.pos > before:
                misses = 0
                continue
            misses += 1
            if misses % max(1, len(job.places)) == 0:
                time.sleep(job.pause)
            if misses >= 2 * len(job.places):
                job.give_back(piece)
                return
    except BaseException as exc:  # noqa: BLE001  (a piece is never left with a connection that is gone)
        job.error = exc
        if piece is not None:
            job.give_back(piece)
    finally:
        job.leave()


def _start(job: _Job, owner: int, piece: Optional[_Piece]) -> None:
    with job.lock:
        job.active += 1
    threading.Thread(target=_work, args=(job, owner, piece), name='dannify-update-fetch', daemon=True).start()


# ---------------------------------------------------------------------------
# What is kept between tries
# ---------------------------------------------------------------------------


def _write_map(mapfile: Path, state: dict[str, Any]) -> None:
    fresh = mapfile.with_name(mapfile.name + '.new')
    try:
        fresh.write_text(json.dumps(state), encoding='utf-8')
        os.replace(fresh, mapfile)
    except OSError:
        logger.opt(exception=True).debug('the record of the update download was not written')


_Holes = list[tuple[int, Optional[int]]]


def _kept(partial: Path, total: int, sha256: str) -> tuple[_Holes, int, str, bool]:
    """(holes, size, validator, resumed) for what a try before this one left.

    Its own record first (<name>.part.map). Then a partial copy left by a
    version before 5.2, whose validator (an ETag, <name>.part.tag) says which
    file it is of: carried on from its end, only on a server that still has
    that same file (If-Range). Anything else starts again.
    """

    fresh: tuple[_Holes, int, str, bool] = ([(0, total or None)], total, '', False)
    if not partial.is_file():
        return fresh
    mapfile = partial.with_name(partial.name + MAP_SUFFIX)
    try:
        state = json.loads(mapfile.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        state = None
    if isinstance(state, dict):
        size, holes = _int(state.get('size')), state.get('holes')
        same = (
            size > 0 and isinstance(holes, list)
            and (not total or size == total)
            and str(state.get('sha256') or '') == sha256
            and partial.stat().st_size >= size
        )
        if not same:
            return fresh
        out: _Holes = []
        for hole in holes:
            if not (isinstance(hole, list) and len(hole) == 2):
                return fresh
            a, b = _int(hole[0]), _int(hole[1])
            if not 0 <= a <= b <= size:
                return fresh
            if a < b:
                out.append((a, b))
        return out, size, str(state.get('tag') or ''), True
    try:
        tag = partial.with_name(partial.name + TAG_SUFFIX).read_text(encoding='utf-8').strip()
    except OSError:
        tag = ''
    have = partial.stat().st_size
    if tag and have and not sha256 and (not total or have < total):
        return [(have, total or None)], total, tag, True
    return fresh


def discard(partial: Path) -> None:
    """Throw away a partial copy and everything said about it."""

    for path in (partial, *_records(partial)):
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        except OSError:
            logger.opt(exception=True).debug('could not remove {}', path)


def _records(partial: Path) -> list[Path]:
    return [partial.with_name(partial.name + MAP_SUFFIX), partial.with_name(partial.name + MAP_SUFFIX + '.new'),
            partial.with_name(partial.name + TAG_SUFFIX)]


class _Outcome:
    def __init__(self) -> None:
        self.resumed = False
        self.used: set[str] = set()
        self.order: list[str] = []


def _attempt(urls: list[str], partial: Path, size: int, sha256: str,
             progress: Optional[Callable[[int, int], None]], pause: float, connections: int,
             fresh: bool) -> _Outcome:
    """Bring *partial* to its whole size from *urls*; raise if it cannot be."""

    outcome = _Outcome()
    outcome.order = list(urls)
    fixed = bool(size and sha256)
    if fresh:
        discard(partial)
        holes, total, tag, resumed = [(0, (size if fixed else 0) or None)], (size if fixed else 0), '', False
    else:
        holes, total, tag, resumed = _kept(partial, size if fixed else 0, sha256)
    outcome.resumed = resumed
    if resumed and not holes:
        return outcome  # everything is in: only the checks are left
    places = [_Place(u) for u in urls]
    left = sum(0 if b is None else b - a for a, b in holes) if total else 0

    first: Optional[tuple[str, int, bytes]] = None
    if len(places) > 1 and total and left >= RACE_MIN:
        ordered, learned = race(urls, start=holes[0][0], total=total if fixed else 0)
        if ordered:
            places = [_Place(u) for u in ordered] + [p for p in places if p.url not in ordered]
            for place in places:
                place.ranges = learned['ranges'].get(place.url)
            first = learned['bytes']
        else:
            logger.info('Update race: no place answered; trying them in turn')
        outcome.order = [p.url for p in places]

    job = _Job(places, partial, total, fixed, sha256, tag, holes, pause,
               fresh=fresh or not resumed, want_ranges=bool(size) or resumed)
    mapfile = partial.with_name(partial.name + MAP_SUFFIX)
    try:
        if first is not None and job.pieces and job.pieces[0].pos == first[1]:
            job.write(job.pieces[0], first[2], first[0])
        piece = job.pieces[0]
        piece.owner = 0
        _start(job, 0, piece)
        helpers = False
        last_save = time.monotonic()
        last_said = -1
        while True:
            job.wake.wait(TICK)
            job.wake.clear()
            if not helpers and connections > 1 and job.can_split():
                helpers = True
                for owner in range(1, connections):
                    _start(job, owner, None)
            done = job.done_bytes()
            if progress is not None and done != last_said:
                last_said = done
                progress(done, job.total)
            now = time.monotonic()
            if now - last_save >= SAVE_EVERY:
                last_save = now
                job.save(mapfile)
            with job.lock:
                active = job.active
            if active <= 0:
                break
        job.save(mapfile)
        outcome.used = set(job.used)
        if job.went_back:
            outcome.resumed = False
        if progress is not None:
            progress(job.done_bytes(), job.total)
        if not job.complete():
            if job.all_wrong():
                if resumed:
                    raise _AllWrong('every place has another file than the one kept from before')
                raise RuntimeError(f'no place has the update file as the release describes it ({job.error})')
            error = job.error
            if isinstance(error, FAILURES):
                raise error
            raise RuntimeError(f'the update could not be fetched ({error})' if error else
                               'nowhere to fetch the update from')
        return outcome
    finally:
        job.stop.set()
        try:
            job.handle.flush()
            if job.complete():
                job.handle.truncate(job.total)
        except OSError:
            pass
        job.handle.close()


def _check(partial: Path, sha256: str, verify: Optional[Callable[[Path], None]]) -> None:
    """Raise Wrong unless *partial* is the file asked for. Trouble only
    asking (the signature could not be fetched just now) is raised as it is,
    and the finished file is kept to be checked again next time."""

    if sha256:
        digest = hashlib.sha256()
        with open(partial, 'rb') as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b''):
                digest.update(chunk)
        if digest.hexdigest() != sha256:
            raise Wrong('the download does not match the release')
    if verify is not None:
        try:
            verify(partial)
        except FAILURES:
            raise
        except Exception as exc:  # noqa: BLE001  (a refusal: the bytes are not the release's)
            raise Wrong(str(exc) or 'the download did not check out', hash_ok=bool(sha256)) from exc


def fetch(urls: list[str], partial: Path, size: int = 0, sha256: str = '',
          verify: Optional[Callable[[Path], None]] = None,
          progress: Optional[Callable[[int, int], None]] = None,
          pause: Optional[float] = None, connections: Optional[int] = None) -> Path:
    """Fetch one file into *partial* from *urls* (each the same file), and
    return it once it is whole and has passed *sha256* (when given) and
    *verify* (the caller's own check, which raises if the file is not right).

    *size* and *sha256* come from the signed manifest when there is one; a
    size without its hash is only a hint. *progress* hears (bytes in, whole
    size or 0) a few times a second.

    A file that does not check out is thrown away, and each place is then
    tried alone from the start, so one serving bad bytes is found and passed
    over (one that was the only source of the bad file is not asked again).
    Raises Wrong when no place has the right file, and what the network said
    when none could be reached; what did arrive is kept for the next try.
    """

    urls = list(dict.fromkeys(u for u in urls if u))
    if not urls:
        raise RuntimeError('nowhere to fetch the update from')
    partial = Path(partial)
    pause = PAUSE if pause is None else pause
    connections = CONNECTIONS if connections is None else max(1, connections)
    try:
        outcome = _attempt(urls, partial, size, sha256, progress, pause, connections, fresh=False)
    except _AllWrong:
        logger.info('What was kept of the update is of another file; starting again')
        outcome = _attempt(urls, partial, size, sha256, progress, pause, connections, fresh=True)
    try:
        _check(partial, sha256, verify)
    except Wrong as first:
        discard(partial)
        if first.hash_ok:
            raise
        known_bad = set(outcome.used) if len(outcome.used) == 1 and not outcome.resumed else set()
        last: BaseException = first
        for url in outcome.order:
            if url in known_bad:
                continue
            logger.info('The update did not check out; fetching it from {} alone', url)
            try:
                _attempt([url], partial, size, sha256, progress, pause, connections, fresh=True)
                _check(partial, sha256, verify)
                break
            except Wrong as exc:
                logger.info('The update from {} did not check out either', url)
                discard(partial)
                if exc.hash_ok:
                    raise
                last = exc
            except Exception as exc:  # noqa: BLE001  (the next place may have it)
                logger.info('The update was not fetched from {} ({})', url, exc)
                last = exc
        else:
            raise last
    for path in _records(partial):
        try:
            path.unlink()
        except OSError:
            pass
    return partial

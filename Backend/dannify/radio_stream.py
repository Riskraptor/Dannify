"""Playing a live radio station: its stream, through Dannify.

The window could point its player straight at a station's address, and that
fails in more ways than it works: an http:// station is refused by a page that
is not itself http, a station on another server cannot be fed through the
sound engine (equalizer, levelling) without its permission, and most stations
never give it. So the stream comes through the backend, as the window's own:

* ``open_station``: the station's address, followed through redirects and
  playlist files (.pls, .m3u) to the stream itself, and relayed as it comes.
  The song a station says it is playing (its ICY "StreamTitle") is taken out of
  the stream on the way and kept for ``now_playing``: reading it costs nothing,
  the bytes go by anyway.
* A station that streams in pieces (HLS, an .m3u8 address) is played either
  by the window itself, when it can (``hls_playlist``: the playlist with every
  address in it pointed back here), or joined into one stream by the media
  tool on the way (``open_station`` again).
* ``logo``: the station's picture, kept on disk, or one drawn from its name,
  so the cover is always the window's own (the colours of the app are taken
  from it, and a phone's notification shows it).

Only stations Radio Browser listed, or the app's own list has (radio_extra.json),
are ever fetched (by id, radio.known), and never an address on this device or
this network: the window cannot make the backend fetch anything else.
"""

from __future__ import annotations

import colorsys
import hashlib
import html
import ipaddress
import json
import os
import queue
import re
import secrets
import socket
import ssl
import struct
import subprocess
import threading
import time
import unicodedata
import zlib
from collections import OrderedDict, deque
from pathlib import Path
from typing import Any, Callable, Iterator, Optional
from urllib.parse import urljoin, urlsplit

import requests
from loguru import logger

from . import radio

TIMEOUT = (8, 20)
CHUNK = 16 * 1024
MOST_REDIRECTS = 5
SMALL = 512 * 1024  # the most read of a playlist or a picture


class StreamError(Exception):
    """A station that could not be played, and one word for why."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


# ---------------------------------------------------------------------------
# Fetching only what is out there
# ---------------------------------------------------------------------------

def _public(url: str) -> bool:
    """Whether *url* is on the internet, not on this device or its network."""

    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    if parts.scheme not in ('http', 'https') or not parts.hostname:
        return False
    try:
        port = parts.port or (443 if parts.scheme == 'https' else 80)
        found = socket.getaddrinfo(parts.hostname, port, proto=socket.IPPROTO_TCP)
    except (OSError, ValueError):
        return False
    if not found:
        return False
    for entry in found:
        try:
            address = ipaddress.ip_address(entry[4][0].split('%', 1)[0])
        except ValueError:
            return False
        if not address.is_global:
            return False
    return True


_lock = threading.Lock()
_http: Optional[requests.Session] = None


def _session() -> requests.Session:
    global _http
    with _lock:
        if _http is None:
            made = requests.Session()
            made.headers['User-Agent'] = radio.USER_AGENT
            made.headers['Accept'] = '*/*'
            _http = made
        return _http


class _Reply:
    """A response being read: its status, headers (lower-case names), where
    it ended up, and its body in pieces."""

    def __init__(
        self, status: int, headers: dict[str, str], url: str, chunks: Iterator[bytes], close: Callable[[], None],
        release: Optional[Callable[[], None]] = None,
    ):
        self.status = status
        self.headers = headers
        self.url = url
        self.chunks = chunks
        self.close = close
        # Read to its end, the connection goes back to be used again (the
        # next piece of an HLS station, the next picture from the same place).
        self.release = release or close

    @property
    def type(self) -> str:
        return self.headers.get('content-type', '').split(';', 1)[0].strip().lower()

    def read_some(self, most: int = SMALL) -> bytes:
        got = bytearray()
        ended = False
        try:
            for chunk in self.chunks:
                got += chunk
                if len(got) >= most:
                    break
            else:
                ended = True
        finally:
            (self.release if ended else self.close)()
        return bytes(got[:most])


def _old_server(exc: BaseException) -> bool:
    """A Shoutcast server of the first kind, which answers "ICY 200 OK"
    where everything else says HTTP: Python's own client will not read it."""

    todo: list[BaseException] = [exc]
    looked: set[int] = set()
    while todo and len(looked) < 20:
        err = todo.pop()
        if id(err) in looked:
            continue
        looked.add(id(err))
        if type(err).__name__ == 'BadStatusLine' or 'ICY 200' in str(err):
            return True
        inner = [a for a in getattr(err, 'args', ()) if isinstance(a, BaseException)]
        todo.extend(e for e in (err.__cause__, err.__context__, *inner) if e is not None)
    return False


def _open_plain(url: str, metadata: bool) -> _Reply:
    """*url* asked by hand (HTTP/1.0), for a server that answers "ICY 200"."""

    parts = urlsplit(url)
    secure = parts.scheme == 'https'
    port = parts.port or (443 if secure else 80)
    sock = socket.create_connection((parts.hostname, port), timeout=TIMEOUT[0])
    try:
        if secure:
            try:
                import certifi  # noqa: PLC0415

                context = ssl.create_default_context(cafile=certifi.where())
            except ImportError:
                context = ssl.create_default_context()
            sock = context.wrap_socket(sock, server_hostname=parts.hostname)
        sock.settimeout(TIMEOUT[1])
        path = (parts.path or '/') + (f'?{parts.query}' if parts.query else '')
        lines = [f'GET {path} HTTP/1.0', f'Host: {parts.netloc}', f'User-Agent: {radio.USER_AGENT}', 'Accept: */*']
        if metadata:
            lines.append('Icy-MetaData: 1')
        sock.sendall(('\r\n'.join(lines) + '\r\n\r\n').encode('latin-1'))
        reader = sock.makefile('rb')
        status_line = reader.readline(1024).decode('latin-1', 'replace').split()
        status = int(status_line[1]) if len(status_line) > 1 and status_line[1].isdigit() else 0
        headers: dict[str, str] = {}
        for _ in range(100):
            line = reader.readline(8192)
            if line in (b'\r\n', b'\n', b''):
                break
            name, _, value = line.decode('latin-1', 'replace').partition(':')
            headers[name.strip().lower()] = value.strip()
    except BaseException:
        sock.close()
        raise

    def chunks() -> Iterator[bytes]:
        while True:
            piece = reader.read1(CHUNK) if hasattr(reader, 'read1') else reader.read(CHUNK)
            if not piece:
                return
            yield piece

    def close() -> None:
        try:
            reader.close()
        finally:
            sock.close()

    return _Reply(status, headers, url, chunks(), close)


def _open(url: str, metadata: bool = False, timeout: tuple[int, int] = TIMEOUT) -> _Reply:
    """*url*, followed through redirects, each one checked to be out there."""

    for _ in range(MOST_REDIRECTS + 1):
        if not _public(url):
            raise StreamError('refused')
        headers = {'Icy-MetaData': '1'} if metadata else {}
        try:
            reply = _session().get(url, headers=headers, stream=True, timeout=timeout, allow_redirects=False)
        except requests.ConnectionError as exc:
            if _old_server(exc):
                try:
                    return _open_plain(url, metadata)
                except OSError as exc2:
                    raise StreamError('no_answer') from exc2
            raise StreamError('no_answer') from exc
        except requests.Timeout as exc:
            raise StreamError('timeout') from exc
        except requests.RequestException as exc:
            raise StreamError('no_answer') from exc
        if reply.status_code in (301, 302, 303, 307, 308) and reply.headers.get('location'):
            url = urljoin(url, reply.headers['location'])
            reply.close()
            continue
        if reply.status_code != 200:
            reply.close()
            raise StreamError('gone' if reply.status_code in (403, 404, 410) else 'no_answer')
        raw = getattr(reply, 'raw', None)
        if raw is not None and hasattr(raw, 'read1'):
            chunks = _decoded_pieces(raw)
            release = getattr(raw, 'release_conn', reply.close)
        else:
            chunks, release = reply.iter_content(chunk_size=CHUNK), reply.close
        return _Reply(reply.status_code, {k.lower(): v for k, v in reply.headers.items()}, url, chunks, reply.close, release)
    raise StreamError('no_answer')


def _decoded_pieces(raw) -> Iterator[bytes]:
    """A response's body as it arrives: whatever has come, at once (asking for
    a set amount waited for all of it, two seconds of a slow station before
    its first sound), with a compressed answer (a playlist sent gzipped) undone."""

    while True:
        piece = raw.read1(CHUNK, decode_content=True)
        if not piece:
            return
        yield piece


def _fetch(url: str, most: int = SMALL, timeout: tuple[int, int] = (6, 12), lists_only: bool = False) -> tuple[str, bytes, str]:
    """A small thing whole: ``(content type, body, final address)``. With
    *lists_only*, a stream of sound is refused at once instead of read."""

    reply = _open(url, timeout=timeout)
    kind = reply.type
    if lists_only and kind.startswith(('audio/', 'video/')) and kind not in _PLAYLIST_TYPES:
        reply.close()
        raise StreamError('not_hls')
    return kind, reply.read_some(most), reply.url


# ---------------------------------------------------------------------------
# What the address turned out to be
# ---------------------------------------------------------------------------

_PLAYLIST_TYPES = ('audio/x-scpls', 'application/pls+xml', 'audio/x-mpegurl', 'audio/mpegurl', 'application/x-mpegurl',
                   'application/vnd.apple.mpegurl', 'video/x-ms-asf', 'audio/x-ms-wax')


def first_address(body: bytes, base: str) -> str:
    """The first stream a playlist file (.pls, .m3u, .asx) names, or ''."""

    text = body.decode('utf-8', 'replace')
    candidates = re.findall(r'(?im)^\s*file\d+\s*=\s*(\S+)\s*$', text)  # .pls
    if not candidates:
        candidates = re.findall(r'(?i)<ref\s+href\s*=\s*"([^"]+)"', text)  # .asx
    if not candidates and '<' not in text[:200]:  # .m3u: every line not a comment
        candidates = [
            line.strip() for line in text.splitlines()
            if line.strip() and not line.strip().startswith('#') and not re.search(r'\s', line.strip())
        ]
    for line in candidates:
        address = urljoin(base, line)
        if address.lower().startswith(('http://', 'https://')):
            return address
    return ''


def is_hls(body: bytes) -> bool:
    head = body[:4096].lstrip(b'\xef\xbb\xbf \r\n\t')
    return head.startswith(b'#EXTM3U') and b'#EXT-X-' in body


_TYPES = {
    'audio/mpeg': 'audio/mpeg', 'audio/mp3': 'audio/mpeg', 'audio/mpeg3': 'audio/mpeg', 'audio/x-mpeg': 'audio/mpeg',
    'audio/aac': 'audio/aac', 'audio/aacp': 'audio/aac', 'audio/x-aac': 'audio/aac', 'audio/x-hx-aac-adts': 'audio/aac',
    'audio/mp4': 'audio/mp4', 'audio/m4a': 'audio/mp4',
    'application/ogg': 'audio/ogg', 'audio/ogg': 'audio/ogg', 'audio/opus': 'audio/ogg', 'audio/vorbis': 'audio/ogg',
    'audio/flac': 'audio/flac', 'audio/x-flac': 'audio/flac', 'audio/wav': 'audio/wav', 'audio/x-wav': 'audio/wav',
}


def audio_type(content_type: str, codec: str) -> str:
    """What the window is told the stream is: a type it reads, from what the
    station said (aacp is AAC, as far as a player is concerned)."""

    found = _TYPES.get(content_type)
    if found:
        return found
    codec = (codec or '').upper()
    if codec.startswith('AAC'):
        return 'audio/aac'
    if codec in ('OGG', 'OPUS', 'VORBIS'):
        return 'audio/ogg'
    if codec == 'FLAC':
        return 'audio/flac'
    return 'audio/mpeg'


# ---------------------------------------------------------------------------
# The song a station says it is playing
# ---------------------------------------------------------------------------

_now: 'OrderedDict[str, tuple[str, float]]' = OrderedDict()


def _note_title(uuid: str, title: str) -> None:
    with _lock:
        _now[uuid] = (title, time.time())
        _now.move_to_end(uuid)
        while len(_now) > 200:
            _now.popitem(last=False)


def now_playing(uuid: str) -> dict[str, Any]:
    """``{title, at}``: the last title the station sent, or an empty title."""

    with _lock:
        title, at = _now.get(str(uuid or '').lower(), ('', 0.0))
    return {'title': title, 'at': int(at)}


# An emoji some stations' software writes out as its code instead of sending
# it: "🟡", or the same with the backslashes lost ("ud83dudfe1"),
# which showed as those letters in the player and the notification. Only a
# whole pair (a high half then a low half) is taken as an emoji, so ordinary
# words are left alone; a lone "\uXXXX" with its backslash is a character.
_WRITTEN_PAIR = re.compile(r'\\?u(d[89ab][0-9a-f]{2})\\?u(d[c-f][0-9a-f]{2})', re.I)
_WRITTEN_ONE = re.compile(r'\\u([0-9a-f]{4})', re.I)


def _unwritten(text: str) -> str:
    def pair(m: 're.Match[str]') -> str:
        high, low = int(m.group(1), 16), int(m.group(2), 16)
        return chr(0x10000 + ((high - 0xD800) << 10) + (low - 0xDC00))

    def one(m: 're.Match[str]') -> str:
        code = int(m.group(1), 16)
        return '' if 0xD800 <= code <= 0xDFFF else chr(code)

    return _WRITTEN_ONE.sub(one, _WRITTEN_PAIR.sub(pair, text))


def stream_title(meta: bytes) -> Optional[str]:
    """The title in an ICY metadata block (``StreamTitle='…';``), or None
    when the block has none. An empty title is the station saying nothing."""

    found = re.search(rb"StreamTitle='(.*?)';", meta, re.S)
    if not found:
        return None
    raw = found.group(1)
    try:
        text = raw.decode('utf-8')
    except UnicodeDecodeError:
        text = raw.decode('cp1252', 'replace')
    return ' '.join(_unwritten(text).replace('\x00', '').split())[:300]


class IcyReader:
    """Takes a station's metadata out of its stream: fed what arrives, it
    gives back the sound alone and calls *on_title* with each title."""

    def __init__(self, every: int, on_title: Callable[[str], None]) -> None:
        self.every = every
        self.on_title = on_title
        self.left = every  # sound to go before the next block
        self.need = -1  # metadata bytes still to come; -1 while in the sound
        self.meta = bytearray()

    def feed(self, data: bytes) -> bytes:
        if self.every <= 0:
            return data
        out = bytearray()
        i, n = 0, len(data)
        while i < n:
            if self.need == -1:
                take = min(self.left, n - i)
                out += data[i:i + take]
                i += take
                self.left -= take
                if self.left == 0:
                    self.need = -2  # the next byte is the block's length
            elif self.need == -2:
                self.need = data[i] * 16
                i += 1
                self.meta.clear()
                if self.need == 0:
                    self.need, self.left = -1, self.every
            else:
                take = min(self.need, n - i)
                self.meta += data[i:i + take]
                i += take
                self.need -= take
                if self.need == 0:
                    title = stream_title(bytes(self.meta))
                    if title is not None:
                        self.on_title(title)
                    self.need, self.left = -1, self.every
        return bytes(out)


# ---------------------------------------------------------------------------
# Playing one
# ---------------------------------------------------------------------------

def _connect(url: str) -> tuple[_Reply, bytes]:
    """The stream at *url*, followed through one playlist file if it is one.
    Returns the reply and what of its body was already read to tell."""

    reply = _open(url, metadata=True)
    for _ in range(2):
        kind = reply.type
        path = urlsplit(reply.url).path.lower()
        looks_listed = kind in _PLAYLIST_TYPES or path.endswith(('.pls', '.m3u', '.m3u8', '.asx'))
        if kind.startswith('text/html'):
            reply.close()
            raise StreamError('not_audio')
        if not looks_listed:
            return reply, b''
        body = reply.read_some(SMALL)
        if is_hls(body):
            raise _Hls(reply.url)
        address = first_address(body, reply.url)
        if not address:
            raise StreamError('not_audio')
        reply = _open(address, metadata=True)
    return reply, b''


class _Hls(Exception):
    def __init__(self, url: str) -> None:
        super().__init__(url)
        self.url = url


# Where each station last played from, for the next time: the address its
# own sent us to in the end (through redirects and playlist files), tried
# first then. Kept beside Dannify's data (use_folder) so it lasts.
_works: 'OrderedDict[str, str]' = OrderedDict()
_works_file: Optional[Path] = None
WORKS_KEPT = 500


def use_folder(folder: Optional[Path]) -> None:
    """Where to keep what is learned about stations (once, at the first play)."""

    global _works_file
    if folder is None or _works_file is not None:
        return
    _works_file = Path(folder) / 'radio-streams.json'
    try:
        kept = json.loads(_works_file.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return
    if isinstance(kept, dict):
        with _lock:
            for uuid, url in list(kept.items())[-WORKS_KEPT:]:
                if isinstance(url, str) and url.lower().startswith(('http://', 'https://')):
                    _works[uuid] = url


def _note_works(uuid: str, url: str) -> None:
    with _lock:
        if _works.get(uuid) == url:
            return
        _works.pop(uuid, None)
        _works[uuid] = url
        while len(_works) > WORKS_KEPT:
            _works.popitem(last=False)
        snapshot = dict(_works)
    if _works_file is not None:
        try:
            _works_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = _works_file.with_suffix('.tmp')
            tmp.write_text(json.dumps(snapshot), encoding='utf-8')
            os.replace(tmp, _works_file)
        except OSError:
            pass


def worked(uuid: str) -> str:
    """Where *uuid* last played from, or ''."""

    with _lock:
        return _works.get(uuid, '')


def open_station(station: dict[str, Any], n: int = 0) -> tuple[str, Iterator[bytes]]:
    """Station *station*'s stream: ``(type, pieces)``.

    With *n* 0, every way it might play is tried at once (where it last played
    from, and each of its addresses), and the first to sound is the one heard;
    the window asks for another *n* only to try that address alone. Returns
    once the first sound has arrived, so a station that does not play fails
    here, as an error the window can act on, and not as a stream that never
    starts.
    """

    urls = station.get('urls') or []
    if not 0 <= n < len(urls):
        raise StreamError('gone')
    if n == 0:
        ready = _take_warm(station['uuid'])
        if ready is not None:
            return ready
    return _open_now(station, n)


def _open_now(station: dict[str, Any], n: int = 0) -> tuple[str, Iterator[bytes]]:
    urls = station.get('urls') or []
    if n:
        tries = [urls[n]]
    else:
        tries = []
        for url in [worked(station['uuid']), *urls]:
            if url and url not in tries:
                tries.append(url)
    mime, pieces, final = _first_to_sound(station, tries[:4])
    _note_works(station['uuid'], final)
    return mime, pieces


# The names of the servers a list's stations play from, looked up as the list
# is shown: finding a server's address took up to half a second of the wait
# after a tap, and looked up once, the system keeps it.
_named: 'OrderedDict[str, float]' = OrderedDict()
_naming = threading.BoundedSemaphore(8)
NAMES_FOR = 300.0


def warm_names(stations: list[dict[str, Any]], most: int = 24) -> None:
    """Look up the servers of the first *most* stations, in the background."""

    hosts: list[str] = []
    now = time.monotonic()
    with _lock:
        for station in stations[:most]:
            for url in [_works.get(station.get('uuid', ''), ''), *(station.get('urls') or [])[:1]]:
                host = urlsplit(url).hostname if url else None
                if host and host not in hosts and now - _named.get(host, -NAMES_FOR) >= NAMES_FOR:
                    _named[host] = now
                    _named.move_to_end(host)
                    hosts.append(host)
        while len(_named) > 1000:
            _named.popitem(last=False)

    def look(host: str) -> None:
        with _naming:
            try:
                socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
            except (OSError, UnicodeError):
                pass

    for host in hosts:
        threading.Thread(target=look, args=(host,), name='radio-name', daemon=True).start()


# A station about to be played, started ahead: a finger has landed on it, or
# the pointer rests on it. Most of the wait for a station is its own server
# answering (a second or three); begun as the finger lands, much of it is
# over by the time the tap is one. One at a time, kept a few seconds, and let
# go if nobody plays it.
WARM_FOR = 8.0
_warm: dict[str, Any] = {}


def warm_station(station: dict[str, Any]) -> bool:
    """Start opening *station* now, for open_station to take; whether it began."""

    uuid = station['uuid']
    with _lock:
        if _warm.get('uuid') == uuid and time.monotonic() - _warm['at'] < WARM_FOR:
            return False
        _let_go_warm()
        done = threading.Event()
        entry = {'uuid': uuid, 'at': time.monotonic(), 'done': done, 'value': None}
        _warm.clear()
        _warm.update(entry)

    def run() -> None:
        try:
            value = _open_now(station)
        except StreamError as exc:
            value = exc
        except Exception as exc:  # noqa: BLE001  (a warm-up must always end)
            value = StreamError('no_answer')
            logger.info('radio: a warm-up failed ({})', type(exc).__name__)
        with _lock:
            mine = _warm.get('done') is done
            if mine:
                _warm['value'] = value
        if not mine and not isinstance(value, StreamError):
            value[1].close()
        done.set()
        forget = threading.Timer(WARM_FOR, _forget_warm, args=(done,))
        forget.daemon = True
        forget.start()

    threading.Thread(target=run, name='radio-warm', daemon=True).start()
    return True


def _let_go_warm() -> None:
    """(Under _lock.) The warm-up there was, closed if it had opened."""

    value = _warm.get('value')
    if value is not None and not isinstance(value, StreamError):
        value[1].close()
    _warm.clear()


def _forget_warm(done: threading.Event) -> None:
    with _lock:
        if _warm.get('done') is done:
            _let_go_warm()


def _take_warm(uuid: str) -> Optional[tuple[str, Iterator[bytes]]]:
    """The warm-up for *uuid*, waited for if it is still opening; None when
    there is none, or it failed (the station is then opened as usual)."""

    with _lock:
        if _warm.get('uuid') != uuid or time.monotonic() - _warm['at'] > WARM_FOR + 20:
            return None
        done = _warm['done']
    done.wait(TIMEOUT[0] + TIMEOUT[1])
    with _lock:
        if _warm.get('done') is not done:
            return None
        value = _warm.get('value')
        _warm.clear()
    if value is None or isinstance(value, StreamError):
        return None
    return value


def _first_to_sound(station: dict[str, Any], tries: list[str]) -> tuple[str, Iterator[bytes], str]:
    if len(tries) == 1:
        return _play_from(station, tries[0])
    answers: 'queue.Queue[tuple[bool, Any]]' = queue.Queue()

    def attempt(url: str) -> None:
        try:
            answers.put((True, _play_from(station, url)))
        except StreamError as exc:
            answers.put((False, exc))
        except Exception as exc:  # noqa: BLE001  (a thread must always answer)
            logger.info('radio: an address failed ({})', type(exc).__name__)
            answers.put((False, StreamError('no_answer')))

    for url in tries:
        threading.Thread(target=attempt, args=(url,), name='radio-try', daemon=True).start()
    failures: list[StreamError] = []
    for waiting in range(len(tries), 0, -1):
        ok, value = answers.get()
        if ok:
            if waiting > 1:
                threading.Thread(target=_let_go, args=(answers, waiting - 1), name='radio-let-go', daemon=True).start()
            return value
        failures.append(value)
    # The plainest reason any address gave.
    order = ('gone', 'not_audio', 'no_sound', 'refused', 'timeout')
    raise min(failures, key=lambda f: order.index(f.reason) if f.reason in order else len(order))


def _let_go(answers: 'queue.Queue[tuple[bool, Any]]', count: int) -> None:
    """The ways that sounded after another had won: closed as they come."""

    for _ in range(count):
        ok, value = answers.get()
        if ok:
            value[1].close()


def _play_from(station: dict[str, Any], url: str) -> tuple[str, Iterator[bytes], str]:
    """One address of *station* played: ``(type, pieces, where it ended up)``."""

    uuid = station['uuid']
    try:
        if station.get('hls') and urlsplit(url).path.lower().endswith('.m3u8'):
            raise _Hls(url)
        reply, _ = _connect(url)
    except _Hls as hls:
        mime, pieces = _remux_hls(hls.url, station.get('codec') or '')
        return mime, pieces, hls.url
    try:
        every = int(reply.headers.get('icy-metaint') or 0)
    except ValueError:
        every = 0
    if every < 0 or every > 1_000_000:
        every = 0
    mime = audio_type(reply.type, station.get('codec') or '')
    reader = IcyReader(every, lambda title: _note_title(uuid, title))
    if every:
        _note_title(uuid, '')

    def pieces() -> Iterator[bytes]:
        try:
            for chunk in reply.chunks:
                sound = reader.feed(chunk)
                if sound:
                    yield sound
        except (requests.RequestException, OSError, ValueError) as exc:
            logger.info('radio: {} stopped ({})', uuid, type(exc).__name__)
        finally:
            reply.close()

    return mime, _primed(pieces()), reply.url


class _Primed:
    """A station's sound once its first piece has come; close() lets it go."""

    def __init__(self, first: bytes, rest: Iterator[bytes]) -> None:
        self.first = first
        self.rest = rest

    def __iter__(self) -> Iterator[bytes]:
        if self.first:
            first, self.first = self.first, b''
            yield first
        yield from self.rest

    def close(self) -> None:
        close = getattr(self.rest, 'close', None)
        if close:
            close()


def _primed(pieces: Iterator[bytes]) -> _Primed:
    """*pieces* once the first has come: none at all is a failure now."""

    try:
        first = next(pieces)
    except StopIteration:
        raise StreamError('no_sound') from None
    except (requests.RequestException, OSError) as exc:
        raise StreamError('no_answer') from exc
    return _Primed(first, pieces)


# ---------------------------------------------------------------------------
# A link someone gives ("Add a station")
# ---------------------------------------------------------------------------

# How long finding out what a link is may take in all, and how many stream
# links found on a station's own page are tried.
PROBE_SECONDS = 25.0
PAGE_TRIES = 6
_NO_NAME = {
    '', '-', 'no name', 'unspecified name', 'unnamed', 'stream', 'unknown', 'icecast', 'shoutcast', 'n/a', 'null',
    'none', 'default', 'live', 'radio', 'my station', 'this is my server name',
}


class _Page(Exception):
    """The link is a web page: a station's own player, perhaps."""

    def __init__(self, body: bytes, url: str) -> None:
        super().__init__(url)
        self.body = body
        self.url = url


def _said(value: Any, most: int) -> str:
    """What a stream says of itself in a header (its name, its genre), read
    as UTF-8 when it was sent so, and nothing for a name that is no name."""

    text = str(value or '')
    try:
        text = text.encode('latin-1').decode('utf-8')
    except (UnicodeEncodeError, UnicodeDecodeError):
        pass
    text = ' '.join(text.split())[:most]
    return '' if text.casefold() in _NO_NAME else text


def _sounds(kind: str, head: bytes) -> bool:
    """Whether a reply is sound: by its type, or, for one that does not say,
    by how its first bytes begin (MP3, AAC, Ogg, FLAC, MP4)."""

    if kind in _TYPES or kind.startswith('audio/'):
        return True
    if kind.startswith(('text/', 'image/', 'video/', 'font/')) or kind in ('application/json', 'application/xml', 'application/javascript'):
        return False
    if head.startswith((b'ID3', b'OggS', b'fLaC')) or head[4:8] == b'ftyp':
        return True
    for at in range(min(len(head) - 1, 4096)):
        if head[at] == 0xFF and head[at + 1] & 0xE0 == 0xE0:
            nxt = head.find(b'\xff', at + 2)
            # A frame's sync word, and another frame's after it.
            if 0 < nxt < at + 2048 and nxt + 1 < len(head) and head[nxt + 1] & 0xE0 == 0xE0:
                return True
    return False


def _probe_stream(url: str, pages: bool, until: float) -> dict[str, Any]:
    """What *url* plays: through redirects and one playlist file, to sound."""

    if time.monotonic() > until:
        raise StreamError('timeout')
    reply = _open(url, timeout=(6, 10))
    for _ in range(3):
        kind = reply.type
        path = urlsplit(reply.url).path.lower()
        if kind.startswith(('text/html', 'application/xhtml')):
            body = reply.read_some(SMALL)
            if not pages:
                raise StreamError('not_audio')
            raise _Page(body, reply.url)
        if kind in _PLAYLIST_TYPES or path.endswith(('.pls', '.m3u', '.m3u8', '.asx')):
            body = reply.read_some(SMALL)
            if is_hls(body):
                return {'url': url, 'name': '', 'genre': '', 'bitrate': 0, 'codec': '', 'hls': True, 'homepage': ''}
            address = first_address(body, reply.url)
            if not address or time.monotonic() > until:
                raise StreamError('not_audio')
            reply = _open(address, timeout=(6, 10))
            continue
        head = reply.read_some(8192)
        if not head:
            raise StreamError('no_sound')
        if not _sounds(kind, head):
            raise StreamError('not_audio')
        heard = reply.headers
        try:
            bitrate = int(str(heard.get('icy-br') or '0').split(',')[0].strip() or 0)
        except ValueError:
            bitrate = 0
        codec = {'audio/mpeg': 'MP3', 'audio/aac': 'AAC', 'audio/ogg': 'OGG', 'audio/flac': 'FLAC', 'audio/mp4': 'AAC'}.get(
            _TYPES.get(kind, ''), ''
        )
        homepage = radio._web(_said(heard.get('icy-url'), 300))
        return {
            'url': url,
            'name': _said(heard.get('icy-name'), 80),
            'genre': _said(heard.get('icy-genre'), 30).split(',')[0].strip(),
            'bitrate': bitrate if 0 < bitrate < 10000 else 0,
            'codec': codec,
            'hls': False,
            'homepage': homepage if homepage and radio._out_there(homepage) else '',
        }
    raise StreamError('not_audio')


_AUDIO_ENDS = ('.mp3', '.aac', '.aacp', '.m3u8', '.m3u', '.pls', '.ogg', '.oga', '.opus', '.flac', '.asx', '.m4a')
_NOT_SOUND_ENDS = (
    '.js', '.css', '.png', '.jpg', '.jpeg', '.gif', '.svg', '.webp', '.ico', '.woff', '.woff2', '.ttf', '.html',
    '.htm', '.php', '.json', '.xml', '.pdf', '.mp4', '.webm', '.txt', '.zip',
)
_STREAM_HOSTS = (
    'zeno.fm', 'radio.co', 'streamtheworld.com', 'radiojar.com', 'streamguys', 'icecast', 'shoutcast', 'radioking',
    'mixlr.com', 'securenetsystems.net', 'live365.com', 'infomaniak.ch', 'streamon.fm', 'radiocdn', 'audio-edge',
    'stream.', 'streams.', 'ice.', 'live.', 'listen.', 'radio.',
)
_STREAM_WORDS = ('/stream', ';stream', '/live', '/listen', '/radio', '/mount', '/icecast', '/;')


def page_streams(body: bytes, base: str) -> list[str]:
    """The links on a station's own page that may be its stream, the likeliest
    first: links ending as a stream does (.mp3, .m3u8, .pls...), then those on
    a streaming service's server, then those with "stream" or "live" in them."""

    text = html.unescape(body.decode('utf-8', 'replace').replace('\\/', '/'))
    found = re.findall(r'https?://[^\s"\'<>\\`]+', text)
    for value in re.findall(r'''(?i)(?:src|href|data-src|data-url|data-stream|data-source|file)\s*=\s*["']([^"'\s]+)["']''', text):
        found.append(urljoin(base, value))
    scored: dict[str, tuple[int, int]] = {}
    for order, link in enumerate(found):
        link = link.rstrip('.,)')
        try:
            parts = urlsplit(link)
        except ValueError:
            continue
        if parts.scheme not in ('http', 'https') or not parts.hostname or len(link) > 2048:
            continue
        path = parts.path.lower()
        host = parts.hostname.lower()
        if path.endswith(_NOT_SOUND_ENDS):
            continue
        if path.endswith(_AUDIO_ENDS):
            score = 3
        elif any(h in host for h in _STREAM_HOSTS) and (path.strip('/') or parts.port):
            score = 2
        elif any(w in path for w in _STREAM_WORDS) or (parts.port and 8000 <= parts.port <= 9999):
            score = 1
        else:
            continue
        if link not in scored:
            scored[link] = (score, order)
    return sorted(scored, key=lambda k: (-scored[k][0], scored[k][1]))


def page_title(body: bytes) -> str:
    """A web page's own name for itself (its site's name, or its title)."""

    text = body[:200_000].decode('utf-8', 'replace')
    for pattern in (
        r'''(?is)<meta[^>]+property=["']og:site_name["'][^>]+content=["']([^"']+)''',
        r'''(?is)<meta[^>]+property=["']og:title["'][^>]+content=["']([^"']+)''',
        r'(?is)<title[^>]*>(.*?)</title>',
    ):
        hit = re.search(pattern, text)
        if hit:
            name = _said(html.unescape(hit.group(1)), 80)
            if name:
                return name
    return ''


def probe(link: str) -> dict[str, Any]:
    """What a link someone gives plays: a stream, a playlist file that names
    one, or a station's own page with one in it. Returns ``{uuid, url, name,
    genre, bitrate, codec, hls, homepage}``: *url* is what to play it by and
    *uuid* the station's id (radio.mine_id). Every address is fetched as a
    station's is: only out on the internet, every redirect checked, a little
    read, in a little time."""

    link = str(link or '').strip()
    if not radio._web(link):
        raise StreamError('not_web')
    until = time.monotonic() + PROBE_SECONDS
    try:
        found = _probe_stream(link, True, until)
    except _Page as page:
        found = None
        for candidate in page_streams(page.body, page.url)[:PAGE_TRIES]:
            try:
                found = _probe_stream(candidate, False, until)
                break
            except StreamError:
                if time.monotonic() > until:
                    break
            except _Page:
                continue
        if found is None:
            raise StreamError('timeout' if time.monotonic() > until else 'not_audio') from None
        if not found['name']:
            found['name'] = page_title(page.body)
        if not found['homepage'] and radio._out_there(page.url):
            found['homepage'] = page.url
    found['uuid'] = radio.mine_id(found['url'])
    return found


# ---------------------------------------------------------------------------
# Stations in pieces (HLS)
# ---------------------------------------------------------------------------

# Addresses in a station's playlist, each behind a name only the backend can
# turn back into it: the window fetches them from here, and can ask for
# nothing else.
_secret = secrets.token_hex(16)
_parts: 'OrderedDict[str, str]' = OrderedDict()


def _name_for(url: str) -> str:
    key = hashlib.sha256((_secret + url).encode('utf-8')).hexdigest()[:32]
    with _lock:
        _parts[key] = url
        _parts.move_to_end(key)
        while len(_parts) > 5000:
            _parts.popitem(last=False)
    return key


_URI_ATTR = re.compile(r'URI="([^"]+)"')


def rewrite_playlist(text: str, base: str, here: str = 'radio-hls?k=') -> str:
    """An HLS playlist with every address in it pointed back here."""

    out = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith('#'):
            out.append(_URI_ATTR.sub(lambda m: f'URI="{here}{_name_for(urljoin(base, m.group(1)))}"', line))
        elif stripped:
            out.append(here + _name_for(urljoin(base, stripped)))
        else:
            out.append(line)
    return '\n'.join(out) + '\n'


# The pieces of HLS stations, fetched as soon as they are known: the window
# asks for a station's playlist, then the playlist it names, then its newest
# pieces, one after another, each a round trip to the station's server. Each
# is fetched ahead the moment the one before names it, and is here when asked.
_kept_pieces: 'OrderedDict[str, tuple[float, float, str, bytes, str]]' = OrderedDict()
_fetching: dict[str, threading.Event] = {}
_ahead = threading.BoundedSemaphore(4)
PIECES_KEPT = 48


def _keep_for(body: bytes) -> float:
    """How long a piece stays fresh: a list of qualities for minutes, a live
    playlist (it changes every few seconds) only for a moment, a piece of
    sound for as long as anyone could want it."""

    if is_hls(body):
        return 300.0 if b'#EXT-X-STREAM-INF' in body else 2.0
    return 60.0


def _piece(url: str, most: int = 8 * 1024 * 1024, lists_only: bool = False) -> tuple[str, bytes, str]:
    """*url* (a playlist, or a piece of sound), from what was fetched ahead
    when it is still fresh; one fetch at a time for the same address."""

    with _lock:
        hit = _kept_pieces.get(url)
        if hit and time.monotonic() - hit[0] < hit[1]:
            return hit[2], hit[3], hit[4]
        wait = _fetching.get(url)
        mine = wait is None
        if mine:
            wait = _fetching[url] = threading.Event()
    if not mine:
        wait.wait(20)
        with _lock:
            hit = _kept_pieces.get(url)
        if hit:
            return hit[2], hit[3], hit[4]
        return _fetch(url, most=most, lists_only=lists_only)
    try:
        kind, body, final = _fetch(url, most=most, lists_only=lists_only)
        with _lock:
            _kept_pieces[url] = (time.monotonic(), _keep_for(body), kind, body, final)
            _kept_pieces.move_to_end(url)
            while len(_kept_pieces) > PIECES_KEPT:
                _kept_pieces.popitem(last=False)
        return kind, body, final
    finally:
        with _lock:
            _fetching.pop(url, None)
        wait.set()


def _fetch_ahead(urls: list[str]) -> None:
    def run(url: str) -> None:
        with _ahead:
            try:
                _piece(url)
            except StreamError:
                pass

    for url in urls:
        threading.Thread(target=run, args=(url,), name='radio-ahead', daemon=True).start()


def _named_in(text: str, base: str) -> list[str]:
    """What the window will ask for next from this playlist: its qualities,
    or its start and newest pieces (none from a locked one)."""

    listing = _playlist_lines(text, base)
    if listing['variants']:
        return [url for _, url in listing['variants']][:3]
    if listing['locked']:
        return []
    return ([listing['start']] if listing['start'] else []) + listing['pieces'][-3:]


def _pointed_here(body: bytes, base: str) -> str:
    text = body.decode('utf-8', 'replace')
    _fetch_ahead(_named_in(text, base))
    return rewrite_playlist(text, base)


def hls_playlist(station: dict[str, Any], n: int = 0) -> str:
    """The station's HLS playlist, for a window that plays HLS itself."""

    urls = station.get('urls') or []
    if not 0 <= n < len(urls):
        raise StreamError('gone')
    kind, body, final = _piece(urls[n], most=SMALL, lists_only=True)
    if not is_hls(body):
        address = first_address(body, final) if kind in _PLAYLIST_TYPES else ''
        if not address:
            raise StreamError('not_hls')
        kind, body, final = _piece(address, most=SMALL, lists_only=True)
        if not is_hls(body):
            raise StreamError('not_hls')
    return _pointed_here(body, final)


def hls_part(key: str) -> tuple[str, bytes]:
    """One piece of an HLS station by the name the playlist gave it:
    ``(content type, body)``; a playlist within comes back pointed here too."""

    with _lock:
        url = _parts.get(str(key or ''))
    if not url:
        raise StreamError('gone')
    kind, body, final = _piece(url)
    if is_hls(body):
        return 'application/vnd.apple.mpegurl', _pointed_here(body, final).encode('utf-8')
    return kind or 'application/octet-stream', body


def _playlist_lines(text: str, base: str) -> dict[str, Any]:
    """What a media playlist says: its pieces (absolute), the wait between
    looks, the start piece (EXT-X-MAP), whether it has ended, and whether it
    is locked (encrypted pieces are not Dannify's to open)."""

    pieces: list[str] = []
    variants: list[tuple[int, str]] = []
    target, start, ended, locked = 6.0, '', False, False
    lines = text.splitlines()
    for i, line in enumerate(lines):
        line = line.strip()
        if line.startswith('#EXT-X-TARGETDURATION:'):
            try:
                target = float(line.split(':', 1)[1])
            except ValueError:
                pass
        elif line.startswith('#EXT-X-MAP:'):
            found = _URI_ATTR.search(line)
            if found:
                start = urljoin(base, found.group(1))
        elif line.startswith('#EXT-X-KEY:') and 'METHOD=NONE' not in line:
            locked = True
        elif line.startswith('#EXT-X-ENDLIST'):
            ended = True
        elif line.startswith('#EXT-X-STREAM-INF:'):
            found = re.search(r'BANDWIDTH=(\d+)', line)
            nxt = next((x.strip() for x in lines[i + 1:] if x.strip() and not x.strip().startswith('#')), '')
            if nxt:
                variants.append((int(found.group(1)) if found else 0, urljoin(base, nxt)))
        elif line and not line.startswith('#'):
            pieces.append(urljoin(base, line))
    if variants:
        pieces = []
    return {'pieces': pieces, 'variants': variants, 'target': target, 'start': start, 'ended': ended, 'locked': locked}


def choose_variant(variants: list[tuple[int, str]]) -> str:
    """Of a station's qualities, the best one at or under 192 kbit/s (radio
    gains nothing above it), else the smallest."""

    fits = [v for v in variants if 0 < v[0] <= 192_000]
    if fits:
        return max(fits)[1]
    return min(variants)[1]


def _feed_hls(url: str, sink, stop: threading.Event) -> None:
    """Fetch an HLS station's pieces in order and write them to *sink*, from
    the live edge on, until *stop* or the station ends."""

    seen: deque[str] = deque(maxlen=400)
    started = False
    try:
        for _ in range(3):
            _kind, body, final = _piece(url, most=SMALL, lists_only=True)
            listing = _playlist_lines(body.decode('utf-8', 'replace'), final)
            if not listing['variants']:
                break
            url = choose_variant(listing['variants'])
        while not stop.is_set():
            if listing['locked']:
                logger.info('radio: an HLS station with locked pieces')
                return
            pieces = listing['pieces']
            if not started:
                pieces = pieces[-3:]  # the live edge, not minutes behind it
                if listing['start']:
                    pieces = [listing['start'], *pieces]
                started = True
            fresh = [piece for piece in pieces if piece not in seen]
            # All fetched at once, written in order as each is in.
            _fetch_ahead(fresh[1:])
            for piece in fresh:
                if stop.is_set():
                    return
                seen.append(piece)
                sink.write(_piece(piece)[1])
                sink.flush()
            if listing['ended']:
                return
            stop.wait(max(1.0, min(10.0, listing['target'] / 2)))
            _kind, body, final = _piece(url, most=SMALL, lists_only=True)
            listing = _playlist_lines(body.decode('utf-8', 'replace'), final)
    except (StreamError, OSError, ValueError) as exc:
        logger.info('radio: HLS stopped ({})', type(exc).__name__)
    finally:
        try:
            sink.close()
        except OSError:
            pass


def _remux_hls(url: str, codec: str) -> tuple[str, Iterator[bytes]]:
    """An HLS station joined into one stream by the media tool: its pieces
    are fetched here and handed over one after another (the tool never goes
    online itself), and the sound comes out as one plain stream: as it is
    when it can be, made into MP3 when it cannot."""

    try:
        return _joined(url, 'mp3' if codec.upper() == 'MP3' else 'adts')
    except StreamError as exc:
        if exc.reason != 'no_sound':
            raise
        return _joined(url, 'encode')


def _joined(url: str, how: str) -> tuple[str, Iterator[bytes]]:
    from .streaming import _POPEN_FLAGS, _POPEN_SI, _media_tool_path  # noqa: PLC0415

    # Read only enough to know what the pieces hold (a few seconds of them
    # were waited on before any sound came out).
    out = ['-c:a', 'libmp3lame', '-b:a', '128k', '-f', 'mp3'] if how == 'encode' else ['-c:a', 'copy', '-f', how]
    as_mp3 = how != 'adts'
    cmd = [
        _media_tool_path(), '-hide_banner', '-loglevel', 'error',
        '-probesize', '64k', '-analyzeduration', '1000000', '-i', 'pipe:0', '-vn', *out, 'pipe:1',
    ]
    try:
        proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            bufsize=0, creationflags=_POPEN_FLAGS, startupinfo=_POPEN_SI,
        )
    except OSError as exc:
        raise StreamError('no_tool') from exc
    stop = threading.Event()
    feeder = threading.Thread(target=_feed_hls, args=(url, proc.stdin, stop), name='radio-hls', daemon=True)
    feeder.start()

    def pieces() -> Iterator[bytes]:
        try:
            assert proc.stdout is not None
            while True:
                chunk = proc.stdout.read(CHUNK)
                if not chunk:
                    return
                yield chunk
        finally:
            stop.set()
            try:
                proc.kill()
            except OSError:
                pass

    return ('audio/mpeg' if as_mp3 else 'audio/aac'), _primed(pieces())


# ---------------------------------------------------------------------------
# Pictures
# ---------------------------------------------------------------------------

_failed_logos: dict[str, float] = {}
LOGO_RETRY_AFTER = 3600.0
LOGOS_KEPT = 600


def _picture_type(data: bytes) -> str:
    """The type of a picture by its first bytes, for the kinds a window and a
    phone both draw; '' for anything else (an SVG is never passed on: it is a
    document, not a picture)."""

    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png'
    if data.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if data.startswith((b'GIF87a', b'GIF89a')):
        return 'image/gif'
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return 'image/webp'
    if data.startswith(b'\x00\x00\x01\x00'):
        return 'image/x-icon'
    return ''


def _initials(station: dict[str, Any]) -> str:
    words = re.findall(r'[^\W_]+', station.get('name') or '', re.UNICODE)
    return ''.join(w[0] for w in words[:2]).upper() or '?'


def _hue(station: dict[str, Any]) -> int:
    return int(hashlib.md5(station.get('uuid', '').encode('utf-8')).hexdigest()[:4], 16) % 360


def drawn_logo(station: dict[str, Any]) -> bytes:
    """A picture for a station that has none: its initials on a colour of its
    own, the same every time."""

    letters = _initials(station).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
    hue = _hue(station)
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 120">'
        '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
        f'<stop offset="0" stop-color="hsl({hue},55%,38%)"/>'
        f'<stop offset="1" stop-color="hsl({(hue + 40) % 360},60%,56%)"/>'
        '</linearGradient></defs><rect width="120" height="120" fill="url(#g)"/>'
        '<text x="60" y="74" font-family="system-ui,Segoe UI,Roboto,sans-serif" font-size="42" '
        f'font-weight="700" fill="#fff" text-anchor="middle">{letters}</text></svg>'
    ).encode('utf-8')


# Letters for the drawn picture as a PNG (a phone's notification and its
# home screen player cannot draw an SVG): 5 by 7 dots each, row by row.
_DOTS = {
    'A': '01110100011000111111100011000110001', 'B': '11110100011000111110100011000111110',
    'C': '01110100011000010000100001000101110', 'D': '11110100011000110001100011000111110',
    'E': '11111100001000011110100001000011111', 'F': '11111100001000011110100001000010000',
    'G': '01110100011000010111100011000101111', 'H': '10001100011000111111100011000110001',
    'I': '01110001000010000100001000010001110', 'J': '00111000100001000010000101001001100',
    'K': '10001100101010011000101001001010001', 'L': '10000100001000010000100001000011111',
    'M': '10001110111010110101100011000110001', 'N': '10001100011100110101100111000110001',
    'O': '01110100011000110001100011000101110', 'P': '11110100011000111110100001000010000',
    'Q': '01110100011000110001101011001001101', 'R': '11110100011000111110101001001010001',
    'S': '01111100001000001110000010000111110', 'T': '11111001000010000100001000010000100',
    'U': '10001100011000110001100011000101110', 'V': '10001100011000110001100010101000100',
    'W': '10001100011000110101101011010101010', 'X': '10001100010101000100010101000110001',
    'Y': '10001100010101000100001000010000100', 'Z': '11111000010001000100010001000011111',
    '0': '01110100011001110101110011000101110', '1': '00100011000010000100001000010001110',
    '2': '01110100010000100010001000100011111', '3': '11111000100010000010000011000101110',
    '4': '00010001100101010010111110001000010', '5': '11111100001111000001000011000101110',
    '6': '00110010001000011110100011000101110', '7': '11111000010001000100010000100001000',
    '8': '01110100011000101110100011000101110', '9': '01110100011000101111000010001001100',
    '?': '01110100010000100010001000000000100',
}


def _hsl(h: float, s: float, light: float) -> tuple[int, int, int]:
    r, g, b = colorsys.hls_to_rgb((h % 360) / 360, light, s)
    return round(r * 255), round(g * 255), round(b * 255)


def drawn_png(station: dict[str, Any], size: int = 192) -> bytes:
    """The drawn picture (drawn_logo) as a PNG, made here without any image
    library: the colour running corner to corner, the initials in white."""

    hue = _hue(station)
    top, bottom = _hsl(hue, 0.55, 0.38), _hsl(hue + 40, 0.60, 0.56)
    plain = unicodedata.normalize('NFKD', _initials(station))
    letters = [c for c in plain if c in _DOTS][:2] or ['?']
    dot = size // 16
    gap = dot
    width = len(letters) * 5 * dot + (len(letters) - 1) * gap
    left, upper = (size - width) // 2, (size - 7 * dot) // 2
    ink: set[tuple[int, int]] = set()
    for n, letter in enumerate(letters):
        x0 = left + n * (5 * dot + gap)
        for i, on in enumerate(_DOTS[letter]):
            if on == '1':
                ink.add((x0 + (i % 5) * dot, upper + (i // 5) * dot))
    span = 2 * (size - 1) or 1
    shades = [bytes(round(a + (b - a) * k / span) for a, b in zip(top, bottom)) for k in range(span + 1)]
    rows = bytearray()
    for y in range(size):
        rows.append(0)  # each row unfiltered
        cy = y - (y - upper) % dot if y >= upper else -1
        for x in range(size):
            cx = x - (x - left) % dot if x >= left else -1
            rows += b'\xff\xff\xff' if (cx, cy) in ink else shades[x + y]

    header = struct.pack('>IIBBBBB', size, size, 8, 2, 0, 0, 0)
    return b'\x89PNG\r\n\x1a\n' + _chunk(b'IHDR', header) + _chunk(b'IDAT', zlib.compress(bytes(rows), 6)) + _chunk(b'IEND', b'')


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xFFFFFFFF)


def _ico_png(data: bytes) -> Optional[bytes]:
    """The biggest picture in an icon file (.ico) as a PNG, for a phone's
    notification: as it is when it is a PNG already, made from its dots when
    they are in full colour; None for any other kind."""

    best: Optional[tuple[int, bytes]] = None
    try:
        count = struct.unpack_from('<H', data, 4)[0]
        for i in range(min(count, 32)):
            w, h, _c, _r, _planes, _bpp, size, at = struct.unpack_from('<BBBBHHII', data, 6 + 16 * i)
            if at + size <= len(data) and (best is None or (w or 256) * (h or 256) > best[0]):
                best = ((w or 256) * (h or 256), data[at:at + size])
    except struct.error:
        return None
    if best is None:
        return None
    entry = best[1]
    if entry.startswith(b'\x89PNG\r\n\x1a\n'):
        return entry
    try:
        head, width, height2, _planes, bpp = struct.unpack_from('<IiiHH', entry, 0)
    except struct.error:
        return None
    width, height = abs(width), abs(height2) // 2  # the second half is a mask
    if bpp != 32 or head < 40 or not (0 < width <= 256 and 0 < height <= 256):
        return None
    line = width * 4
    if len(entry) < head + line * height:
        return None
    rows = []
    for y in range(height):
        # Kept from the bottom row up (as a positive height says).
        src = entry[head + (height - 1 - y) * line: head + (height - y) * line] if height2 > 0 else entry[head + y * line: head + (y + 1) * line]
        rgba = bytearray(line)
        rgba[0::4], rgba[1::4], rgba[2::4], rgba[3::4] = src[2::4], src[1::4], src[0::4], src[3::4]
        rows.append(rgba)
    if not any(any(r[3::4]) for r in rows):  # no see-through at all written: all of it seen
        for r in rows:
            r[3::4] = b'\xff' * width
    # A small icon made bigger by whole dots, so it stays sharp.
    k = max(1, 128 // max(width, height))
    out = bytearray()
    for r in rows:
        wide = b''.join(bytes(r[x:x + 4]) * k for x in range(0, line, 4))
        out += (b'\x00' + wide) * k
    header = struct.pack('>IIBBBBB', width * k, height * k, 8, 6, 0, 0, 0)
    return b'\x89PNG\r\n\x1a\n' + _chunk(b'IHDR', header) + _chunk(b'IDAT', zlib.compress(bytes(out), 6)) + _chunk(b'IEND', b'')


def _for_phone(kind: str, data: bytes) -> Optional[tuple[str, bytes]]:
    """A station's own picture as a phone's notification and home screen
    player can draw it, or None when it cannot be made one."""

    if kind in ('image/png', 'image/jpeg', 'image/gif', 'image/webp'):
        return kind, data
    if kind == 'image/x-icon':
        png = _ico_png(data)
        return ('image/png', png) if png else None
    return None


_drawn_pngs: 'OrderedDict[str, bytes]' = OrderedDict()


def _kept_path(keep_in: Optional[Path], uuid: str) -> Optional[Path]:
    uuid = str(uuid or '').strip().lower()
    if keep_in is None or not uuid:
        return None
    return Path(keep_in) / ('s-' + hashlib.sha1(uuid.encode('utf-8')).hexdigest()[:24])


def kept_logo(uuid: str, keep_in: Optional[Path], raster: bool = False) -> Optional[tuple[str, bytes]]:
    """A station's own picture from the disk alone, or None: answered at once,
    before the station is even looked up."""

    path = _kept_path(keep_in, uuid)
    if path is None:
        return None
    try:
        data = path.read_bytes()
    except OSError:
        return None
    kind = _picture_type(data)
    if not kind:
        return None
    return _for_phone(kind, data) if raster else (kind, data)


def logo(station: dict[str, Any], keep_in: Optional[Path], raster: bool = False) -> tuple[str, bytes]:
    """The station's picture: ``(type, bytes)``. Its own, kept in *keep_in*
    once fetched, or one drawn from its name: an SVG for the window, a PNG
    for a phone's notification and home screen (*raster*)."""

    favicon = station.get('favicon') or ''
    uuid = station.get('uuid', '')
    kept = kept_logo(uuid, keep_in, raster)
    if kept:
        return kept
    path = _kept_path(keep_in, uuid)
    name = hashlib.sha1(favicon.encode('utf-8')).hexdigest()
    if (
        favicon
        and not (path and path.exists())
        and time.monotonic() - _failed_logos.get(name, -LOGO_RETRY_AFTER) >= LOGO_RETRY_AFTER
    ):
        try:
            _kind, data, _final = _fetch(favicon, most=SMALL, timeout=(5, 8))
            kind = _picture_type(data)
            if kind and len(data) < SMALL:
                if path:
                    _keep(path, data)
                own = _for_phone(kind, data) if raster else (kind, data)
                if own:
                    return own
            else:
                _failed_logos[name] = time.monotonic()
        except StreamError:
            _failed_logos[name] = time.monotonic()
    if not raster:
        return 'image/svg+xml', drawn_logo(station)
    uuid = station.get('uuid', '')
    with _lock:
        png = _drawn_pngs.get(uuid)
    if png is None:
        png = drawn_png(station)
        with _lock:
            _drawn_pngs[uuid] = png
            while len(_drawn_pngs) > 64:
                _drawn_pngs.popitem(last=False)
    return 'image/png', png


def _keep(path: Path, data: bytes) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(f'{path.name}.{threading.get_ident()}.tmp')
        tmp.write_bytes(data)
        os.replace(tmp, path)
        kept = sorted(path.parent.glob('*'), key=lambda p: p.stat().st_mtime)
        for old in kept[:-LOGOS_KEPT]:
            old.unlink(missing_ok=True)
    except OSError:
        pass


def logo_lasts(station: dict[str, Any], keep_in: Optional[Path]) -> bool:
    """Whether the picture just given is the one the station will keep
    having (its own, kept; or drawn because it has none), so the window may
    keep it long. One drawn because its own could not be fetched just now is
    not: it is asked again later."""

    path = _kept_path(keep_in, station.get('uuid', ''))
    return not station.get('favicon') or bool(path and path.exists())


# The first stations of a list have their pictures fetched as the list goes
# out, so they are on the disk when the window asks a moment later.
LOGOS_AHEAD = 12
_logo_pool: Optional[Any] = None
_logo_asked: 'OrderedDict[str, float]' = OrderedDict()


def warm_logos(stations: list[dict[str, Any]], keep_in: Optional[Path], most: int = LOGOS_AHEAD) -> int:
    """Fetch the pictures of the first *most* stations not kept yet, a few at
    a time, in the background; how many were set going."""

    global _logo_pool
    if keep_in is None:
        return 0
    now = time.monotonic()
    todo = []
    for station in stations[:most]:
        uuid = station.get('uuid', '')
        path = _kept_path(keep_in, uuid)
        if not station.get('favicon') or not path or path.exists():
            continue
        with _lock:
            if now - _logo_asked.get(uuid, -LOGO_RETRY_AFTER) < LOGO_RETRY_AFTER:
                continue
            _logo_asked[uuid] = now
            while len(_logo_asked) > 2000:
                _logo_asked.popitem(last=False)
        todo.append(station)
    if not todo:
        return 0
    with _lock:
        if _logo_pool is None:
            from concurrent.futures import ThreadPoolExecutor  # noqa: PLC0415

            _logo_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix='radio-logo')
        pool = _logo_pool

    def fetch(station: dict[str, Any]) -> None:
        try:
            logo(station, keep_in)
        except Exception:  # noqa: BLE001  (ahead of time: a failure here costs nothing)
            pass

    for station in todo:
        pool.submit(fetch, station)
    return len(todo)

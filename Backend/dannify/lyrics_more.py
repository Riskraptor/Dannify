"""More lyrics sources, asked beside LRCLIB and YouTube Music (lyrics.py).

Each one is a provider of its own that can be switched off in Settings
(``lyrics_extra_sources``); with all of them off the lookup is LRCLIB and
YouTube Music alone, exactly as before.

* ``lrcred``: lrc.red, which re-hosts Apple Music's lyrics (TTML) by ISRC,
  timed word by word for many songs. Found by a search for the title and
  artist, then read by the ISRC of the hit that is this recording.
* ``kugou``: KuGou's KRC files, timed word by word. Not a documented API.
* ``qq``: QQ Music's LRC, timed line by line, with its credit lines taken
  out. Not a documented API either.

KuGou and QQ Music both belong to Tencent Music and share their timing; the
checks in lyrics_checks.py count the two as one voice.

Every provider returns a ``Found`` or None, and raises ``Trouble`` when its
host could not be reached at all (so a miss is never confused with an
outage). Timeouts are tight: these are extras, and a slow one never holds
lyrics up for long (lyrics.py decides how long to wait).
"""

from __future__ import annotations

import base64
import html
import json
import re
import threading
import time
import zlib
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from typing import Any, Optional

import requests
from loguru import logger
from requests.adapters import HTTPAdapter

# Every extra source, in the order they are asked.
SOURCES = ('lrcred', 'kugou', 'qq')

# The line under the lyrics (lyrics.source_of): who the words are by, and
# the service they came through when that is someone else.
CREDITS: dict[str, tuple[str, str]] = {
    'lrcred': ('Apple Music', 'lrc.red'),
    'kugou': ('KuGou', ''),
    'qq': ('QQ Music', ''),
}

_CLIENT_ID = 'Dannify/5 (https://github.com/Riskraptor/Dannify)'
# The two Chinese services answer a browser and are wary of anything else.
_BROWSER = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
    '(KHTML, like Gecko) Chrome/131.0 Safari/537.36'
)
_QQ_HEADERS = {'Referer': 'https://y.qq.com/', 'User-Agent': _BROWSER}
_KUGOU_HEADERS = {'User-Agent': _BROWSER}

# (connect, read): an extra that is slow is not worth waiting for.
TIMEOUT = (3.05, 4.0)

_session = requests.Session()
_session.headers.update({'User-Agent': _CLIENT_ID})
_adapter = HTTPAdapter(pool_connections=8, pool_maxsize=16, max_retries=0)
_session.mount('https://', _adapter)


class Trouble(Exception):
    """A source could not be reached, or asked us to wait."""


# A host that said "too many" (429) or "busy" (503) is left alone for as long
# as it asked: monotonic time it may be asked again, by host.
_quiet_until: dict[str, float] = {}
_quiet_lock = threading.Lock()
# How long a host is left alone when it does not say (seconds), and at most.
_QUIET_DEFAULT = 60.0
_QUIET_MAX = 900.0


def retry_after(value: Any, default: float = _QUIET_DEFAULT) -> float:
    """Seconds a ``Retry-After`` header asks for (a number or an HTTP date),
    within reason."""

    text = str(value or '').strip()
    if not text:
        return default
    try:
        seconds = float(text)
    except ValueError:
        try:
            seconds = parsedate_to_datetime(text).timestamp() - time.time()
        except (TypeError, ValueError, IndexError, OverflowError):
            return default
    return max(1.0, min(_QUIET_MAX, seconds))


def _host(url: str) -> str:
    return url.split('/')[2] if '://' in url else url


def quiet(host: str) -> bool:
    with _quiet_lock:
        until = _quiet_until.get(host, 0.0)
    return until > time.monotonic()


def _hush(host: str, seconds: float) -> None:
    with _quiet_lock:
        _quiet_until[host] = time.monotonic() + seconds
    logger.info('lyrics source {} asked for quiet: {:.0f} s', host, seconds)


def _get(url: str, params: Optional[dict[str, Any]] = None, headers: Optional[dict[str, str]] = None) -> requests.Response:
    host = _host(url)
    if quiet(host):
        raise Trouble(f'{host} asked to wait')
    try:
        resp = _session.get(url, params=params, headers=headers, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise Trouble(f'{host}: {exc.__class__.__name__}') from exc
    if resp.status_code in (429, 503):
        _hush(host, retry_after(resp.headers.get('Retry-After')))
        raise Trouble(f'{host}: HTTP {resp.status_code}')
    if resp.status_code >= 500:
        raise Trouble(f'{host}: HTTP {resp.status_code}')
    return resp


def _json(resp: requests.Response) -> Any:
    """The body as JSON, or None for anything but a 200 with JSON in it."""

    if resp.status_code != 200:
        return None
    try:
        return json.loads(resp.text)
    except ValueError:
        return None


def _dig(value: Any, *keys: str) -> Any:
    """value[k1][k2]..., or None where any step is not there."""

    for key in keys:
        if not isinstance(value, dict):
            return None
        value = value.get(key)
    return value


def _list(value: Any) -> list[dict[str, Any]]:
    return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else []


@dataclass
class Found:
    """One source's lyrics for a song."""

    source: str
    synced: Optional[str]  # LRC, with word times (enhanced LRC) when it has them
    plain: Optional[str]
    length: float = 0.0  # the recording's length as the source has it (0: not said)
    title: str = ''
    artist: str = ''
    words: bool = False  # timed word by word


# ---------------------------------------------------------------- titles

_NOISE = re.compile(
    r'\s*[\(\[【](?:[^\)\]】]*?\b(?:official|video|audio|lyrics?|lyric video|visuali[sz]er|m/?v|hd|hq|4k)\b[^\)\]】]*)[\)\]】]',
    re.I,
)
_FEAT_BRACKET = re.compile(r'\s*[\(\[](?:feat\.?|ft\.?|featuring|with)\s[^\)\]]*[\)\]]', re.I)
_FEAT_TAIL = re.compile(r'\s+(?:feat\.?|ft\.?|featuring)\s+.*$', re.I)


def clean_title(name: str, artists: list[str]) -> tuple[str, str]:
    """(the title without a video's "(Official Video)", the primary artist).
    A music video's "Artist - Title" names its artist first: that one is
    the primary artist, and the rest is the title."""

    from .lyrics import _norm

    title = _NOISE.sub('', name or '').strip() or (name or '').strip()
    primary = artists[0] if artists else ''
    if ' - ' in title:
        head, tail = title.split(' - ', 1)
        nh = _norm(head)
        for artist in artists:
            na = _norm(artist)
            if na and nh and (na in nh or nh in na):
                primary, title = artist, tail.strip()
                break
    return title, primary


def search_title(name: str, artists: list[str]) -> tuple[str, str]:
    """The title to search with: as clean_title, and who it features left out
    (a remix or live tag stays: it says which recording)."""

    title, primary = clean_title(name, artists)
    return _FEAT_TAIL.sub('', _FEAT_BRACKET.sub('', title)).strip() or title, primary


def _title_ok(want: str, got: str) -> bool:
    from .lyrics import _base_title, _norm, _title_similarity

    wb, gb = _norm(_base_title(want)), _norm(_base_title(got))
    if not wb or not gb:
        return False
    # One inside the other, word for word: "Ex" is not in "Sex on Fire".
    if wb == gb or f' {wb} ' in f' {gb} ' or f' {gb} ' in f' {wb} ':
        return True
    return max(_title_similarity(want, got), _title_similarity(wb, gb)) >= 0.7


# A DJ mix's cut of a song ("Calm Down (Mixed)"), which lrc.red lists by the
# dozen: another recording.
_MIXED = re.compile(r'[\(\[]\s*mixed\s*[\)\]]|\bdj mix\b', re.I)

_ARTIST_SPLIT = re.compile(r'\s*(?:,|&|/|、|;|\bx\b|\band\b|feat\.?|ft\.?)\s*', re.I)


def _artist_ok(want: list[str], got: str) -> bool:
    from .lyrics import _artist_matches

    got = got or ''
    pieces = [p for p in _ARTIST_SPLIT.split(got) if p.strip()]
    return any(_artist_matches(a, got) or any(_artist_matches(a, p) for p in pieces) for a in want if a)


def pick(cands: list[dict[str, Any]], want_title: str, want_artists: list[str], duration: int, tol: float) -> Optional[dict[str, Any]]:
    """The candidate that is this recording: the same title (who it features
    set aside), an artist in common, the same kind (live, remix...) and a
    length within *tol* seconds, closest first."""

    from .lyrics import _tags

    best, best_gap = None, None
    for c in cands:
        title = str(c.get('title') or '')
        if not _title_ok(want_title, title) or not _artist_ok(want_artists, str(c.get('artist') or '')):
            continue
        if _tags(title) != _tags(want_title) or bool(_MIXED.search(title)) != bool(_MIXED.search(want_title)):
            continue
        try:
            length = float(c.get('dur') or 0)
        except (TypeError, ValueError):
            length = 0.0
        gap = abs(length - duration) if (length and duration) else tol / 2
        if length and duration and gap > tol:
            continue
        if best is None or gap < best_gap:
            best, best_gap = {**c, 'dur': length}, gap
    return best


# ---------------------------------------------------------------- lines
# Lines here are {'t': seconds, 'text': str, 'words': [(seconds, piece)],
# 'end': seconds or None}, pieces keeping the space after them.

def _stamp(seconds: float) -> str:
    cs = int(round(max(0.0, float(seconds)) * 100))
    minutes, rest = divmod(cs, 6000)
    return f'{minutes:02d}:{rest / 100:05.2f}'


def to_lrc(lines: list[dict[str, Any]], end: Optional[float] = None) -> str:
    """Lines as LRC; word-timed lines as enhanced LRC, ``<mm:ss.xx>`` before
    each word and one after the last when it is known where the line ends
    (lyrics.parse_lrc reads both). *end*: when the singing is over, written
    as an empty line so the last words are not lit through the outro."""

    out = []
    for line in lines:
        if line.get('words'):
            body = ''.join(f'<{_stamp(t)}>{piece}' for t, piece in line['words'])
            if line.get('end'):
                body = body.rstrip() + f'<{_stamp(line["end"])}>'
            out.append(f'[{_stamp(line["t"])}]{body}')
        else:
            out.append(f'[{_stamp(line["t"])}]{line["text"]}')
    if out and end and lines and end > lines[-1]['t']:
        out.append(f'[{_stamp(end)}]')
    return '\n'.join(out)


def _plain(lines: list[dict[str, Any]]) -> Optional[str]:
    return '\n'.join(line['text'] for line in lines if line['text']) or None


def _ordered(words: list[tuple[float, str]]) -> bool:
    return all(b[0] >= a[0] for a, b in zip(words, words[1:]))


# ---------------------------------------------------------------- TTML (lrc.red)

def _clock(value: Optional[str]) -> Optional[float]:
    """A TTML time: "12.345", "1:02.5", "1:02:03.5", "12.3s" or "450ms"."""

    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    try:
        if text.endswith('ms'):
            return float(text[:-2]) / 1000
        if text.endswith('s'):
            text = text[:-1]
        total = 0.0
        for part in text.split(':'):
            total = total * 60 + float(part)
        return total
    except ValueError:
        return None


_P = re.compile(r'<p\b([^>]*)>(.*?)</p>', re.S)
_SPAN = re.compile(r'<span\b([^>]*)>([^<]*)</span>(\s*)')
# Background vocals: the backing singers, not the line.
_BACKGROUND = re.compile(r'<span\b[^>]*ttm:role="x-bg"[^>]*>(?:\s*<span\b[^>]*>[^<]*</span>\s*)*</span>')
_TAG = re.compile(r'<[^>]+>')


def _attr(attrs: str, name: str) -> Optional[str]:
    m = re.search(r'(?:^|\s)' + re.escape(name) + r'="([^"]*)"', attrs)
    return m.group(1) if m else None


def ttml_length(xml: str) -> float:
    m = re.search(r'<body\b[^>]*\bdur="([^"]+)"', xml or '')
    return (_clock(m.group(1)) or 0.0) if m else 0.0


def ttml_lines(xml: Optional[str]) -> list[dict[str, Any]]:
    """Apple Music's TTML as lines, timed word by word when it is."""

    out: list[dict[str, Any]] = []
    for p in _P.finditer(xml or ''):
        start = _clock(_attr(p.group(1), 'begin'))
        if start is None:
            continue
        stop = _clock(_attr(p.group(1), 'end'))
        inner = _BACKGROUND.sub('', p.group(2).replace('<br/>', ' ').replace('<br />', ' '))
        words: list[tuple[float, str]] = []
        last_end: Optional[float] = None
        for s in _SPAN.finditer(inner):
            text = html.unescape(s.group(2))
            begin = _clock(_attr(s.group(1), 'begin'))
            if not text.strip():
                continue
            piece = text + (' ' if s.group(3) else '')
            if begin is None:
                if words:
                    words[-1] = (words[-1][0], words[-1][1] + piece)
                continue
            words.append((begin, piece))
            last_end = _clock(_attr(s.group(1), 'end')) or last_end
        if len(words) >= 2 and _ordered(words):
            text = re.sub(r'\s+', ' ', ''.join(w for _t, w in words)).strip()
            words[-1] = (words[-1][0], words[-1][1].rstrip())
        else:
            text = re.sub(r'\s+', ' ', html.unescape(_TAG.sub(' ', inner))).strip()
            words, last_end = [], None
        if text:
            end = last_end if words else stop
            out.append({'t': start, 'text': text, 'words': words, 'end': end if (end and end > start) else None})
    out.sort(key=lambda line: line['t'])
    return out


def ttml_plain(xml: Optional[str]) -> Optional[str]:
    """The words of an untimed TTML, line by line."""

    rows = [re.sub(r'\s+', ' ', html.unescape(_TAG.sub(' ', p.group(2)))).strip() for p in _P.finditer(xml or '')]
    return '\n'.join(r for r in rows if r) or None


# ---------------------------------------------------------------- KRC (KuGou)

_KRC_KEY = bytes([64, 71, 97, 119, 94, 50, 116, 71, 81, 54, 49, 45, 206, 210, 110, 105])
_LINE_MS = re.compile(r'^\[(\d+),(\d+)\](.*)$')
_KRC_WORD = re.compile(r'<(\d+),(\d+),\d+>([^<]*)')


def krc_decode(content: str) -> str:
    """A KRC file as KuGou sends it (base64 of "krc1" and an XOR'd zlib
    stream) as text."""

    raw = base64.b64decode(content)[4:]
    plain = bytes(b ^ _KRC_KEY[i % 16] for i, b in enumerate(raw))
    return zlib.decompress(plain).decode('utf-8', 'replace').lstrip('﻿')


def krc_lines(text: str) -> list[dict[str, Any]]:
    """KRC: ``[start,length]<offset,length,0>word...``, word times counted
    from the start of the line, in milliseconds."""

    out: list[dict[str, Any]] = []
    for raw in (text or '').splitlines():
        m = _LINE_MS.match(raw.strip())
        if not m:
            continue
        start = int(m.group(1)) / 1000
        words: list[tuple[float, str]] = []
        end = None
        for offset, length, piece in _KRC_WORD.findall(m.group(3)):
            at = start + int(offset) / 1000
            if piece.strip():
                words.append((at, piece))
                end = at + int(length) / 1000
            elif words:
                words[-1] = (words[-1][0], words[-1][1] + piece)
        text_line = re.sub(r'\s+', ' ', ''.join(w for _t, w in words)).strip()
        if not text_line:
            continue
        if len(words) < 2 or not _ordered(words):
            words, end = [], None
        else:
            words[-1] = (words[-1][0], words[-1][1].rstrip())
        out.append({'t': start, 'text': text_line, 'words': words, 'end': end})
    return out


# ---------------------------------------------------------------- LRC (QQ, KuGou's plain one)

def lrc_lines(text: Optional[str]) -> list[dict[str, Any]]:
    from .lyrics import parse_lrc

    return [
        {'t': float(row['time']), 'text': row['text'], 'words': [], 'end': None}
        for row in parse_lrc(text or '')
    ]


# ---------------------------------------------------------------- credits

_CREDIT = re.compile(
    r'^\s*(?:作词|作曲|编曲|制作人|制作|词|曲|監製|监制|混音|母带|录音|和声|吉他|贝斯|鼓|弦乐|出品|发行|企划|统筹|OP|SP|ISRC|'
    r'lyrics?\s*by|composed\s*by|produced\s*by|written\s*by|arranged\s*by|producer|composer|lyricist|writer|songwriters?|'
    r'mixed\s*by|mastered\s*by|recorded\s*by|vocals?)\s*[:：]',
    re.I,
)
_PLACEHOLDER = re.compile(r'纯音乐|暂无歌词|此歌曲为没有填词的纯音乐|instrumental', re.I)


def strip_credits(lines: list[dict[str, Any]], title: str = '') -> list[dict[str, Any]]:
    """Without the credit lines ("作词 : …", "Lyrics by: …") and the leading
    "Title - Artist" line the Chinese services put among the lyrics."""

    from .lyrics import _base_title, _norm

    head = _norm(_base_title(title))
    out = []
    for i, line in enumerate(lines):
        text = line['text']
        if _CREDIT.match(text):
            continue
        # "Name：Someone" near the top, unless it reads like a sung sentence.
        if (
            i < 4 and line['t'] < 25 and re.match(r'^.{1,40}[:：].{1,200}$', text)
            and not re.search(r'[a-z]{4,}\s+[a-z]{3,}\s+[a-z]{3,}', text, re.I)
        ):
            continue
        # "Lose Yourself (Explicit) - Eminem": the song's name, not a line.
        if i < 3 and head and ' - ' in text and _norm(_base_title(text.split(' - ')[0])) == head:
            continue
        if i < 3 and text.startswith('{'):
            continue
        # "Billy Ray Cyrus：": who sings next, not something sung.
        if re.match(r'^[^:：]{1,40}[:：]$', text) and len(text.split()) <= 4:
            continue
        out.append(line)
    return out


def placeholder(lines: list[dict[str, Any]]) -> bool:
    """"Instrumental, no lyrics": what the Chinese services say instead."""

    texts = [line['text'] for line in lines if line['text'].strip()]
    return len(texts) <= 2 and any(_PLACEHOLDER.search(t) for t in texts)


def _found(source: str, lines: list[dict[str, Any]], length: float, title: str, artist: str) -> Optional[Found]:
    if len(lines) < 3 or placeholder(lines):
        return None
    words = sum(1 for line in lines if line['words']) >= 0.5 * len(lines)
    if not words:
        lines = [{**line, 'words': [], 'end': None} for line in lines]
    ends = [line['end'] for line in lines if line.get('end')]
    return Found(
        source=source,
        synced=to_lrc(lines, end=max(ends) if ends else None),
        plain=_plain(lines),
        length=float(length or 0.0),
        title=title,
        artist=artist,
        words=words,
    )


def _song(song: dict[str, Any]) -> tuple[str, list[str], int]:
    artists = [str(a) for a in (song.get('artists') or []) if str(a).strip()]
    try:
        duration = int(float(song.get('duration') or 0))
    except (TypeError, ValueError):
        duration = 0
    return str(song.get('name') or '').strip(), artists, duration


# ---------------------------------------------------------------- providers

_ISRC = re.compile(r'^[A-Za-z0-9]{12}$')


def lrcred(song: dict[str, Any]) -> Optional[Found]:
    """lrc.red: Apple Music's lyrics of the recording, by its ISRC."""

    name, artists, duration = _song(song)
    if not name or not artists:
        return None
    title, primary = search_title(name, artists)
    want = clean_title(name, artists)[0]
    hits = _list(_dig(_json(_get('https://lrc.red/search.json', {'q': f'{title} {primary}'.strip()})), 'hits'))
    cands = [{'title': h.get('title'), 'artist': h.get('artist'), 'dur': h.get('duration') or 0, 'isrc': h.get('isrc')} for h in hits]
    hit = pick(cands, want, artists, duration, tol=3)
    if not hit or not _ISRC.match(str(hit.get('isrc') or '')):
        return None
    resp = _get(f"https://lrc.red/s/{hit['isrc']}.ttml")
    if resp.status_code != 200 or '<tt' not in resp.text:
        return None
    xml = resp.text
    found_title, found_artist = str(hit.get('title') or ''), str(hit.get('artist') or '')
    try:
        length = float(hit.get('dur') or 0) or ttml_length(xml)
    except (TypeError, ValueError):
        length = ttml_length(xml)
    lines = ttml_lines(xml)
    if not lines:
        plain = ttml_plain(xml)
        return Found('lrcred', None, plain, length, found_title, found_artist) if plain else None
    return _found('lrcred', lines, length, found_title, found_artist)


_HASH = re.compile(r'^[0-9A-Fa-f]{32}$')


def kugou(song: dict[str, Any]) -> Optional[Found]:
    """KuGou: the song by its title and artists, then its KRC (word-timed),
    or its plain LRC when it has no KRC."""

    name, artists, duration = _song(song)
    if not name or not artists:
        return None
    title, _primary = search_title(name, artists)
    title = re.sub(r'\(.*?\)', '', title).strip() or title
    keyword = f"{title} - {'、'.join(artists)}"
    want = clean_title(name, artists)[0]
    info = _list(_dig(_json(_get(
        'https://mobileservice.kugou.com/api/v3/search/song',
        {'version': 9108, 'plat': 0, 'pagesize': 8, 'showtype': 0, 'keyword': keyword},
        _KUGOU_HEADERS,
    )), 'data', 'info'))
    cands = [{'title': i.get('songname'), 'artist': i.get('singername'), 'dur': i.get('duration') or 0, 'hash': i.get('hash')} for i in info]
    hit = pick(cands, want, artists, duration, tol=8)
    found_title, found_artist, length = '', '', 0.0
    cand: Optional[dict[str, Any]] = None
    if hit and _HASH.match(str(hit.get('hash') or '')):
        listed = _list(_dig(_json(_get(
            'https://lyrics.kugou.com/search', {'ver': 1, 'man': 'yes', 'client': 'pc', 'hash': hit['hash']}, _KUGOU_HEADERS,
        )), 'candidates'))
        cand = listed[0] if listed else None
        found_title, found_artist = str(hit.get('title') or ''), str(hit.get('artist') or '')
        length = float(hit.get('dur') or 0)
    if cand is None:
        # Its lyrics search, by words and length, as other players ask it.
        listed = _list(_dig(_json(_get(
            'https://lyrics.kugou.com/search',
            {'ver': 1, 'man': 'yes', 'client': 'pc', 'keyword': keyword, 'duration': duration * 1000},
            _KUGOU_HEADERS,
        )), 'candidates'))
        for c in listed:
            seconds = float(c.get('duration') or 0) / 1000
            if (
                _title_ok(want, str(c.get('song') or '')) and _artist_ok(artists, str(c.get('singer') or ''))
                and (not duration or abs(seconds - duration) <= 8)
            ):
                cand = c
                found_title, found_artist, length = str(c.get('song') or ''), str(c.get('singer') or ''), seconds
                break
    if cand is None or not cand.get('id') or not cand.get('accesskey'):
        return None
    params = {'charset': 'utf8', 'client': 'pc', 'ver': 1, 'id': cand['id'], 'accesskey': cand['accesskey']}
    lines: list[dict[str, Any]] = []
    content = _dig(_json(_get('https://lyrics.kugou.com/download', {**params, 'fmt': 'krc'}, _KUGOU_HEADERS)), 'content')
    if isinstance(content, str) and content:
        try:
            lines = krc_lines(krc_decode(content))
        except Exception as exc:  # noqa: BLE001 - a file that cannot be read is no lyrics
            logger.debug('KuGou KRC not read: {}', exc.__class__.__name__)
    if not lines:
        content = _dig(_json(_get('https://lyrics.kugou.com/download', {**params, 'fmt': 'lrc'}, _KUGOU_HEADERS)), 'content')
        if isinstance(content, str) and content:
            try:
                lines = lrc_lines(base64.b64decode(content).decode('utf-8', 'replace'))
            except ValueError:
                lines = []
    return _found('kugou', strip_credits(lines, want), length, found_title, found_artist)


_SONGMID = re.compile(r'^[0-9A-Za-z]{8,24}$')


def qq(song: dict[str, Any]) -> Optional[Found]:
    """QQ Music: the song by its title and artist, then its LRC."""

    name, artists, duration = _song(song)
    if not name or not artists:
        return None
    title, primary = search_title(name, artists)
    want = clean_title(name, artists)[0]
    listed = _list(_dig(_json(_get(
        'https://c.y.qq.com/soso/fcgi-bin/client_search_cp',
        {'format': 'json', 'w': f'{title} {primary}'.strip(), 'n': 10, 'p': 1, 'cr': 1, 't': 0},
        _QQ_HEADERS,
    )), 'data', 'song', 'list'))
    cands = [
        {
            'title': x.get('songname'),
            'artist': ', '.join(str(a.get('name') or '') for a in _list(x.get('singer'))),
            'dur': x.get('interval') or 0,
            'mid': x.get('songmid'),
        }
        for x in listed
    ]
    hit = pick(cands, want, artists, duration, tol=5)
    if not hit or not _SONGMID.match(str(hit.get('mid') or '')):
        return None
    body = _dig(_json(_get(
        'https://c.y.qq.com/lyric/fcgi-bin/fcg_query_lyric_new.fcg',
        {'songmid': hit['mid'], 'format': 'json', 'nobase64': 1, 'g_tk': 5381},
        _QQ_HEADERS,
    )), 'lyric')
    if not isinstance(body, str) or not body.strip():
        return None
    lines = strip_credits(lrc_lines(html.unescape(body)), want)
    return _found('qq', lines, float(hit.get('dur') or 0), str(hit.get('title') or ''), str(hit.get('artist') or ''))


PROVIDERS = {'lrcred': lrcred, 'kugou': kugou, 'qq': qq}

"""Headphone corrections from the AutoEq project.

AutoEq (https://github.com/jaakkopasanen/AutoEq, MIT License, Copyright (c)
2018-2022 Jaakko Pasanen) publishes, for thousands of measured headphones and
earphones, the filters that bring each one to a neutral sound. Nothing of it
is shipped with Dannify: the list of models (results/INDEX.md, about 850 KB)
is fetched the first time someone searches it and kept for a month, and one
model's filters (its ParametricEQ.txt) when that model is chosen, kept for
good. Both are kept under the data folder, so a search, and a model already
chosen once, work with no connection at all. The window keeps the chosen
filters itself as well, so the correction it plays never needs this again.

Searching happens here, not in the window: it gets the few models that
match, never the whole list.
"""

from __future__ import annotations

import hashlib
import re
import sys
import threading
import time
import unicodedata
from pathlib import Path
from typing import Any, Optional
from urllib.parse import quote, unquote

import requests
from loguru import logger

BASE = 'https://raw.githubusercontent.com/jaakkopasanen/AutoEq/master/results'
INDEX_FRESH_FOR = 30 * 24 * 3600
# Seconds to connect, then to read: a network that is not there is found out
# quickly; a slow one still gets the whole list.
TIMEOUT = (6, 25)
# The list is let go of a while after the last search: a phone has better use
# for the memory.
FORGET_AFTER = 180.0
MOST_RESULTS = 40
# Whose measurements come first when one model has several, as AutoEq ranks
# them: a calibrated rig before a borrowed one.
SOURCES = ('oratory1990', 'crinacle', 'Rtings', 'Innerfidelity', 'Headphone.com Legacy')

_INDEX_LINE = re.compile(r'^- \[(.+?)\]\((\./.+)\) by (.+)$')
_PREAMP = re.compile(r'Preamp:\s*(-?\d+(?:\.\d+)?)\s*dB', re.I)
_FILTER = re.compile(
    r'Filter\s+\d+:\s*ON\s+(PK|LSC|HSC|LS|HS)\s+Fc\s+(\d+(?:\.\d+)?)\s*Hz\s+Gain\s+(-?\d+(?:\.\d+)?)\s*dB\s+Q\s+(\d+(?:\.\d+)?)',
    re.I,
)
KINDS = {'PK': 'peaking', 'LSC': 'lowshelf', 'LS': 'lowshelf', 'HSC': 'highshelf', 'HS': 'highshelf'}


class Offline(Exception):
    """AutoEq could not be reached, and nothing was kept from before."""


class Unknown(Exception):
    """Not a model AutoEq lists."""


_lock = threading.Lock()
_entries: Optional[list[dict[str, Any]]] = None
_used = 0.0
_forget: Optional[threading.Timer] = None
_folder: Optional[Path] = None


def init(folder: Optional[Path]) -> None:
    global _folder
    _folder = Path(folder) / 'autoeq' if folder else None


def _dir() -> Optional[Path]:
    if _folder is None:
        from .routes.common import state  # noqa: PLC0415

        if state.data_dir:
            init(state.data_dir)
    return _folder


def _fetch(url: str) -> str:
    try:
        answer = requests.get(url, timeout=TIMEOUT, headers={'User-Agent': 'Dannify'})
    except requests.RequestException as exc:
        raise Offline(str(exc)) from exc
    if answer.status_code == 404:
        raise Unknown(url)
    if answer.status_code != 200:
        raise Offline(f'AutoEq answered {answer.status_code}')
    answer.encoding = 'utf-8'
    return answer.text


def _plain(text: str) -> str:
    """Lower case without accents or punctuation: "Sennheiser HD-600" finds "hd600"."""

    folded = unicodedata.normalize('NFKD', text).casefold()
    return ''.join(ch for ch in folded if ch.isalnum() or ch == ' ')


FIELDS = ('name', 'source', 'rig', 'form', 'path')


def _rows(text: str) -> list[tuple[str, ...]]:
    """INDEX.md's lines, `- [Name](./source/rig form/Name%20Encoded) by source on rig`,
    as (key, name, source, rig, form, path): tuples, with the few sources and
    rigs shared, as nine thousand of them are held while someone searches."""

    out = []
    for line in text.splitlines():
        m = _INDEX_LINE.match(line.strip())
        if not m:
            continue
        name, path, by = m.group(1), m.group(2), m.group(3)
        parts = [unquote(p) for p in path[2:].split('/')]
        if len(parts) < 3 or any(p in ('', '.', '..') for p in parts):
            continue
        where = parts[1].casefold()
        form = 'in-ear' if 'in-ear' in where else 'earbud' if 'earbud' in where else 'over-ear'
        source, _, rig = by.partition(' on ')
        out.append((_plain(name), name, sys.intern(source.strip()), sys.intern(rig.strip()), form, path))
    return out


def parse_index(text: str) -> list[dict[str, Any]]:
    """The models INDEX.md lists: name, source, rig, form, path."""

    return [dict(zip(FIELDS, row[1:])) for row in _rows(text)]


def _index() -> list[tuple[str, ...]]:
    global _entries, _used, _forget
    with _lock:
        _used = time.monotonic()
        if _entries is None:
            folder = _dir()
            kept = folder / 'INDEX.md' if folder else None
            text = None
            fresh = False
            try:
                fresh = kept is not None and time.time() - kept.stat().st_mtime < INDEX_FRESH_FOR
            except OSError:
                fresh = False
            if fresh:
                text = kept.read_text(encoding='utf-8')
            else:
                try:
                    text = _fetch(f'{BASE}/INDEX.md')
                    if kept is not None:
                        try:
                            kept.parent.mkdir(parents=True, exist_ok=True)
                            kept.write_text(text, encoding='utf-8')
                        except OSError:
                            logger.opt(exception=True).debug('could not keep the AutoEq list')
                except (Offline, Unknown):
                    # Offline: an old copy beats none.
                    if kept is None or not kept.exists():
                        raise Offline('no AutoEq list yet') from None
                    text = kept.read_text(encoding='utf-8')
            _entries = _rows(text)
        if _forget is not None:
            _forget.cancel()
        _forget = threading.Timer(FORGET_AFTER, _let_go)
        _forget.daemon = True
        _forget.start()
        return _entries


def _let_go() -> None:
    global _entries
    with _lock:
        if time.monotonic() - _used >= FORGET_AFTER - 1:
            _entries = None


def search(query: str, limit: int = MOST_RESULTS) -> list[dict[str, Any]]:
    """Models whose name has every word of *query* (spaces or none: "hd600"
    finds "HD 600"): the name itself first, then names that start with it,
    then those whose words start with the words asked for, shorter before
    longer, better rigs first."""

    words = _plain(query).split()
    if not words:
        return []
    whole = ' '.join(words)
    squashed = whole.replace(' ', '')
    found = []
    for row in _index():
        key = row[0]
        flat = key.replace(' ', '')
        if not all(w in flat for w in words) and squashed not in flat:
            continue
        # Each word of the name, run on into the ones after it.
        parts = key.split()
        starts = [''.join(parts[j:]) for j in range(len(parts))]
        at_start = sum(any(s.startswith(w) for s in starts) for w in words)
        rank = 0 if key == whole else 1 if flat.startswith(squashed) else 2
        source = SOURCES.index(row[2]) if row[2] in SOURCES else len(SOURCES)
        found.append((rank, -at_start, len(key), source, row))
    found.sort(key=lambda x: x[:4])
    return [dict(zip(FIELDS, row[1:])) for *_, row in found[:limit]]


def parse_parametric(text: str) -> dict[str, Any]:
    """AutoEq's ParametricEQ.txt: `Preamp: -6.3 dB`, then lines such as
    `Filter 1: ON LSC Fc 105 Hz Gain 6.5 dB Q 0.70`. Filters that are off, or
    of a kind the player has no filter for, are left out."""

    filters = []
    for kind, fc, gain, q in _FILTER.findall(text):
        f, g, qq = float(fc), float(gain), float(q)
        if not (10 <= f <= 24000) or not (-30 <= g <= 30) or not (0.05 <= qq <= 20):
            continue
        filters.append({'type': KINDS[kind.upper()], 'f': f, 'gain': g, 'q': qq})
    if not filters:
        raise ValueError('no filters in the AutoEq profile')
    m = _PREAMP.search(text)
    return {'preamp': float(m.group(1)) if m else 0.0, 'filters': filters[:16]}


def profile(path: str) -> dict[str, Any]:
    """The filters of the model at *path* (as search gives it)."""

    row = next((r for r in _index() if r[5] == path), None)
    if row is None:
        raise Unknown(path)
    entry = dict(zip(FIELDS, row[1:]))
    parts = [unquote(p) for p in path[2:].split('/')]
    folder = _dir()
    kept = folder / 'models' / (hashlib.sha1(path.encode('utf-8')).hexdigest()[:24] + '.txt') if folder else None
    text = None
    if kept is not None and kept.exists():
        try:
            text = kept.read_text(encoding='utf-8')
        except OSError:
            text = None
    if text is None:
        url = '/'.join([BASE, *(quote(p) for p in parts), quote(f'{parts[-1]} ParametricEQ.txt')])
        text = _fetch(url)
        if kept is not None:
            try:
                kept.parent.mkdir(parents=True, exist_ok=True)
                kept.write_text(text, encoding='utf-8')
            except OSError:
                logger.opt(exception=True).debug('could not keep an AutoEq model')
    found = parse_parametric(text)
    return {'name': entry['name'], 'source': entry['source'], 'rig': entry['rig'], 'form': entry['form'], **found}

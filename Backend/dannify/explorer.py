"""Online music explorer: Spotify-style discovery over YouTube Music.

Provides multi-type search (songs / artists / albums / playlists) plus rich
artist, album and playlist pages so the UI can browse and preview *before*
downloading. Everything funnels through ``ytmusicapi`` and is normalized into
the same song-dict shape the rest of Dannify uses.
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import re
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Optional

from loguru import logger

from . import flight
from .brand import about, marked, ours
from .providers import _ytm, _result_to_song, _upgrade_thumbnail, _parse_duration


# --- tiny TTL cache so repeated explorer hits are instant ---
_TTL = 60 * 30
_cache: "OrderedDict[str, tuple[float, Any]]" = OrderedDict()
_lock = threading.Lock()

# Long-lived workers for the parallel facet requests. Sized for a couple of
# searches in flight at once (search-as-you-type fires one per keystroke
# burst). Every HTTP call underneath carries a timeout (see
# account.REQUEST_TIMEOUT), so a worker can never park forever.
_FACET_TIMEOUT = 20.0
_POOL = ThreadPoolExecutor(max_workers=8, thread_name_prefix='ytm-search')
# The songs of a search: the window gives them 15 s. A time limit on a request
# is on each read, so a line that trickles goes on for minutes inside it, and
# someone waiting is told by this instead.
_SONGS_WAIT = 13.0
_songs_running: dict[str, cf.Future] = {}
# Suggestions are no use after the search itself, and a line that has gone must
# not leave a queue of them holding up everything else: a few at a time, each
# for less than the window waits, and past that the box simply offers nothing.
_SUGGEST_WAIT = 3.5
_SUGGEST_POOL = ThreadPoolExecutor(max_workers=3, thread_name_prefix='ytm-suggest')
_suggest_slots = threading.BoundedSemaphore(3)


# How old a cached answer may get before we quietly refresh it behind the
# user's back. Below this it is served as-is; above it, still served
# instantly, but a background refresh starts so the next visit is current.
# This is what stops the app feeling frozen in time after the first search.
_SOFT_TTL = 90.0
_refreshing: set[str] = set()


def _cache_get(key: str, refresh=None) -> Optional[Any]:
    """Cached value, revalidating in the background once it goes stale."""
    now = time.time()
    with _lock:
        hit = _cache.get(key)
        if not hit or now - hit[0] >= _TTL:
            return None
        _cache.move_to_end(key)
        stale = now - hit[0] >= _SOFT_TTL
        if stale and refresh is not None and key not in _refreshing:
            _refreshing.add(key)
        else:
            stale = False
        value = hit[1]

    if stale:
        def _revalidate() -> None:
            try:
                fresh = refresh()
                if fresh:
                    _cache_put(key, fresh)
            except Exception:
                logger.opt(exception=True).debug('revalidate {} failed', key)
            finally:
                with _lock:
                    _refreshing.discard(key)

        _POOL.submit(_revalidate)
    return value


def forget_artist(browse_id: str) -> None:
    """Drop an artist's cached page, so the next visit asks YouTube again."""

    with _lock:
        _cache.pop(f'artist::{browse_id}', None)
        _cache.pop(f'brief::{browse_id}', None)


# How many answers are kept: pages (albums, artists, playlists, Home, moods,
# charts) and searches together. A search keeps two or three (its songs, its
# whole answer), and search-as-you-type makes several a word, so searches
# have a share of their own and give way first: a few dozen searches used to
# push out every page opened, and opening one again asked YouTube again.
_KEPT_MOST = 160
_SEARCHES_KEPT = 40


def _is_search(key: str) -> bool:
    return key.startswith('search')


def _cache_put(key: str, value: Any) -> None:
    with _lock:
        _cache[key] = (time.time(), value)
        _cache.move_to_end(key)
        if _is_search(key):
            searches = [k for k in _cache if _is_search(k)]
            for old in searches[: max(0, len(searches) - _SEARCHES_KEPT)]:
                del _cache[old]
        while len(_cache) > _KEPT_MOST:
            _cache.popitem(last=False)


def _kept_entry(key: str) -> Optional[tuple[float, Any]]:
    """(when, answer) kept for *key*, counted as just used: what is read
    often stays while what is not gives way."""

    with _lock:
        hit = _cache.get(key)
        if hit is not None:
            _cache.move_to_end(key)
        return hit


def clear_cache() -> None:
    """Drop cached results (called when the signed-in account changes)."""

    with _lock:
        _cache.clear()
        _suggest_cache.clear()
    _forget_kept_home()


# ---------------------------------------------------------------------------
# Home
# ---------------------------------------------------------------------------
# Three requests to YouTube, the first thing every start asks for, and on a
# phone's line seconds of waiting for shelves that were right a minute ago. So
# the last good answer is kept on disk and given at once, and the new one is
# fetched behind it: the window is told one is coming (home_now's second value)
# and asks for it with home_settled. Only a first start ever waits. One fetch
# at a time, whoever is asking: the start's own warm-up and the window used to
# fetch the whole feed once each.

# Current for this long: going back to Home asks for nothing.
_HOME_TTL = 60 * 5
# How old a kept answer may be and still be better than an empty page.
_HOME_KEPT = 7 * 24 * 60 * 60
# The most anyone waits on the fetch, whatever the line is doing.
_HOME_WAIT = 25.0
_HOME_SECTIONS = 12
_HOME_ITEMS = 20
_home_path: Optional[Path] = None
_home_running: dict[str, cf.Future] = {}


def init(data_dir: Path) -> None:
    """Where the last good Home is kept."""

    global _home_path
    _home_path = Path(data_dir) / 'home_feed.json'


def _home_key(limit: int) -> str:
    from . import account

    return f'home::{limit}::{account.is_signed_in()}'


def _kept_home(limit: int) -> Optional[list[dict[str, Any]]]:
    from . import account

    if _home_path is None:
        return None
    try:
        blob = json.loads(_home_path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if not isinstance(blob, dict) or not isinstance(blob.get('sections'), list) or not blob['sections']:
        return None
    if time.time() - float(blob.get('ts') or 0) > _HOME_KEPT:
        return None
    # Not who is signed in now, or asked for more than it holds.
    if bool(blob.get('signed_in')) != account.is_signed_in() or int(blob.get('limit') or 0) < limit:
        return None
    return blob['sections']


def has_kept_home(limit: int = 6) -> bool:
    """Whether a start has a Home to show at once, kept from before. Without
    one the window's first Home waits on YouTube, so the start asks for it
    straight away (main.py)."""

    return _kept_home(limit) is not None


def _keep_home(limit: int, sections: list[dict[str, Any]]) -> None:
    from . import account

    if _home_path is None:
        return
    trimmed = [
        {**section, 'items': (section.get('items') or [])[:_HOME_ITEMS]}
        for section in sections[:_HOME_SECTIONS]
    ]
    try:
        tmp = _home_path.with_suffix('.json.tmp')
        tmp.write_text(
            json.dumps({'ts': time.time(), 'limit': limit, 'signed_in': account.is_signed_in(), 'sections': trimmed}),
            encoding='utf-8',
        )
        tmp.replace(_home_path)
    except OSError:
        logger.opt(exception=True).debug('home feed not kept')


def _forget_kept_home() -> None:
    if _home_path is None:
        return
    try:
        _home_path.unlink(missing_ok=True)
    except OSError:
        logger.opt(exception=True).debug('kept home feed not removed')


def _fetch_home(limit: int) -> cf.Future:
    """The fetch running for this feed, started if there is none."""

    from . import account

    key = _home_key(limit)

    def read() -> list[dict[str, Any]]:
        sections = account.home(limit=limit)
        if sections:
            _cache_put(key, sections)
            _keep_home(limit, sections)
        return sections

    with _lock:
        running = _home_running.get(key)
        if running is not None:
            return running
        future = _POOL.submit(read)
        _home_running[key] = future

    def finished(_done: cf.Future) -> None:
        with _lock:
            _home_running.pop(key, None)

    future.add_done_callback(finished)
    return future


def home_now(limit: int = 6) -> tuple[list[dict[str, Any]], bool]:
    """Home now, and whether a newer one is on its way. Waits only when there
    is nothing at all to show."""

    key = _home_key(limit)
    hit = _kept_entry(key)
    if hit and time.time() - hit[0] < _HOME_TTL:
        return hit[1], False
    shown = hit[1] if hit else _kept_home(limit)
    if shown:
        _fetch_home(limit)
        return shown, True
    return _fetch_home(limit).result(timeout=_HOME_WAIT), False


def home_settled(limit: int = 6) -> list[dict[str, Any]]:
    """Home once the fetch running behind it has finished: if that failed or
    found nothing, what there was already."""

    with _lock:
        running = _home_running.get(_home_key(limit))
    if running is not None:
        try:
            running.result(timeout=_HOME_WAIT)
        except Exception:  # noqa: BLE001
            logger.opt(exception=True).debug('home feed not refreshed')
    hit = _kept_entry(_home_key(limit))
    if hit:
        return hit[1]
    return _kept_home(limit) or []


def home(limit: int = 6) -> list[dict[str, Any]]:
    return home_now(limit)[0]


def _thumb(item: dict[str, Any]) -> str:
    # Either name YouTube Music uses for them (see account._thumbs_of).
    thumbs = item.get('thumbnails') or item.get('thumbnail') or []
    if isinstance(thumbs, dict):
        thumbs = thumbs.get('thumbnails') or []
    thumbs = [t for t in thumbs if isinstance(t, dict) and t.get('url')]
    if not thumbs:
        return ''
    return _upgrade_thumbnail(thumbs[-1].get('url', ''))


def _artists_list(item: dict[str, Any]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for a in item.get('artists') or []:
        if isinstance(a, dict) and a.get('name'):
            out.append({'name': a['name'], 'id': a.get('id') or ''})
    return out


def _artist_names(item: dict[str, Any]) -> list[str]:
    return [a['name'] for a in _artists_list(item)]


# ---------------------------------------------------------------------------
# Search (multi-type)
# ---------------------------------------------------------------------------


def _song_card(r: dict[str, Any]) -> Optional[dict[str, Any]]:
    song = _result_to_song(r)
    if song is None:
        return None
    # Preserve artist ids so the UI can deep-link into artist pages.
    song['artist_ids'] = _artists_list(r)
    return song


def _artist_card(r: dict[str, Any]) -> Optional[dict[str, Any]]:
    bid = r.get('browseId')
    name = r.get('artist') or r.get('title')
    if not bid or not name:
        return None
    return {
        'type': 'artist',
        'browse_id': bid,
        'name': name,
        'cover_url': _thumb(r),
        'subscribers': r.get('subscribers') or '',
    }


def _album_card(r: dict[str, Any]) -> Optional[dict[str, Any]]:
    bid = r.get('browseId')
    title = r.get('title')
    if not bid or not title:
        return None
    return {
        'type': 'album',
        'browse_id': bid,
        'name': title,
        'cover_url': _thumb(r),
        'artists': _artist_names(r),
        'artist_ids': _artists_list(r),
        'year': str(r.get('year') or ''),
        'album_type': r.get('type') or 'Album',
    }


def _playlist_card(r: dict[str, Any]) -> Optional[dict[str, Any]]:
    bid = r.get('browseId')
    title = r.get('title')
    if not bid or not title:
        return None
    return {
        'type': 'playlist',
        'browse_id': bid,
        'name': title,
        'cover_url': _thumb(r),
        'item_count': str(r.get('itemCount') or ''),
        'author': ours(r.get('author')),
    }


# ---------------------------------------------------------------------------
# Moods and genres: what Search shows before anything is typed
# ---------------------------------------------------------------------------

_MOODS_TTL = 60 * 60 * 12
_MOOD_PLAYLISTS = 40


def moods() -> list[dict[str, Any]]:
    """YouTube Music's moods and genres: ``[{title, items: [{title, params}]}]``."""

    key = 'moods'
    hit = _kept_entry(key)
    if hit and time.time() - hit[0] < _MOODS_TTL:
        return hit[1]
    raw = _ytm().get_mood_categories() or {}
    sections = []
    for title, items in raw.items():
        cards = [
            {'title': str(i.get('title') or ''), 'params': str(i.get('params') or '')}
            for i in items or []
            if isinstance(i, dict) and i.get('params') and i.get('title')
        ]
        if cards:
            sections.append({'title': str(title), 'items': cards})
    if sections:
        _cache_put(key, sections)
    return sections


def _mood_page_rows(params: str) -> list[dict[str, Any]]:
    """The playlists on a mood or genre page, read one item at a time.

    ytmusicapi reads every two-row item on the page as a playlist. Genre
    pages now also carry shelves of songs and music videos in the same kind
    of item, and the first of those stopped the whole page with a KeyError:
    23 of the 36 categories would not open. Albums and episodes sit there
    too, and read as a playlist they became a card that opened nothing. Here
    only playlists are taken and the rest of the page is passed over.
    """

    from ytmusicapi.navigation import (  # noqa: PLC0415
        CAROUSEL_CONTENTS,
        GRID_ITEMS,
        NAVIGATION_BROWSE_ID,
        SECTION_LIST,
        SINGLE_COLUMN_TAB,
        TITLE,
        nav,
    )
    from ytmusicapi.parsers.browsing import parse_playlist  # noqa: PLC0415

    response = _ytm()._send_request(
        'browse', {'browseId': 'FEmusic_moods_and_genres_category', 'params': params},
    )
    rows: list[dict[str, Any]] = []
    for section in nav(response, SINGLE_COLUMN_TAB + SECTION_LIST, True) or []:
        if not isinstance(section, dict):
            continue
        if 'gridRenderer' in section:
            items = nav(section, GRID_ITEMS, True)
        elif 'musicCarouselShelfRenderer' in section:
            items = nav(section, CAROUSEL_CONTENTS, True)
        elif 'musicImmersiveCarouselShelfRenderer' in section:
            items = nav(section, ['musicImmersiveCarouselShelfRenderer', 'contents'], True)
        else:
            continue
        for item in items or []:
            data = item.get('musicTwoRowItemRenderer') if isinstance(item, dict) else None
            if not isinstance(data, dict):
                continue
            # A playlist's id is VL and the playlist's own; an album's is
            # MPRE, an episode's MPED, and a song or video has none.
            browse_id = nav(data, TITLE + NAVIGATION_BROWSE_ID, True)
            if not (isinstance(browse_id, str) and browse_id.startswith('VL')):
                continue
            try:
                rows.append(parse_playlist(data))
            except (KeyError, IndexError, TypeError):
                continue
    return rows


def mood_playlists(params: str) -> list[dict[str, Any]]:
    """The playlists for one mood or genre, as playlist cards."""

    key = f'mood::{params}'
    hit = _kept_entry(key)
    if hit and time.time() - hit[0] < _MOODS_TTL:
        return hit[1]
    rows = _mood_page_rows(params)
    cards = []
    for r in rows[:_MOOD_PLAYLISTS]:
        pid = r.get('playlistId') if isinstance(r, dict) else None
        if not pid or not r.get('title'):
            continue
        cards.append({
            'type': 'playlist',
            'browse_id': pid,
            'name': r['title'],
            'cover_url': _thumb(r),
            'description': ours(r.get('description')),
        })
    if cards:
        _cache_put(key, cards)
    return cards


# ---------------------------------------------------------------------------
# Charts and new releases: what YouTube Music says is played now, where the
# listener is
# ---------------------------------------------------------------------------

_CHARTS_TTL = 60 * 60 * 6
_CHART_ARTISTS = 20
_NEW_RELEASES = 24


def charts(country: str = '') -> dict[str, Any]:
    """YouTube Music's charts for a country (two capital letters; ``ZZ`` or
    one it has no charts for: the world): ``{country, code, playlists,
    artists}``. The playlists are its chart lists (the trending songs, the
    top videos); the artists the most played now, ranked, with which way
    they are going."""

    code = country.strip().upper() if re.fullmatch(r'[A-Za-z]{2}', country.strip() or '') else 'ZZ'
    key = f'charts::{code}'
    hit = _kept_entry(key)
    if hit and time.time() - hit[0] < _CHARTS_TTL:
        return hit[1]
    raw = _ytm().get_charts(code) or {}
    options = ((raw.get('countries') or {}).get('options')) or []
    if code != 'ZZ' and options and code not in options:
        return charts('ZZ')
    playlists = []
    for item in raw.get('videos') or []:
        pid = item.get('playlistId') if isinstance(item, dict) else None
        if pid and item.get('title'):
            playlists.append({
                'type': 'playlist',
                'browse_id': pid,
                'name': str(item['title']),
                'cover_url': _thumb(item),
            })
    artists = []
    for item in (raw.get('artists') or [])[:_CHART_ARTISTS]:
        if not isinstance(item, dict) or not item.get('browseId') or not item.get('title'):
            continue
        trend = str(item.get('trend') or '')
        artists.append({
            'type': 'artist',
            'browse_id': item['browseId'],
            'name': str(item['title']),
            'cover_url': _thumb(item),
            'rank': int(item['rank']) if str(item.get('rank') or '').isdigit() else len(artists) + 1,
            'trend': trend if trend in ('up', 'down', 'neutral') else 'neutral',
            'subscribers': str(item.get('subscribers') or ''),
        })
    selected = ((raw.get('countries') or {}).get('selected') or {}).get('text') or ''
    # A chart's own picture carries its maker's mark: the people on it instead.
    for at, card in enumerate(playlists):
        if artists:
            card['cover_url'] = artists[at % len(artists)]['cover_url'] or card['cover_url']
    out = {'country': str(selected), 'code': code, 'playlists': playlists, 'artists': artists}
    if playlists or artists:
        _cache_put(key, out)
    return out


def new_releases() -> list[dict[str, Any]]:
    """New albums and singles, as YouTube Music's explore page shows them
    where the listener is."""

    key = 'new_releases'
    hit = _kept_entry(key)
    if hit and time.time() - hit[0] < _CHARTS_TTL:
        return hit[1]
    raw = _ytm().get_explore() or {}
    cards = []
    for item in (raw.get('new_releases') or [])[:_NEW_RELEASES]:
        if not isinstance(item, dict) or not item.get('browseId') or not item.get('title'):
            continue
        artists = [
            a.get('name') if isinstance(a, dict) else str(a)
            for a in item.get('artists') or []
        ]
        cards.append({
            'type': 'album',
            'browse_id': item['browseId'],
            'name': str(item['title']),
            'artist': ', '.join(a for a in artists if a),
            'kind': str(item.get('type') or ''),
            'cover_url': _thumb(item),
            'explicit': bool(item.get('isExplicit')),
        })
    if cards:
        _cache_put(key, cards)
    return cards


# ---------------------------------------------------------------------------
# Suggestions: what the search box offers while something is being typed
# ---------------------------------------------------------------------------

_SUGGEST_TTL = 60 * 20
# A cache of its own. One is asked for on nearly every keystroke, and in the
# shared one a minute of typing would push out the artist and album pages
# that cost a real round trip to get back.
_suggest_cache: "OrderedDict[str, tuple[float, list[str]]]" = OrderedDict()


def suggest(query: str, limit: int = 8) -> list[str]:
    """What YouTube Music would finish *query* as, most likely first."""

    q = ' '.join((query or '').split())
    if not q:
        return []
    limit = max(1, min(int(limit), 20))
    key = q.casefold()
    with _lock:
        hit = _suggest_cache.get(key)
        if hit and time.time() - hit[0] < _SUGGEST_TTL:
            _suggest_cache.move_to_end(key)
            return hit[1][:limit]
    if not _suggest_slots.acquire(blocking=False):
        return []

    def ask() -> list[Any]:
        try:
            return _ytm().get_search_suggestions(q) or []
        finally:
            _suggest_slots.release()

    try:
        rows = _SUGGEST_POOL.submit(ask).result(timeout=_SUGGEST_WAIT)
    except cf.TimeoutError:
        return []
    out: list[str] = []
    seen = {key}  # what was typed is not a suggestion
    for row in rows:
        text = ' '.join(row.split()) if isinstance(row, str) else ''
        if text and text.casefold() not in seen:
            seen.add(text.casefold())
            out.append(text)
    with _lock:
        _suggest_cache[key] = (time.time(), out)
        _suggest_cache.move_to_end(key)
        while len(_suggest_cache) > 400:
            _suggest_cache.popitem(last=False)
    return out[:limit]


class SearchUnavailable(ConnectionError):
    """No part of a search could reach YouTube Music."""


def search(query: str, limit: int = 20, *, quick: bool = False) -> dict[str, Any]:
    """Return ``{songs, artists, albums, playlists}`` for *query*.

    *quick*: without waiting on artists who share a name being told apart; the
    answer then says ``settling`` and search_settled gives them.
    """

    q = (query or '').strip()
    if not q:
        return {'songs': [], 'artists': [], 'albums': [], 'playlists': []}

    cache_key = f'search::{q.lower()}::{limit}'
    cached = _cache_get(cache_key, refresh=lambda: _search_uncached(q, limit))
    if cached is not None:
        with _lock:
            settling = quick and cache_key in _labelling
        return {**cached, 'settling': True} if settling else cached
    return _search_uncached(q, limit, cache_key, quick=quick)


def search_songs(query: str, limit: int = 20) -> list[dict[str, Any]]:
    """Songs alone, one request: on screen before the rest of a search has
    come, and kept for the whole search to use rather than ask twice."""

    q = (query or '').strip()
    if not q:
        return []
    cache_key = f'search-songs::{q.lower()}::{limit}'
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    def ask() -> list[dict[str, Any]]:
        out = _cards(_ytm().search(q, filter='songs', limit=limit), _song_card)
        # Late or not, it is kept: the whole search and the next try use it.
        if out:
            _cache_put(cache_key, out)
        return out

    # The same question still on its way is waited for, not asked again: on a
    # weak line the second copy only slows the first.
    with _lock:
        future = _songs_running.get(cache_key)
        if future is None:
            future = _songs_running[cache_key] = _POOL.submit(ask)
            future.add_done_callback(lambda _done: _songs_running.pop(cache_key, None))
    try:
        return future.result(timeout=_SONGS_WAIT)
    except Exception as exc:
        raise SearchUnavailable('search could not be reached') from exc


def _cards(rows: Any, fn: Any) -> list[dict[str, Any]]:
    """*rows* as cards, each once: YouTube Music can list one thing twice on a
    page."""

    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        card = fn(r)
        if not card:
            continue
        same = str(card.get('video_id') or card.get('browse_id') or '')
        if same and same in seen:
            continue
        seen.add(same)
        out.append(card)
    return out


def search_artists(query: str, limit: int = 6) -> list[dict[str, Any]]:
    """Artist results only, one request, and a failure is raised, not hidden.

    For putting a name to an online artist (see artist_links): search() turns
    every failure into an empty list, which there reads as "no such artist",
    and an app started before the Wi-Fi was up would have written off every
    artist in the library for a week.
    """

    rows = _ytm().search(query, filter='artists', limit=limit)
    out = []
    for r in rows or []:
        if isinstance(r, dict):
            card = _artist_card(r)
            if card:
                out.append(card)
    return out


def _search_uncached(
    q: str, limit: int, cache_key: Optional[str] = None, *, quick: bool = False
) -> dict[str, Any]:
    """The search itself. *quick* gives it back without waiting on artists who
    share a name (see _label_namesakes): it says ``settling`` instead, and
    search_settled has them told apart."""

    if cache_key is None:
        cache_key = f'search::{q.lower()}::{limit}'

    def _run(filt: str, fn) -> Optional[list[dict[str, Any]]]:
        if filt == 'songs':
            # Asked a moment ago for the songs to show first: not asked twice.
            found = _cache_get(f'search-songs::{q.lower()}::{limit}')
            if found is not None:
                return found
        try:
            # One client per worker thread (ytmusicapi is not thread-safe).
            rows = _ytm().search(q, filter=filt, limit=limit)
        except Exception:
            logger.opt(exception=True).debug('explore search %s failed', filt)
            return None  # one failing facet must not fail the whole search
        return _cards(rows, fn)

    # The four facets are independent requests: run them at once. Sequential
    # calls made a search feel like ~4× one round trip.
    facets = (
        ('songs', 'songs', _song_card),
        ('artists', 'artists', _artist_card),
        ('albums', 'albums', _album_card),
        ('playlists', 'community_playlists', _playlist_card),
    )
    # A shared pool, never a `with` block: ThreadPoolExecutor.__exit__ waits
    # for every worker, so one stalled facet would hold the whole request open
    # long past its own timeout. Workers are also reused across searches, so a
    # repeat query skips four thread creations.
    result: dict[str, Any] = {}
    futures = {key: _POOL.submit(_run, filt, fn) for key, filt, fn in facets}
    deadline = time.monotonic() + _FACET_TIMEOUT
    failed = 0
    for key, future in futures.items():
        try:
            rows = future.result(timeout=max(0.1, deadline - time.monotonic()))
        except Exception:
            logger.opt(exception=True).debug('explore search {} gave up', key)
            rows = None
        failed += rows is None
        result[key] = rows or []
    if failed == len(facets):
        # Not one part of the search got an answer: that is no connection,
        # not "no results". Said as nothing found, the window told someone
        # offline that the artist they were looking for did not exist.
        raise SearchUnavailable('search could not be reached')
    artists = result.get('artists') or []
    jobs: dict[str, cf.Future] = {}
    settling = False
    _groups, twins = _twins(artists)
    if twins:
        jobs = _brief_jobs(twins)
        whole = _put_labels(artists, jobs, _NAMESAKE_QUICK if quick else _NAMESAKE_WAIT)
        settling = quick and not whole
    # Don't cache a half-empty answer: the next search should try again.
    if any(result.values()):
        _cache_put(cache_key, result)
    if settling:
        # Told apart on copies of the cards: the ones in this answer are on
        # their way to the window as they are.
        _settle_labels(cache_key, {**result, 'artists': [dict(c) for c in artists]}, jobs)
        return {**result, 'settling': True}
    return result


# Artists who share a name are told apart by a request each (a third of a
# second at best). What is known already goes on the answer; the rest is not
# waited for. The search is shown without it, said to be ``settling``, and the
# window asks for the artists again (search_settled). Up to five seconds in
# all, as before.
_NAMESAKE_QUICK = 0.05
_NAMESAKE_WAIT = 5.0
# The cards still being told apart, by search: at most a couple at once.
_labelling: dict[str, cf.Future] = {}
_LABEL_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix='ytm-namesakes')


def _twins(cards: list[dict[str, Any]]) -> tuple[dict[str, list[dict[str, Any]]], list[dict[str, Any]]]:
    """The cards by name, and those whose name another card has too (six at most)."""

    from .library import fold  # noqa: PLC0415

    groups: dict[str, list[dict[str, Any]]] = {}
    for card in cards:
        groups.setdefault(fold(card.get('name') or ''), []).append(card)
    return groups, [c for group in groups.values() if len(group) > 1 for c in group][:6]


def _brief_jobs(twins: list[dict[str, Any]]) -> dict[str, cf.Future]:
    return {c['browse_id']: _POOL.submit(artist_brief, c['browse_id']) for c in twins}


def _settle_labels(cache_key: str, finished: dict[str, Any], jobs: dict[str, cf.Future]) -> None:
    """Finish telling a search's namesakes apart behind it, and keep that answer."""

    def run() -> dict[str, Any]:
        _put_labels(finished['artists'], jobs, _NAMESAKE_WAIT)
        _cache_put(cache_key, finished)
        return finished

    with _lock:
        future = _LABEL_POOL.submit(run)
        _labelling[cache_key] = future

    def done(_f: cf.Future) -> None:
        with _lock:
            if _labelling.get(cache_key) is future:
                _labelling.pop(cache_key, None)

    future.add_done_callback(done)


def search_settled(query: str, limit: int = 20) -> dict[str, Any]:
    """A search once its namesakes have been told apart (see search)."""

    q = (query or '').strip()
    cache_key = f'search::{q.lower()}::{limit}'
    with _lock:
        running = _labelling.get(cache_key)
    if running is not None:
        try:
            return running.result(timeout=_NAMESAKE_WAIT + 1)
        except Exception:  # noqa: BLE001
            logger.opt(exception=True).debug('namesakes not told apart')
    return search(q, limit)


def _label_namesakes(cards: list[dict[str, Any]], wait: float = _NAMESAKE_WAIT) -> bool:
    """Tell apart artists who share a name.

    A search for "Mavokali" brings back two cards, same name, two channels:
    one has the songs, the other is a channel of videos. Shown as they came,
    they looked like the same artist twice. Each gets what tells them apart
    (their followers, and whether they have songs at all), and one with songs
    goes before one with none.

    Whether every one of them was told apart within *wait*.
    """

    _groups, twins = _twins(cards)
    if not twins:
        return True
    return _put_labels(cards, _brief_jobs(twins), wait)


def _put_labels(cards: list[dict[str, Any]], jobs: dict[str, cf.Future], wait: float) -> bool:
    """What *jobs* found about the namesakes in *cards*, put on them, waiting at
    most *wait* for it. Whether all of it had come."""

    from .library import fold  # noqa: PLC0415

    groups, twins = _twins(cards)
    if not twins:
        return True
    cf.wait([jobs[c['browse_id']] for c in twins if c['browse_id'] in jobs], timeout=max(0.0, wait))
    whole = True
    for card in twins:
        job = jobs.get(card['browse_id'])
        if job is None or not job.done():
            whole = False
            continue
        try:
            brief = job.result()
        except Exception:
            continue
        if brief.get('subscribers') and not card.get('subscribers'):
            card['subscribers'] = brief['subscribers']
        card['has_songs'] = bool(brief.get('has_songs'))
        card['namesake'] = True
    # Within each name, one with songs before one without; everyone else
    # stays where YouTube put them.
    ordered: list[dict[str, Any]] = []
    for card in cards:
        group = groups[fold(card.get('name') or '')]
        if len(group) == 1:
            ordered.append(card)
        elif card is group[0]:
            ordered.extend(sorted(group, key=lambda c: c.get('has_songs') is False))
    cards[:] = ordered
    return whole


# Opened twice before the first answer came (a double click, a page and its
# prefetch): asked of YouTube once (flight.py).
@flight.shared
def artist_brief(browse_id: str) -> dict[str, Any]:
    """An artist's name, picture and followers: one request, remembered."""

    full = _cache_get(f'artist::{browse_id}')
    if full is not None:
        return {
            'name': full.get('name', ''),
            'cover_url': full.get('cover_url', ''),
            'subscribers': full.get('subscribers', ''),
            'has_songs': bool(full.get('has_songs', full.get('songs'))),
            'plain_channel': bool(full.get('plain_channel')),
        }
    key = f'brief::{browse_id}'
    cached = _cache_get(key)
    if cached is not None:
        return cached
    try:
        data = _ytm().get_artist(browse_id)
    except KeyError:
        # A plain channel (see _channel_page): it has a page, not songs.
        page = artist(browse_id)
        out = {'name': page['name'], 'cover_url': page['cover_url'],
               'subscribers': '', 'has_songs': False, 'plain_channel': True}
        _cache_put(key, out)
        return out
    songs = data.get('songs') if isinstance(data.get('songs'), dict) else {}
    out = {
        'name': data.get('name', ''),
        'cover_url': _thumb(data),
        'subscribers': data.get('subscribers') or '',
        'has_songs': bool(songs.get('results') or songs.get('browseId')),
    }
    _cache_put(key, out)
    return out


# Opened twice before the first answer came (a double click, a page and its
# prefetch): asked of YouTube once (flight.py).
@flight.shared
def artists_of_video(video_id: str) -> list[dict[str, str]]:
    """Who YouTube Music credits on a recording, with their ids.

    A failure to reach YouTube is raised, as search_artists does. A page this
    cannot read (some music videos come back in a shape the library does not
    know) is an empty answer: the next song of the artist may do better.
    """

    from .providers import watch_track  # noqa: PLC0415

    key = f'credits::{video_id}'
    cached = _cache_get(key)
    if cached is not None:
        return cached
    track = watch_track(video_id)
    if track is None:
        return []
    out = _artists_list(track)
    _cache_put(key, out)
    return out


# ---------------------------------------------------------------------------
# Artist page
# ---------------------------------------------------------------------------


def _section_songs(section: Any) -> list[dict[str, Any]]:
    songs: list[dict[str, Any]] = []
    results = (section or {}).get('results') if isinstance(section, dict) else None
    for r in results or []:
        if not isinstance(r, dict):
            continue
        vid = r.get('videoId')
        if not vid:
            continue
        album = r.get('album') or {}
        songs.append({
            'song_id': vid,
            'name': r.get('title', ''),
            'artists': _artist_names(r) or [r.get('artist', '')],
            'artist_ids': _artists_list(r),
            'album_name': album.get('name', '') if isinstance(album, dict) else '',
            'album_id': album.get('id', '') if isinstance(album, dict) else '',
            'video_id': vid,
            'like_status': r.get('likeStatus') or '',
            'cover_url': _thumb(r),
            'duration': _parse_duration(r.get('duration')),
            'url': f'https://music.youtube.com/watch?v={vid}',
            'source': 'youtube',
        })
    return songs


def _section_albums(section: Any) -> list[dict[str, Any]]:
    albums: list[dict[str, Any]] = []
    results = (section or {}).get('results') if isinstance(section, dict) else None
    for r in results or []:
        if not isinstance(r, dict):
            continue
        card = _album_card(r)
        if card:
            albums.append(card)
    return albums


def _playlist_songs(browse_id: str, limit: int = 200) -> list[dict[str, Any]]:
    """Return all songs from a YT-Music playlist browseId (e.g. an artist's
    full songs list), normalized to song dicts."""

    pid = browse_id[2:] if browse_id.startswith('VL') else browse_id
    try:
        data = _ytm().get_playlist(pid, limit=limit)
    except Exception:
        logger.opt(exception=True).debug('artist songs playlist failed %s', pid)
        return []
    songs: list[dict[str, Any]] = []
    for t in data.get('tracks') or []:
        if not isinstance(t, dict):
            continue
        vid = t.get('videoId')
        if not vid:
            continue
        album_obj = t.get('album') or {}
        songs.append({
            'song_id': vid,
            'name': t.get('title', ''),
            'artists': _artist_names(t),
            'artist_ids': _artists_list(t),
            'album_name': album_obj.get('name', '')
            if isinstance(album_obj, dict)
            else '',
            'album_id': album_obj.get('id', '') if isinstance(album_obj, dict) else '',
            'video_id': vid,
            'like_status': t.get('likeStatus') or '',
            'cover_url': _thumb(t),
            'duration': t.get('duration_seconds')
            or _parse_duration(t.get('duration')),
            'url': f'https://music.youtube.com/watch?v={vid}',
            'source': 'youtube',
        })
    return songs


def _artist_full_albums(browse_id: str, section: Any, channel_id: str, kind: str) -> list[dict[str, Any]]:
    """Return the full album/single list. If the section has a ``params``
    token, fetch the complete paginated list; otherwise use the inline preview."""

    if not isinstance(section, dict):
        return []
    params = section.get('params')
    if params and channel_id:
        try:
            rows = _ytm().get_artist_albums(channel_id, params)
            out = []
            for r in rows or []:
                if isinstance(r, dict):
                    card = _album_card(r)
                    if card:
                        out.append(card)
            if out:
                return out
        except Exception as exc:
            logger.debug('get_artist_albums fallback: {}', exc.__class__.__name__)
    return _section_albums(section)


# A channel page lists this many uploads at most: enough to play through,
# and one page load stays a few seconds.
_CHANNEL_UPLOADS = 200


def _channel_listing(channel_id: str) -> dict[str, Any]:
    """The channel's own uploads list, read the way yt-dlp reads it.

    A flat listing is one page load and gives every upload (up to the cap),
    where a video search for the channel's name found only the few uploads
    that happened to rank. Kept apart so tests can answer it.
    """

    import yt_dlp  # noqa: PLC0415  (heavy; only a channel page needs it)

    from .streaming import _YDL_LOGGER, _cookiefile  # noqa: PLC0415

    opts: dict[str, Any] = {
        'quiet': True,
        'no_warnings': True,
        'logger': _YDL_LOGGER,
        'extract_flat': 'in_playlist',
        'playlistend': _CHANNEL_UPLOADS,
        'skip_download': True,
        'socket_timeout': 10,
    }
    jar = _cookiefile()
    if jar is not None:
        opts['cookiefile'] = jar
    url = f'https://www.youtube.com/channel/{channel_id}/videos'
    with yt_dlp.YoutubeDL(opts) as ydl:
        return ydl.extract_info(url, download=False) or {}


def _channel_page(channel_id: str) -> dict[str, Any]:
    """The page of a channel YouTube Music has no artist page for.

    Its name, picture and uploads come from the channel itself. Raises if the
    channel cannot be found at all, so a wrong id is still an error.
    """

    try:
        info = _channel_listing(channel_id)
    except Exception as exc:
        raise LookupError(f'no channel {channel_id}') from exc
    name = (info.get('channel') or info.get('uploader') or '').strip()
    if not name:
        raise LookupError(f'no channel {channel_id}')
    # The listing's pictures mix wide banners with the square avatar; the
    # page wants the avatar.
    pics = [t for t in info.get('thumbnails') or [] if isinstance(t, dict) and t.get('url')]
    avatar = next((t['url'] for t in pics if t.get('id') == 'avatar_uncropped'), '') or next(
        (t['url'] for t in pics if t.get('width') and t.get('width') == t.get('height')), ''
    )

    songs: list[dict[str, Any]] = []
    seen: set[str] = set()
    for e in info.get('entries') or []:
        vid = e.get('id') if isinstance(e, dict) else None
        # Shelves and shorts tabs can show up as entries too: only an
        # 11-character video id is an upload that plays.
        if not vid or vid in seen or len(vid) != 11:
            continue
        seen.add(vid)
        thumbs = [t for t in e.get('thumbnails') or [] if isinstance(t, dict) and t.get('url')]
        cover = max(thumbs, key=lambda t: t.get('width') or 0)['url'] if thumbs else ''
        songs.append({
            'song_id': vid,
            'name': e.get('title') or '',
            'artists': [name],
            'artist_ids': [{'name': name, 'id': channel_id}],
            'album_name': '',
            'album_id': '',
            'video_id': vid,
            'like_status': '',
            'cover_url': cover or f'https://i.ytimg.com/vi/{vid}/hqdefault.jpg',
            'duration': int(e.get('duration') or 0),
            'url': f'https://music.youtube.com/watch?v={vid}',
            'source': 'youtube',
        })

    return {
        'type': 'artist',
        'browse_id': channel_id,
        'name': name,
        'description': about(info.get('description')),
        'cover_url': avatar,
        'subscribers': '',
        'monthly_listeners': '',
        'channel_id': channel_id,
        'songs': songs,
        'albums': [],
        'singles': [],
        'has_songs': False,
        'plain_channel': True,
        'related': [],
    }


_CHANNEL_ID = re.compile(r'UC[\w-]{22}')


def _nothing_at(browse_id: str, exc: Exception) -> bool:
    """The catalogue saying it has nothing at this id (an old link, a mistyped
    one), rather than failing to answer: asked for what cannot be a channel's
    id it says 400, and for a channel it has not, 404."""

    said = str(exc)
    return 'HTTP 404' in said or ('HTTP 400' in said and not _CHANNEL_ID.fullmatch(browse_id))


# An artist's page is two waits on YouTube one after the other: the artist,
# then their songs, albums and singles, which only that first answer says how
# to ask for. The first answer already has the top songs, albums and singles
# the artist's own page shows, so the window can have those at once
# (artist_quick) while the rest comes (artist_settled). One fetch per artist at
# a time, whoever asks: the page warmed by a pointer resting on a card and the
# click that follows used to ask twice.
_ARTIST_WAIT = 75.0
_PAGE_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix='ytm-page')
_artist_running: dict[str, tuple[cf.Future, cf.Future]] = {}


def _artist_head(browse_id: str) -> tuple[Optional[dict[str, Any]], Optional[dict[str, Any]]]:
    """The artist as YouTube Music first answers, or (None, the whole page)
    for a page that is complete from the start."""

    try:
        return _ytm().get_artist(browse_id), None
    except KeyError:
        # A plain YouTube channel (a user who uploads, not a Music artist)
        # has no artist header, and ytmusicapi fails on it. Its uploads still
        # play, so give it a page of its own instead of an error.
        return None, _channel_page(browse_id)
    except Exception as exc:
        if _nothing_at(browse_id, exc):
            raise LookupError('no such artist') from exc
        raise


def _artist_fetch(browse_id: str) -> tuple[cf.Future, cf.Future]:
    """The fetch of an artist's page running now, started if there is none:
    (its first answer, the whole page)."""

    with _lock:
        running = _artist_running.get(browse_id)
        if running is not None:
            return running
        head: cf.Future = cf.Future()
        whole: cf.Future = cf.Future()
        mine = (head, whole)
        _artist_running[browse_id] = mine

    def run() -> None:
        try:
            data, page = _artist_head(browse_id)
            head.set_result((data, page))
            if page is None:
                page = _artist_page(browse_id, data)
            _cache_put(f'artist::{browse_id}', page)
            whole.set_result(page)
        except BaseException as exc:  # noqa: BLE001  (handed to whoever waits)
            for future in mine:
                if not future.done():
                    future.set_exception(exc)
        finally:
            with _lock:
                if _artist_running.get(browse_id) is mine:
                    _artist_running.pop(browse_id, None)

    try:
        _PAGE_POOL.submit(run)
    except RuntimeError as exc:  # shutting down
        with _lock:
            _artist_running.pop(browse_id, None)
        for future in mine:
            future.set_exception(exc)
    return mine


def artist(browse_id: str) -> dict[str, Any]:
    """An artist's whole page."""

    cached = _cache_get(f'artist::{browse_id}')
    if cached is not None:
        return cached
    return _artist_fetch(browse_id)[1].result(timeout=_ARTIST_WAIT)


def artist_quick(browse_id: str) -> dict[str, Any]:
    """An artist's page as soon as YouTube Music's first answer is in: the top
    songs, albums and singles that answer shows, said to be ``settling`` while
    the rest comes. The whole page when that is known already."""

    cached = _cache_get(f'artist::{browse_id}')
    if cached is not None:
        return cached
    head, whole = _artist_fetch(browse_id)
    data, page = head.result(timeout=_ARTIST_WAIT)
    if page is not None:
        return page
    if whole.done() and whole.exception() is None:
        return whole.result()
    return {**_artist_preview(browse_id, data), 'settling': True}


def artist_settled(browse_id: str) -> dict[str, Any]:
    """An artist's whole page, waiting for the fetch artist_quick left running."""

    cached = _cache_get(f'artist::{browse_id}')
    if cached is not None:
        return cached
    with _lock:
        running = _artist_running.get(browse_id)
    if running is not None:
        return running[1].result(timeout=_ARTIST_WAIT)
    return artist(browse_id)


def _artist_about(browse_id: str, data: dict[str, Any]) -> dict[str, Any]:
    """What the page says of the artist, the same however much of it has come."""

    songs_section = data.get('songs') or {}
    return {
        'type': 'artist',
        'browse_id': browse_id,
        'name': data.get('name', ''),
        'description': about(data.get('description')),
        'cover_url': _thumb(data),
        'subscribers': data.get('subscribers') or '',
        'monthly_listeners': data.get('monthlyListeners') or '',
        'channel_id': data.get('channelId') or (browse_id if str(browse_id).startswith('UC') else ''),
        # Songs of their own, as against the videos standing in for them
        # (see _artist_page): what tells two artists of one name apart in search.
        'has_songs': bool(
            (isinstance(songs_section, dict) and (songs_section.get('browseId') or songs_section.get('results')))
        ),
        # The artists their listeners also play ("Fans also like").
        'related': _related_artists(data.get('related')),
    }


def _artist_preview(browse_id: str, data: dict[str, Any]) -> dict[str, Any]:
    """The page from the first answer alone: what the artist's own page shows."""

    return {
        **_artist_about(browse_id, data),
        'songs': _section_songs(data.get('songs')) or _section_songs(data.get('videos')),
        'albums': _section_albums(data.get('albums')),
        'singles': _section_albums(data.get('singles')),
    }


def _artist_page(browse_id: str, data: dict[str, Any]) -> dict[str, Any]:
    """The whole page: every song, album and single, from the first answer."""

    channel_id = data.get('channelId') or browse_id

    # The artist page needs three more things from YouTube: the full songs
    # playlist, the full album list and the full singles list. They only
    # depend on the response above, not on each other, so running them one
    # after another was spending three round trips of wall clock on work
    # that fits in one. Measured serially: 1.1 s + 1.9 s + two more.
    songs_section = data.get('songs') or {}
    songs_bid = (
        songs_section.get('browseId') if isinstance(songs_section, dict) else None
    )

    videos_section = data.get('videos') or {}
    videos_bid = (
        videos_section.get('browseId') if isinstance(videos_section, dict) else None
    )

    def _songs() -> list[dict[str, Any]]:
        # Prefer the artist's songs *playlist* (every track) over the
        # five-track inline preview.
        rows = _playlist_songs(songs_bid) if songs_bid else []
        rows = rows or _section_songs(songs_section)
        if rows:
            return rows
        # Some artists YouTube Music lists have videos and no songs at all
        # (a channel of music videos). Their page used to come up with
        # nothing to play; the videos are what they have.
        rows = _playlist_songs(videos_bid, 100) if videos_bid else []
        return rows or _section_songs(videos_section)

    jobs = {
        'songs': _POOL.submit(_songs),
        'albums': _POOL.submit(
            _artist_full_albums, browse_id, data.get('albums'), channel_id, 'albums'
        ),
        'singles': _POOL.submit(
            _artist_full_albums, browse_id, data.get('singles'), channel_id, 'singles'
        ),
    }

    def _done(name: str, fallback):
        try:
            # Generous: this is the whole page, and a slow section is still
            # better than an empty one.
            return jobs[name].result(timeout=20)
        except Exception:
            logger.opt(exception=True).debug('artist {} section failed', name)
            return fallback

    return {
        **_artist_about(browse_id, data),
        'songs': _done('songs', []),
        'albums': _done('albums', []),
        'singles': _done('singles', []),
    }


def _related_artists(section: Any) -> list[dict[str, Any]]:
    rows = section.get('results') if isinstance(section, dict) else None
    out = []
    for row in rows or []:
        if not isinstance(row, dict) or not row.get('browseId') or not row.get('title'):
            continue
        out.append({
            'browse_id': row['browseId'],
            'name': row['title'],
            'cover_url': _thumb(row),
            'subscribers': row.get('subscribers') or '',
        })
    return out[:12]


# ---------------------------------------------------------------------------
# Album page
# ---------------------------------------------------------------------------


class NotFound(Exception):
    """Nothing is at this address on YouTube Music: an old link, or an id of
    another kind. Said to the window as such; no fault of Dannify's."""


# Opened twice before the first answer came (a double click, a page and its
# prefetch): asked of YouTube once (flight.py).
@flight.shared
def album(browse_id: str) -> dict[str, Any]:
    cache_key = f'album::{browse_id}'
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached
    # An album's playlist (a link someone shared) has its album behind it.
    if browse_id.startswith('OLAK'):
        browse_id = _ytm().get_album_browse_id(browse_id) or ''
    if not browse_id.startswith('MPRE'):
        raise NotFound(browse_id[:60])
    data = _ytm().get_album(browse_id)
    cover = _thumb(data)
    artists = _artist_names(data)
    tracks: list[dict[str, Any]] = []
    for i, t in enumerate(data.get('tracks') or [], start=1):
        if not isinstance(t, dict):
            continue
        vid = t.get('videoId')
        if not vid:
            continue
        t_artists = _artist_names(t) or artists
        tracks.append({
            'song_id': vid,
            'name': t.get('title', ''),
            'artists': t_artists,
            'artist_ids': _artists_list(t),
            'album_name': data.get('title', ''),
            'album_id': browse_id,
            'video_id': vid,
            'like_status': t.get('likeStatus') or '',
            'cover_url': _thumb(t) or cover,
            'duration': t.get('duration_seconds')
            or _parse_duration(t.get('duration')),
            'track_number': i,
            'url': f'https://music.youtube.com/watch?v={vid}',
            'source': 'youtube',
        })
    out = {
        'type': 'album',
        'browse_id': browse_id,
        'name': data.get('title', ''),
        'cover_url': cover,
        'artists': artists,
        'artist_ids': _artists_list(data),
        'year': str(data.get('year') or ''),
        'track_count': data.get('trackCount') or len(tracks),
        'description': about(data.get('description')),
        'tracks': tracks,
    }
    _cache_put(cache_key, out)
    return out


# ---------------------------------------------------------------------------
# Playlist page
# ---------------------------------------------------------------------------


def _clean_playlist_id(browse_id: str) -> str:
    # ytmusicapi accepts the raw playlistId; search returns VL-prefixed ids.
    bid = browse_id.strip()
    if bid.startswith('VL'):
        bid = bid[2:]
    return bid


# ----- podcasts -------------------------------------------------------------
_SPOKEN = re.compile(r'(\d+)\s*(hr|h|hour|hours|min|m|minute|minutes|sec|s|seconds?)\b', re.I)


def _spoken_seconds(value: Any) -> int:
    """An episode's length as YouTube Music says it: "2 hr 43 min", or 1:02:03."""

    found = _parse_duration(value)
    if found or not isinstance(value, str):
        return found
    total = 0
    for amount, unit in _SPOKEN.findall(value):
        unit = unit.lower()
        total += int(amount) * (3600 if unit.startswith('h') else 60 if unit.startswith('m') else 1)
    return total


# Opened twice before the first answer came (a double click, a page and its
# prefetch): asked of YouTube once (flight.py).
@flight.shared
def podcast(browse_id: str, limit: int = 100) -> dict[str, Any]:
    """A podcast as a playlist of its episodes, the shape ``playlist`` gives.

    *browse_id* is YouTube Music's (MPSP and the episodes' playlist id) or the
    playlist id alone, as a youtube.com link has it.
    """

    bid = browse_id.strip()
    if not bid.startswith('MPSP'):
        bid = 'MPSP' + _clean_playlist_id(bid)
    cache_key = f'podcast::{bid}::{limit}'
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached
    data = _ytm().get_podcast(bid, limit=limit)
    cover = _thumb(data)
    title = data.get('title') or ''
    author = data.get('author') or {}
    host = author.get('name', '') if isinstance(author, dict) else str(author or '')
    tracks: list[dict[str, Any]] = []
    for i, e in enumerate(data.get('episodes') or [], start=1):
        vid = e.get('videoId') if isinstance(e, dict) else None
        if not vid:
            continue
        tracks.append({
            'song_id': vid,
            'name': e.get('title', ''),
            'artists': [title or host],
            'artist_ids': [],
            'album_name': title,
            'album_id': '',
            'video_id': vid,
            'like_status': '',
            'cover_url': _thumb(e) or cover,
            'duration': _spoken_seconds(e.get('duration')),
            'track_number': i,
            'url': f'https://music.youtube.com/watch?v={vid}',
            'source': 'youtube',
            'podcast': True,
        })
    out = {
        'type': 'playlist',
        'podcast': True,
        'browse_id': bid,
        'name': title,
        'cover_url': cover,
        'description': about(data.get('description')),
        'author': host,
        'track_count': len(tracks),
        'tracks': tracks,
    }
    _cache_put(cache_key, out)
    return out


def _folded(text: str) -> str:
    return re.sub(r'[^\w]+', ' ', (text or '').casefold()).strip()


def find_podcast(name: str) -> Optional[dict[str, Any]]:
    """The podcast called *name* on YouTube Music: ``{browse_id, name}``, or None."""

    want = _folded(name)
    if not want:
        return None
    rows = [
        r for r in _ytm().search(name, filter='podcasts', limit=10) or []
        if isinstance(r, dict) and r.get('browseId')
    ]
    # The same name first; else one name the start of the other ("The Daily"
    # and "The Daily (Podcast)"), never a word or two in common.
    for close in (False, True):
        for r in rows:
            got = _folded(r.get('title', ''))
            if got == want or (close and min(len(got), len(want)) >= 6 and (got.startswith(want) or want.startswith(got))):
                return {'browse_id': r['browseId'], 'name': r.get('title', '')}
    return None


def find_episode(show: str, title: str) -> Optional[dict[str, Any]]:
    """An episode of *show* called *title* on YouTube Music, as a song."""

    want_show, want_title = _folded(show), _folded(title)
    if not want_title:
        return None
    for r in _ytm().search(f'{show} {title}'.strip(), filter='episodes', limit=10) or []:
        if not isinstance(r, dict) or not r.get('videoId'):
            continue
        pod = r.get('podcast') or {}
        got_show = _folded(pod.get('name', '') if isinstance(pod, dict) else '')
        got_title = _folded(r.get('title', ''))
        same_show = not want_show or got_show == want_show or want_show in got_show or got_show in want_show
        same_title = want_title in got_title or got_title in want_title
        if same_show and same_title:
            vid = r['videoId']
            return {
                'song_id': vid,
                'video_id': vid,
                'name': r.get('title', ''),
                'artists': [pod.get('name', '') if isinstance(pod, dict) else show],
                'album_name': pod.get('name', '') if isinstance(pod, dict) else show,
                'cover_url': _thumb(r),
                'duration': _spoken_seconds(r.get('duration')),
                'url': f'https://music.youtube.com/watch?v={vid}',
                'source': 'youtube',
                'podcast': True,
            }
    return None


# Opened twice before the first answer came (a double click, a page and its
# prefetch): asked of YouTube once (flight.py).
@flight.shared
def playlist(browse_id: str, limit: int = 200) -> dict[str, Any]:
    pid = _clean_playlist_id(browse_id)
    if pid.startswith('MPSP'):
        return podcast(pid, limit=min(limit, 100))
    cache_key = f'playlist::{pid}::{limit}'
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached
    try:
        data = _ytm().get_playlist(pid, limit=limit)
    except KeyError:
        # A podcast's episodes are a playlist YouTube Music will not open as
        # one (a youtube.com link to a show): opened as the podcast it is.
        if pid.startswith('PL'):
            return podcast(pid, limit=min(limit, 100))
        raise NotFound(pid[:60]) from None
    cover = _thumb(data)
    tracks: list[dict[str, Any]] = []
    for i, t in enumerate(data.get('tracks') or [], start=1):
        if not isinstance(t, dict):
            continue
        vid = t.get('videoId')
        if not vid:
            continue
        album_obj = t.get('album') or {}
        tracks.append({
            'song_id': vid,
            'name': t.get('title', ''),
            'artists': _artist_names(t),
            'artist_ids': _artists_list(t),
            'album_name': album_obj.get('name', '')
            if isinstance(album_obj, dict)
            else '',
            'album_id': album_obj.get('id', '') if isinstance(album_obj, dict) else '',
            'video_id': vid,
            'like_status': t.get('likeStatus') or '',
            'cover_url': _thumb(t) or cover,
            'duration': t.get('duration_seconds')
            or _parse_duration(t.get('duration')),
            'track_number': i,
            'url': f'https://music.youtube.com/watch?v={vid}',
            'source': 'youtube',
        })
    author = data.get('author') or {}
    out = {
        'type': 'playlist',
        'browse_id': pid,
        'name': data.get('title', ''),
        # A chart's own picture carries its maker's mark: its first song's instead.
        'cover_url': (tracks and marked(author) and tracks[0].get('cover_url')) or cover,
        'description': ours(data.get('description')),
        'author': ours(author.get('name', '') if isinstance(author, dict) else author),
        'track_count': data.get('trackCount') or len(tracks),
        'tracks': tracks,
    }
    _cache_put(cache_key, out)
    return out

"""Lyrics providers used to enrich downloaded audio files and the live player.

Two sources. ``lrclib`` (https://lrclib.net), where people publish their own,
is asked with its exact ``/get``, and its fuzzy ``/search`` over several
strategies when that finds nothing timed.
YouTube Music's own lyrics tab (lyrics_ytm.py), licensed and timed, is asked
beside it whenever the recording's video id is known: an exact match by id
rather than a guess by title. Which one is shown:

1. YouTube Music, timed: licensed, for this very recording, and the most
   accurate there is. Unless its timing runs past the end of the song (it
   is then for a longer version of it).
2. LRCLIB, timed: its exact match or its best search hit. Timed lyrics from
   either source always come before words alone from the other.
3. YouTube Music's words, untimed.
4. LRCLIB's words, untimed.

Lyrics somebody wrote or fixed in Dannify's editor are kept as that song's
own choice when they are published (lyrics_chosen.py), above all of these.

More sources can be asked as well, each one a switch in Settings
(lyrics_more.py: lrc.red's Apple Music lyrics, KuGou, QQ Music). With any of
them on, the lookup is _fetch_more: YouTube Music, LRCLIB and lrc.red at
once, KuGou when nothing word-timed was found, QQ Music when nothing passed
the checks; and what is shown is decided by the checks in lyrics_checks.py
(another cut, another song, a doctored text, timing that disagrees with the
majority) rather than by the order above. With all of them off, the order
above holds exactly as it did.

LRCLIB is asked by its exact /get first and searched only when that has no
timed lyrics; when it asks for quiet (429) it is left alone for as long as
its Retry-After says.

The others stay a tap away as versions. A shared, pooled HTTP session keeps
concurrent lyric requests fast.
"""

from __future__ import annotations

import re as _re
from dataclasses import dataclass
from typing import Any, Callable, Optional

import requests
from loguru import logger
from requests.adapters import HTTPAdapter

LRCLIB_BASE = 'https://lrclib.net/api'
# lrclib asks clients to identify themselves; sending the Lrclib-Client header
# (and a matching User-Agent) improves reliability and rate-limit treatment.
_CLIENT_ID = 'Dannify/3.1 (https://github.com/Riskraptor/Dannify)'

SUPPORTED_PROVIDERS = {'lrclib'}
# Read beside lrclib when a song's video id is known; not a setting.
YTM = 'ytm'

# The extra sources switched on (lyrics_more.py), set from the settings at
# start and whenever they change (set_extra_sources). With none, a lookup is
# LRCLIB and YouTube Music alone, as it always was.
_extras: tuple[str, ...] = ()


def set_extra_sources(names: Any) -> tuple[str, ...]:
    """Which of lyrics_more.SOURCES are asked beside LRCLIB and YouTube
    Music: any of them, in their own order. Returns what was kept."""

    global _extras
    from .lyrics_more import SOURCES

    wanted = {str(n) for n in names} if isinstance(names, (list, tuple, set, frozenset)) else set()
    _extras = tuple(s for s in SOURCES if s in wanted)
    return _extras


def extra_sources() -> tuple[str, ...]:
    """The extra sources asked now: the ones switched on in Settings, less
    any the owner has switched off for every copy in the signed live file
    (control.py: ``lyrics_more`` for all of them, ``lyrics_<name>`` for one).
    Default on: with nothing said, Settings decide."""

    if not _extras:
        return ()
    try:
        from . import control

        off = control.switched_off()
    except Exception:  # noqa: BLE001 - the owner's file unread: Settings decide
        return _extras
    if 'lyrics_more' in off:
        return ()
    return tuple(s for s in _extras if f'lyrics_{s}' not in off)


def _extras_tag() -> str:
    """Part of the cache key: lyrics found with other sources asked are kept
    apart, so switching one off or on (here or by the owner) looks the song
    up again, and the key with none is the one lyrics were always kept
    under."""

    extras = extra_sources()
    return '|+' + '+'.join(extras) if extras else ''

# Shared, connection-pooled session so many simultaneous lyric lookups reuse
# sockets instead of paying TLS setup each time.
_session = requests.Session()
_session.headers.update({
    'User-Agent': _CLIENT_ID,
    'Lrclib-Client': _CLIENT_ID,
})
_adapter = HTTPAdapter(pool_connections=20, pool_maxsize=40, max_retries=0)
_session.mount('https://', _adapter)
_session.mount('http://', _adapter)

# (connect, read) timeout. Queries run in parallel now, so we can afford a
# tighter read deadline: the fastest successful query wins, and results are
# cached (memory + disk) so the wait is paid at most once per song, ever.
_TIMEOUT = (4.0, 8.0)


@dataclass
class Lyrics:
    plain: Optional[str] = None
    synced: Optional[str] = None
    # What a version is, for the picker: its length, whether it is timed word
    # by word, how many lines. Only versions carry it; it is not persisted.
    about: Optional[dict] = None

    def has_any(self) -> bool:
        return bool(self.plain) or bool(self.synced)


# Small in-memory cache so repeated lookups for the same track are instant and
# we don't hammer lrclib (which is rate-limited and sometimes slow).
import json as _json
import threading as _threading
from collections import OrderedDict as _OrderedDict
from pathlib import Path as _Path

_lyrics_cache: "_OrderedDict[str, Optional[Lyrics]]" = _OrderedDict()
_lyrics_cache_lock = _threading.Lock()
# One write of the cache file at a time.
_persist_lock = _threading.Lock()
# When a lookup last failed to reach the source at all, as opposed to reaching
# it and hearing there are no lyrics. A time rather than a flag because the
# lookups run on a pool of their own threads.
_last_trouble = 0.0


def _mark_trouble() -> None:
    global _last_trouble
    import time as _time

    _last_trouble = _time.monotonic()
_LYRICS_CACHE_MAX = 256
_cache_path: Optional[_Path] = None


def init_cache(database_dir) -> None:
    """Load the persistent lyrics cache so the lrclib cost is paid once *ever*
    (across restarts), not once per session. Misses are cached too."""

    global _cache_path
    _cache_path = _Path(database_dir) / 'lyrics_cache.json'
    try:
        if _cache_path.exists():
            raw = _json.loads(_cache_path.read_text(encoding='utf-8'))
            with _lyrics_cache_lock:
                for k, v in raw.items():
                    _lyrics_cache[k] = (
                        None
                        if v is None
                        else Lyrics(
                            plain=v.get('plain'),
                            synced=v.get('synced'),
                            about={'source': v['src'], 'credit': v.get('credit', '')} if v.get('src') else None,
                        )
                    )
            logger.info('Lyrics cache loaded ({} entries)', len(_lyrics_cache))
    except Exception:
        logger.opt(exception=True).debug('Could not load lyrics cache')


def _persist_cache() -> None:
    if _cache_path is None:
        return

    def _run() -> None:
        # One writer at a time, and the file replaced whole. Two saves at once
        # (a few downloads fetching lyrics together) used to write into the
        # same file side by side, leaving the tail of the longer one behind the
        # shorter: the next start read that as broken JSON and began with an
        # empty cache.
        try:
            with _persist_lock:
                with _lyrics_cache_lock:
                    snapshot = {k: _kept(v) for k, v in _lyrics_cache.items()}
                part = _cache_path.with_name(_cache_path.name + '.part')
                part.write_text(_json.dumps(snapshot), encoding='utf-8')
                import os as _os

                _os.replace(part, _cache_path)
        except Exception:
            logger.opt(exception=True).debug('Could not persist lyrics cache')

    # Write off the request path so persistence never adds latency.
    _threading.Thread(target=_run, daemon=True).start()


def _kept(value: Optional[Lyrics]) -> Optional[dict[str, Any]]:
    if value is None:
        return None
    out: dict[str, Any] = {'plain': value.plain, 'synced': value.synced}
    about = value.about or {}
    if about.get('source') and about.get('source') != 'lrclib':
        out['src'] = about['source']
        out['credit'] = about.get('credit', '')
    return out


def _base_key(song: dict[str, Any]) -> str:
    artists = song.get('artists') or []
    a = (artists[0] if artists else '').strip().lower()
    return f"{a}|{(song.get('name') or '').strip().lower()}"


def _cache_key(song: dict[str, Any]) -> str:
    """Artist, title and, when known, length: two cuts of a song with one
    name (a radio edit, the album take) were kept as one, so the lyrics and
    versions found for the first were shown, and ranked, for the second."""

    base = _base_key(song)
    try:
        seconds = int(float(song.get('duration') or 0))
    except (TypeError, ValueError):
        seconds = 0
    key = f'{base}|{seconds}' if seconds > 0 else base
    # Looked up with YouTube Music as well: kept apart from what was found by
    # LRCLIB alone, a miss there included, which YouTube Music may well fill.
    video_id = _video_id(song)
    return f'yt:{video_id}|{key}' if video_id else key


def _video_id(song: dict[str, Any]) -> str:
    from . import lyrics_ytm

    value = song.get('video_id')
    return value if lyrics_ytm.is_video_id(value) else ''


def _same_song(key: str, base: str) -> bool:
    if key.startswith('yt:') and '|' in key:
        key = key.split('|', 1)[1]
    return key == base or key.startswith(base + '|')


def clear_cache(song: Optional[dict[str, Any]] = None) -> None:
    """Drop cached lyrics so the next lookup re-queries the source.

    With *song* clears just that track; otherwise clears everything. Used by
    the "refresh lyrics" button when the source may have updated.
    """

    with _lyrics_cache_lock:
        if song is not None:
            # Every length of it: a song published is asked for by name.
            base = _base_key(song)
            for cache in (_lyrics_cache, _versions_cache):
                for key in [k for k in cache if _same_song(k, base)]:
                    cache.pop(key, None)
        else:
            _lyrics_cache.clear()
            _versions_cache.clear()
    _persist_cache()


def fetch(song: dict[str, Any], providers: list[str]) -> Optional[Lyrics]:
    """Try each configured provider in order; return the first hit.

    Providers are isolated: an exception or timeout in one is logged compactly
    and the next provider is attempted, so the lookup degrades gracefully.
    Results (including misses) are cached so the cost is paid at most once.
    """

    tag = _extras_tag()
    key = _cache_key(song) + tag
    base = _base_key(song)
    if base.strip('|'):
        with _lyrics_cache_lock:
            # What was kept before lengths were part of the key still counts,
            # so nothing found earlier is looked up again, or lost offline:
            # for a lookup by LRCLIB alone. One with YouTube Music, or with
            # more sources, asks again.
            for k in ((key,) if key.startswith('yt:') or tag else (key, base)):
                if k in _lyrics_cache:
                    _lyrics_cache.move_to_end(k)
                    return _lyrics_cache[k]

    # Asked for twice at once (the lyrics shown and the lyrics fetched ahead,
    # most often): one lookup answers both.
    from . import flight

    return flight.once(
        ('lyrics', key, tuple(providers or ())),
        lambda: _fetch_and_keep(song, providers, key, base, tag),
    )


def _fetch_and_keep(
    song: dict[str, Any], providers: list[str], key: str, base: str, tag: str
) -> Optional[Lyrics]:
    import time as _time

    started = _time.monotonic()
    result = _fetch_uncached(song, providers)

    # "No lyrics" is only worth remembering when the source said so. One that
    # could not be reached (offline, a timeout, the service having a bad
    # minute) used to be written down as a miss, for good, across restarts.
    if result is None and _last_trouble >= started:
        if tag and base.strip('|'):
            # What was found for the song before, by fewer sources, is
            # better than nothing while the sources cannot be reached.
            with _lyrics_cache_lock:
                for k in (_cache_key(song), base):
                    if _lyrics_cache.get(k) is not None:
                        return _lyrics_cache[k]
        return None

    if base.strip('|'):
        with _lyrics_cache_lock:
            _lyrics_cache[key] = result
            _lyrics_cache.move_to_end(key)
            while len(_lyrics_cache) > _LYRICS_CACHE_MAX:
                _lyrics_cache.popitem(last=False)
        _persist_cache()  # async, off the request path
    return result


def _fetch_uncached(
    song: dict[str, Any], providers: list[str]
) -> Optional[Lyrics]:
    video_id = _video_id(song)
    if 'lrclib' in (providers or ['lrclib']):
        extras = extra_sources()
        if extras:
            return _fetch_more(song, video_id, extras)
        if video_id:
            return _fetch_both(song, video_id)
    tried = 0
    for name in providers or []:
        fn = _PROVIDER_FNS.get(name)
        if fn is None:
            continue
        tried += 1
        try:
            result = fn(song)
        except Exception as exc:
            logger.warning(
                'lyrics provider {!r} error: {}', name, exc.__class__.__name__
            )
            _mark_trouble()
            continue
        if result and result.has_any():
            return result
    # Safety net: if nothing was configured/usable, still try lrclib once.
    if tried == 0 and 'lrclib' in SUPPORTED_PROVIDERS:
        try:
            return _fetch_lrclib(song)
        except Exception:
            return None
    return None


# YouTube Music's lyrics of a recording, by video id: kept for the versions
# list and a search, which would otherwise ask again a moment later.
_ytm_cache: "_OrderedDict[str, Optional[Lyrics]]" = _OrderedDict()


def _fetch_ytm(video_id: str) -> Optional[Lyrics]:
    from . import lyrics_ytm

    with _lyrics_cache_lock:
        if video_id in _ytm_cache:
            _ytm_cache.move_to_end(video_id)
            return _ytm_cache[video_id]
    try:
        found = lyrics_ytm.fetch(video_id)
    except Exception as exc:
        # Said where a phone's log shows it: a failure here once hid every
        # lyric YouTube Music has, unseen.
        logger.info('YouTube Music lyrics of {} not fetched: {}: {}', video_id, exc.__class__.__name__, str(exc)[:160])
        _mark_trouble()
        return None
    result = None
    if found and (found.get('synced') or found.get('plain')):
        result = Lyrics(
            plain=found.get('plain'),
            synced=found.get('synced'),
            about={'source': YTM, 'credit': found.get('credit', '')},
        )
    with _lyrics_cache_lock:
        _ytm_cache[video_id] = result
        while len(_ytm_cache) > 256:
            _ytm_cache.popitem(last=False)
    return result


_pool = None


def _background():  # noqa: ANN202
    """A few threads for YouTube Music lookups that may outlive the request
    that started them: what they find is kept for the versions list."""

    global _pool
    if _pool is None:
        import concurrent.futures as _cf

        _pool = _cf.ThreadPoolExecutor(max_workers=4, thread_name_prefix='lyrics-ytm')
    return _pool


def _fetch_both(song: dict[str, Any], video_id: str) -> Optional[Lyrics]:
    """LRCLIB and YouTube Music at once; which is shown is the module's rule
    (see the top of this file)."""

    f_yt = _background().submit(_fetch_ytm, video_id)
    try:
        lr, strong = _fetch_lrclib_ranked(song)
    except Exception as exc:
        logger.warning('lyrics provider lrclib error: {}', exc.__class__.__name__)
        _mark_trouble()
        lr, strong = None, False
    try:
        yt = f_yt.result(timeout=12)
    except Exception:
        yt = None
    return choose(lr, strong, yt, int(song.get('duration') or 0))


# Timing that ends this much after the song does is for another recording
# of it (a longer cut, a live one).
_PAST_END = 12.0


def fits(synced: Optional[str], duration: int) -> bool:
    """Timed lyrics that could be for a song *duration* seconds long: a few
    timed lines, the last of them sung before the song is over."""

    stamps = [_seconds(m) for m in _STAMP.finditer(synced or '')]
    if len(stamps) < 3:
        return False
    return not duration or max(stamps) <= duration + _PAST_END


def choose(lr: Optional[Lyrics], strong: bool, yt: Optional[Lyrics], duration: int = 0) -> Optional[Lyrics]:
    """Which of LRCLIB's and YouTube Music's lyrics to show (the rule at the
    top of this file). *strong*: LRCLIB's are clearly this recording."""

    if yt and yt.synced and fits(yt.synced, duration):
        return yt
    if lr and lr.synced and (strong or fits(lr.synced, duration)):
        return lr
    if yt and yt.synced:
        # Timed, if a little long: still better than words alone.
        return yt
    if lr and lr.synced:
        return lr
    if yt and yt.plain:
        return yt
    return lr


# ---------------------------------------------------------------------------
# With more sources (lyrics_more.py): YouTube Music by the video id, LRCLIB
# and lrc.red at once; KuGou when nothing word-timed was found (asked the
# moment lrc.red has said it has none: its three requests take a while), and
# QQ Music when nothing passed the checks or word timing needs a second
# source. Which is shown: lyrics_checks.py.
# ---------------------------------------------------------------------------

# How long, from the start of a lookup, it waits for KuGou and for QQ Music.
# Lyrics are kept once found, so this is paid once per song at most, and the
# player asks for the next song's lyrics before it plays.
_KUGOU_BY = 2.2
_QQ_BY = 4.0
# One asked late (after the first look) gets at least this long of its own.
_OWN = 2.2
# How long lrc.red is given to say whether it has word timing before KuGou
# is asked anyway.
_LRCRED_FIRST = 2.5

_more_pool_ = None
# Every source's lyrics from the last lookups, to offer as versions.
_more_found: "_OrderedDict[str, list[Lyrics]]" = _OrderedDict()


def _more_pool():  # noqa: ANN202
    global _more_pool_
    if _more_pool_ is None:
        import concurrent.futures as _cf

        _more_pool_ = _cf.ThreadPoolExecutor(max_workers=12, thread_name_prefix='lyrics-more')
    return _more_pool_


def _ask_more(name: str, song: dict[str, Any]) -> tuple[Any, bool]:
    """One extra source's lyrics, and whether it could not be reached. A
    failure in one never sinks the lookup."""

    from . import lyrics_more

    try:
        return lyrics_more.PROVIDERS[name](song), False
    except lyrics_more.Trouble as exc:
        logger.debug('lyrics source {} not reached: {}', name, exc)
        return None, True
    except Exception as exc:  # noqa: BLE001
        logger.info('lyrics source {} failed: {}: {}', name, exc.__class__.__name__, str(exc)[:160])
        return None, False


def _lrclib_safe(song: dict[str, Any]) -> tuple[Optional[Lyrics], bool]:
    try:
        return _fetch_lrclib_ranked(song)
    except Exception as exc:  # noqa: BLE001
        logger.warning('lyrics provider lrclib error: {}', exc.__class__.__name__)
        _mark_trouble()
        return None, False


def _by(future: Any, deadline: float) -> Any:
    """The future's result if it is ready by *deadline* (monotonic), else
    None; it carries on regardless."""

    import concurrent.futures as _cf
    import time as _time

    try:
        return future.result(timeout=max(0.0, deadline - _time.monotonic()))
    except _cf.TimeoutError:
        return None
    except Exception:  # noqa: BLE001
        return None


def _is_video(song: dict[str, Any], video_id: str) -> bool:
    """A music video, whose timing is its own: as YouTube Music says, or,
    when it did not say, a video with no album."""

    if not video_id:
        return False
    from . import lyrics_ytm

    kind = lyrics_ytm.video_type(video_id)
    if kind:
        return kind in ('MUSIC_VIDEO_TYPE_OMV', 'MUSIC_VIDEO_TYPE_UGC', 'MUSIC_VIDEO_TYPE_OFFICIAL_SOURCE_MUSIC')
    return not str(song.get('album_name') or '').strip()


def _candidates(song: dict[str, Any], yt: Optional[Lyrics], lr: Optional[Lyrics], strong: bool, found: list[Any]) -> list[Any]:
    from .lyrics_checks import Candidate
    from .lyrics_more import CREDITS

    try:
        duration = float(song.get('duration') or 0)
    except (TypeError, ValueError):
        duration = 0.0
    out = []
    if yt is not None and yt.has_any():
        out.append(Candidate(
            'ytm', yt.synced, yt.plain, length=duration, exact=True, credit=str((yt.about or {}).get('credit') or ''),
        ))
    if lr is not None and lr.has_any():
        about = lr.about or {}
        out.append(Candidate(
            'lrclib', lr.synced, lr.plain, length=float(about.get('length') or 0), title=str(about.get('title') or ''),
            exact=bool(strong),
        ))
    for f in found:
        if f is not None and (f.synced or f.plain):
            out.append(Candidate(f.source, f.synced, f.plain, length=f.length, title=f.title, credit=CREDITS[f.source][0]))
    return out


def _lyrics_of(c: Any) -> Optional[Lyrics]:
    """A checked candidate as the lyrics shown: line by line when its word
    timing was not to be trusted."""

    if c is None:
        return None
    synced = c.shown() if c.timed else None
    plain = (c.plain or '').strip() or ('\n'.join(line['text'] for line in c.lines) if c.lines else '') or None
    if not synced and not plain:
        return None
    return Lyrics(plain=plain, synced=synced, about={'source': c.source, 'credit': c.credit})


def _fetch_more(song: dict[str, Any], video_id: str, extras: tuple[str, ...]) -> Optional[Lyrics]:
    import time as _time

    from . import lyrics_checks

    started = _time.monotonic()
    pool = _more_pool()
    f_yt = _background().submit(_fetch_ytm, video_id) if video_id else None
    f_lr = pool.submit(_lrclib_safe, song)
    asked: dict[str, Any] = {}

    def ask(name: str) -> None:
        if name in extras and name not in asked:
            asked[name] = pool.submit(_ask_more, name, song)

    ask('lrcred')
    # KuGou is wanted when nothing word-timed was found, and lrc.red is where
    # word timing comes from first: once it has none (or is slow to say),
    # KuGou is asked at once.
    if 'lrcred' in asked:
        early = (_by(asked['lrcred'], started + _LRCRED_FIRST) or (None, False))[0]
        try:
            duration = float(song.get('duration') or 0)
        except (TypeError, ValueError):
            duration = 0.0
        if not (early and early.words and (not duration or abs(early.length - duration) <= lyrics_checks.LENGTH_SLACK)):
            ask('kugou')
    else:
        ask('kugou')

    lr, strong = _by(f_lr, started + 25.0) or (None, False)
    yt = _by(f_yt, started + 12.0) if f_yt is not None else None
    if 'lrcred' in asked:
        _by(asked['lrcred'], started + 12.0)

    def found_now() -> list[Any]:
        out = []
        for f in asked.values():
            if f.done():
                got = _by(f, 0)
                if got is not None and got[0] is not None:
                    out.append(got[0])
        return out

    video = _is_video(song, video_id)
    verdict = lyrics_checks.judge(_candidates(song, yt, lr, strong, found_now()), song, video)
    if verdict.wants_words and 'kugou' in extras:
        ask('kugou')
        _by(asked['kugou'], max(started + _KUGOU_BY, _time.monotonic() + _OWN))
        verdict = lyrics_checks.judge(_candidates(song, yt, lr, strong, found_now()), song, video)
    if verdict.wants_check and 'qq' in extras:
        ask('qq')
        _by(asked['qq'], max(started + _QQ_BY, _time.monotonic() + _OWN))
        verdict = lyrics_checks.judge(_candidates(song, yt, lr, strong, found_now()), song, video)

    result = _lyrics_of(verdict.chosen)
    key = _cache_key(song) + _extras_tag()
    _keep_found(key, verdict, result)
    logger.debug(
        'lyrics of {!r}: {} in {:.0f} ms ({})',
        song.get('name'),
        (result.about or {}).get('source') if result else None,
        (_time.monotonic() - started) * 1000,
        ', '.join(
            f"{c['source']}{'*' if c['chosen'] else ''}:{'+'.join(c['flags']) or 'ok'}{'/w' if c['words_ok'] else ''}"
            for c in verdict.report()
        ),
    )

    late = [f for f in asked.values() if not f.done()]
    if late:
        # A source that answered after the wait may still make the lyrics
        # better: checked again, and kept if so. Meanwhile the song is
        # "improving", and the page asks again a moment later (improving()).
        _improving.add(key)

        def better(_done: Any) -> None:
            if any(not f.done() for f in late):
                return
            _improving.discard(key)
            try:
                again = lyrics_checks.judge(_candidates(song, yt, lr, strong, found_now()), song, video)
                now = _lyrics_of(again.chosen)
                if now is None:
                    return
                # Better is word timing where there was none, or any lyrics
                # where there were none.
                if result is not None and (
                    now.synced == result.synced or not (again.chosen is not None and again.chosen.words_ok)
                ):
                    return
                with _lyrics_cache_lock:
                    if key not in _lyrics_cache or _lyrics_cache[key] is not result:
                        return
                    _lyrics_cache[key] = now
                _keep_found(key, again, now)
                _persist_cache()
            except Exception:  # noqa: BLE001
                logger.opt(exception=True).debug('a late lyrics source was not used')

        for f in late:
            f.add_done_callback(better)

    if result is None:
        unreachable = any(f.done() and (_by(f, 0) or (None, False))[1] for f in asked.values())
        if unreachable:
            _mark_trouble()
    return result


# The songs whose lyrics a slower source may still make better (word timing
# where there was none): the page shows what it has and asks again shortly.
_improving: set[str] = set()


def improving(song: dict[str, Any]) -> bool:
    """Whether a slower source is still out for *song*'s lyrics."""

    return (_cache_key(song) + _extras_tag()) in _improving


def _keep_found(key: str, verdict: Any, shown: Optional[Lyrics]) -> None:
    """Every source's lyrics of the song that are its own, for the versions
    list: line by line where their word timing was not to be trusted."""

    kept = []
    for c in verdict.candidates:
        if not c.timed or 'other_song' in c.flags or c.flags & {'length', 'kind'}:
            continue
        found = _lyrics_of(c)
        if found is not None and (shown is None or found.synced != shown.synced):
            kept.append(found)
    with _lyrics_cache_lock:
        _more_found[key] = kept
        _more_found.move_to_end(key)
        while len(_more_found) > 64:
            _more_found.popitem(last=False)


# LRCLIB said "too many requests": it is not asked again before this
# (monotonic time), for as long as its Retry-After asked.
_lrclib_quiet_until = 0.0


def _get_json(url: str, params: dict[str, Any]) -> Optional[Any]:
    """Single pooled GET returning parsed JSON, or ``None`` on any failure."""

    return _get_json_said(url, params)[0]


def _get_json_said(url: str, params: dict[str, Any]) -> tuple[Optional[Any], bool]:
    """As _get_json, and whether the source could not be reached (as
    opposed to answering that it has nothing)."""

    global _lrclib_quiet_until
    import time as _time

    lrclib = url.startswith(LRCLIB_BASE)
    if lrclib and _time.monotonic() < _lrclib_quiet_until:
        _mark_trouble()
        return None, True
    try:
        resp = _session.get(url, params=params, timeout=_TIMEOUT)
    except requests.RequestException as exc:
        logger.debug('lyrics GET {} failed: {}', url, exc.__class__.__name__)
        _mark_trouble()
        return None, True
    if resp.status_code != 200:
        if resp.status_code == 429 and lrclib:
            from .lyrics_more import retry_after

            wait = retry_after((getattr(resp, 'headers', None) or {}).get('Retry-After'), default=30.0)
            _lrclib_quiet_until = _time.monotonic() + wait
            logger.info('LRCLIB asked for quiet: {:.0f} s', wait)
        if resp.status_code == 429 or resp.status_code >= 500:
            _mark_trouble()
            return None, True
        return None, False
    try:
        return resp.json(), False
    except ValueError:
        return None, False


def _lyrics_from_row(row: dict[str, Any]) -> Optional[Lyrics]:
    plain = (row.get('plainLyrics') or '').strip() or None
    synced = (row.get('syncedLyrics') or '').strip() or None
    if not plain and not synced:
        return None
    return Lyrics(plain=plain, synced=synced)


def _fetch_lrclib(song: dict[str, Any]) -> Optional[Lyrics]:
    """lrclib lookup: exact ``/get`` and scored fuzzy ``/search`` run **in
    parallel**, then the best result is chosen: halving worst-case latency."""

    return _fetch_lrclib_ranked(song)[0]


# A search hit this close is the recording itself: the same title, without
# a different kind of take, within three seconds of its length.
STRONG_SCORE = 3.0


def _fetch_lrclib_ranked(song: dict[str, Any]) -> tuple[Optional[Lyrics], bool]:
    """LRCLIB's best lyrics for *song*, and whether they are clearly for this
    recording (its exact match, or a close search hit) when timed.

    Its exact ``/get`` first, and its search only when that has no timed
    lyrics: the exact match alone was timed for 45 of 47 songs measured, so
    the five or six searches that went with every lookup were waste, and
    LRCLIB is rate-limited."""

    artists = song.get('artists') or []
    title = (song.get('name') or '').strip()
    if not title or not artists:
        return None, False
    artist = artists[0]
    duration = int(song.get('duration') or 0)
    album = (song.get('album_name') or '').strip()

    get_params: dict[str, Any] = {'track_name': title, 'artist_name': artist}
    if album:
        get_params['album_name'] = album
    if duration:
        get_params['duration'] = duration

    # A synced /get hit is the most authoritative there is.
    data, unreachable = _get_json_said(f'{LRCLIB_BASE}/get', get_params)
    if isinstance(data, dict) and (data.get('syncedLyrics') or '').strip():
        hit = _lyrics_from_row(data)
        if hit:
            return _of_row(hit, data), True
    if unreachable:
        # Down, slow or asking for quiet: its search would be no better.
        return None, False
    # Else the scored search, which may find a timed upload /get missed.
    row, score = _lrclib_best(title, artist, duration, album)
    scored = _of_row(_lyrics_from_row(row), row) if row else None
    if scored is not None and scored.synced:
        return scored, score <= STRONG_SCORE
    # Fall back to any plain lyrics.
    if isinstance(data, dict):
        hit = _lyrics_from_row(data)
        if hit:
            return _of_row(hit, data), False
    return scored, False


def _of_row(found: Optional[Lyrics], row: dict[str, Any]) -> Optional[Lyrics]:
    """LRCLIB's lyrics, saying how long the recording they were timed to is
    and what it is called (for the checks in lyrics_checks.py)."""

    if found is None:
        return None
    try:
        length = float(row.get('duration') or 0)
    except (TypeError, ValueError):
        length = 0.0
    found.about = {'source': 'lrclib', 'length': length, 'title': str(row.get('trackName') or '')}
    return found


def _norm(text: str) -> str:
    # Letters in any script. The a-to-z version reduced a Japanese or Russian
    # title to nothing, so no search result could ever match one.
    from .library import fold  # noqa: PLC0415

    return fold(text)


# Canonicalize common spelling/typo variants so titles like "Never To Late"
# and "Never Too Late" compare equal.
_TITLE_SYNONYMS = {
    'too': 'to',
    'and': 'n',
    '&': 'n',
    'ur': 'your',
    'u': 'you',
    'cant': 'cant',
    'wont': 'wont',
}


def _canon_title(text: str) -> str:
    words = _norm(text).split()
    out = [_TITLE_SYNONYMS.get(w, w) for w in words]
    return ' '.join(out)


def _title_similarity(a: str, b: str) -> float:
    """Token-overlap ratio (0..1) of two canonicalized titles."""

    ta = set(_canon_title(a).split())
    tb = set(_canon_title(b).split())
    if not ta or not tb:
        return 0.0
    inter = len(ta & tb)
    return inter / max(len(ta), len(tb))


def _alt_title(title: str) -> str:
    """A common-typo-corrected variant to widen the lrclib search.

    Most usefully fixes the frequent "to" → "too" miswrite (e.g. a downloaded
    file titled "Never To Late" should also search for "Never Too Late").
    """

    words = title.split()
    out = []
    for w in words:
        lw = w.lower().strip('.,!?')
        if lw == 'to':
            out.append('Too')
        elif lw == 'u':
            out.append('You')
        elif lw == 'ur':
            out.append('Your')
        else:
            out.append(w)
    return ' '.join(out)


# What a title says about *which* recording it is. A remix, a live take or a
# sped-up upload has the same words at other times, so one is only a good
# match for the same kind of recording.
_VERSION_TAGS = {
    'remix': ('remix', 'rmx', 'mix'),
    'live': ('live', 'concert', 'session', 'sessions'),
    'acoustic': ('acoustic', 'unplugged', 'stripped'),
    'instrumental': ('instrumental', 'karaoke', 'backing track'),
    'fast': ('sped up', 'speed up', 'nightcore', 'fast'),
    'slow': ('slowed', 'reverb', 'chopped'),
    'extended': ('extended', 'long version'),
    'cover': ('cover', 'tribute'),
    'demo': ('demo',),
}
# Asides that name nobody new and change nothing about the words.
_ASIDE = _re.compile(
    r'\s*[\(\[](?:feat\.?|ft\.?|featuring|with|prod\.?|from|official|audio|lyrics?|lyric video|'
    r'video|visuali[sz]er|remaster(?:ed)?(?: \d{4})?|\d{4} remaster(?:ed)?|explicit|clean|'
    r'radio edit|single version|album version|original mix|mono|stereo)[^\)\]]*[\)\]]',
    _re.I,
)
_TRAILING_FEAT = _re.compile(r'\s+(?:feat\.?|ft\.?|featuring)\s+.*$', _re.I)
_DASH_ASIDE = _re.compile(
    r'\s+-\s+(?:remaster(?:ed)?(?: \d{4})?|\d{4} remaster(?:ed)?|radio edit|single version|'
    r'album version|original mix|mono|stereo|explicit|clean)\s*$',
    _re.I,
)


def _base_title(text: str) -> str:
    """The title without who it features or how it was mastered."""

    t = str(text or '')
    for _ in range(3):
        t2 = _DASH_ASIDE.sub('', _ASIDE.sub('', _TRAILING_FEAT.sub('', t)))
        if t2 == t:
            break
        t = t2
    return t.strip() or str(text or '').strip()


def _tags(text: str) -> set[str]:
    folded = ' ' + _norm(text) + ' '
    found = set()
    for tag, words in _VERSION_TAGS.items():
        if any(f' {w} ' in folded for w in words):
            found.add(tag)
    return found


_STAMP = _re.compile(r'\[(\d+):(\d+(?:\.\d+)?)\]')


def _synced_shape(synced: str) -> tuple[int, float, bool, int]:
    """(lines, last time, timed word by word, times that go backwards)."""

    times = [int(m.group(1)) * 60 + float(m.group(2)) for m in _STAMP.finditer(synced or '')]
    back = sum(1 for a, b in zip(times, times[1:]) if b + 0.05 < a)
    return len(times), (max(times) if times else 0.0), '<' in (synced or '') and bool(
        _re.search(r'<\d+:\d+(?:\.\d+)?>', synced or '')
    ), back


def _artist_matches(query_artist: str, row_artist: str) -> bool:
    """True if the queried artist appears in the row's artist field.

    Handles collaborations like "Marioo/Bien" or "Bien & Marioo" by checking
    token containment in both directions.
    """

    qa = _norm(query_artist)
    ra = _norm(row_artist)
    if not qa or not ra:
        return False
    if qa == ra:
        return True
    # token sets: every word of the (shorter) primary artist should appear.
    q_tokens = set(qa.split())
    r_tokens = set(ra.split())
    if q_tokens and q_tokens.issubset(r_tokens):
        return True
    if r_tokens and r_tokens.issubset(q_tokens):
        return True
    return False


def _score_row(
    row: dict[str, Any],
    want_title: str,
    want_artist: str,
    want_duration: int,
    want_album: str = '',
) -> float:
    """Lower is better. ``inf`` means reject (wrong artist or title).

    What counts, most first: lyrics timed at all; the same kind of recording
    (a remix or a live take has the words at other times); the same length;
    timing that fits inside the song; the same title once who it features
    is set aside; word-by-word timing; the same album.
    """

    row_title = row.get('trackName') or ''
    rt = _norm(row_title)
    ra = row.get('artistName') or ''
    if not rt:
        return float('inf')
    wt = _norm(want_title)
    # Title match: exact, containment, OR fuzzy (handles "to"/"too" typos,
    # "&"/"and", punctuation). Accept when token-overlap is strong. Compared
    # without "(feat. ...)" too: "Girl Next Door (feat. Tiwa Savage)" is
    # "Girl Next Door".
    wb, rb = _norm(_base_title(want_title)), _norm(_base_title(row_title))
    sim = max(_title_similarity(want_title, row_title), _title_similarity(wb, rb))
    title_ok = rt == wt or wb == rb or wt in rt or rt in wt or sim >= 0.7
    if not title_ok:
        return float('inf')
    # Artist must match: this is what stops "different song, same title".
    if not _artist_matches(want_artist, ra):
        return float('inf')

    score = 0.0
    if rt != wt and wb != rb:
        score += 5 * (1.0 - sim)  # smaller penalty the closer the titles are
    # A different kind of recording: a remix found for the original is
    # worse than one for which the song is the remix.
    want_tags, row_tags = _tags(want_title), _tags(row_title)
    score += 30 * len(row_tags - want_tags) + 15 * len(want_tags - row_tags)
    # Duration proximity (the strongest version discriminator), and more so
    # past ten seconds, where it is another cut of the song.
    rd = row.get('duration') or 0
    if want_duration and rd:
        diff = abs(float(rd) - float(want_duration))
        score += diff + (20 if diff > 10 else 0)
    synced = (row.get('syncedLyrics') or '').strip()
    if not synced:
        # Strongly prefer rows that actually have synced lyrics.
        score += 1000
    else:
        lines, last, words, back = _synced_shape(synced)
        if want_duration and last > float(want_duration) + 8:
            score += 60  # its words go on after the song has ended
        if lines < 3:
            score += 15
        score += 2 * back
        if words:
            score -= 2
    if want_album and _norm(row.get('albumName')) == _norm(want_album):
        score -= 1.5
    return score


def _gather_candidates(title: str, artist: str) -> list[dict[str, Any]]:
    """Collect lrclib search candidates from several query variants: run in
    **parallel** so the total latency is one round-trip, not the sum of all."""

    import concurrent.futures as _cf

    primary = artist.split(',')[0].split('&')[0].split('/')[0].strip()
    # Build a typo-tolerant title variant ("never to late" -> "never too late").
    alt_title = _alt_title(title)
    queries: list[dict[str, Any]] = [
        {'track_name': title, 'artist_name': artist},
        {'q': f'{title} {primary or artist}'},
        # Search by artist alone: returns their whole catalogue, surfacing the
        # correctly-spelled / synced upload even when our title has a typo.
        {'artist_name': primary or artist},
        {'q': title},
    ]
    if alt_title and alt_title != title:
        queries.insert(1, {'track_name': alt_title, 'artist_name': artist})
    if primary and primary.casefold() != artist.casefold():
        queries.insert(1, {'track_name': title, 'artist_name': primary})

    candidates: list[dict[str, Any]] = []
    seen_ids: set[Any] = set()
    with _cf.ThreadPoolExecutor(max_workers=len(queries)) as ex:
        results = list(
            ex.map(
                lambda p: _get_json(f'{LRCLIB_BASE}/search', p), queries
            )
        )
    for rows in results:
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict):
                continue
            rid = row.get('id') or (
                row.get('trackName'),
                row.get('artistName'),
                row.get('duration'),
            )
            if rid in seen_ids:
                continue
            seen_ids.add(rid)
            candidates.append(row)
    return candidates


def _fetch_lrclib_search(
    title: str, artist: str, duration: int = 0, album: str = ''
) -> Optional[Lyrics]:
    row, _score = _lrclib_best(title, artist, duration, album)
    return _lyrics_from_row(row) if row else None


def _lrclib_best(
    title: str, artist: str, duration: int = 0, album: str = ''
) -> tuple[Optional[dict[str, Any]], float]:
    """LRCLIB's best search row for the song, and its score (lower is
    closer; see _score_row)."""

    candidates = _gather_candidates(title, artist)
    if not candidates:
        return None, float('inf')

    scored = []
    for row in candidates:
        s = _score_row(row, title, artist, duration, album)
        if s != float('inf'):
            scored.append((s, row))
    if not scored:
        logger.debug(
            'lrclib: no acceptable match for {!r} by {!r} among {} candidates',
            title,
            artist,
            len(candidates),
        )
        return None, float('inf')
    scored.sort(key=lambda x: x[0])
    best = scored[0][1]
    logger.debug(
        'lrclib match: {!r} by {!r} (dur {}, {}) for query {!r}/{!r} dur {}',
        best.get('trackName'),
        best.get('artistName'),
        best.get('duration'),
        'synced' if (best.get('syncedLyrics') or '').strip() else 'plain',
        title,
        artist,
        duration,
    )
    return best, scored[0][0]


# ---------------------------------------------------------------------------
# Searching by hand: the lyrics search (routes/lyrics.py). Every candidate a
# source has for what was typed, the words and timing included, so they can be
# read before one is picked; one source per call, so the window can show each
# as it comes.
# ---------------------------------------------------------------------------

SEARCH_LIMIT = 10

# A recording this many seconds longer or shorter than the song is another
# cut of it (a radio edit, a live take): its timing would not line up.
_SAME_CUT = 15


def _same_cut(want_title: str, title: str, length: Any, synced: Optional[str], duration: int) -> bool:
    """Lyrics that could be for the very recording asked about: no remix or
    live take of an original, about its length when both are known, and any
    timing sung before it ends."""

    if _tags(title) - _tags(want_title):
        return False
    if not duration:
        return True
    try:
        length = float(length or 0)
    except (TypeError, ValueError):
        length = 0.0
    if length and abs(length - duration) > _SAME_CUT:
        return False
    stamps = [_seconds(m) for m in _STAMP.finditer(synced or '')]
    return not stamps or max(stamps) <= duration + _PAST_END


def match_score(
    title: str,
    artist: str,
    length: float,
    synced: Optional[str],
    want_title: str,
    want_artist: str,
    want_duration: int,
    this: bool = False,
    album: str = '',
    want_album: str = '',
) -> int:
    """How sure it is that these are the lyrics of the recording asked
    about, 0 to 100, on one scale for every source, so that results from
    all of them are ranked together.

    The recording itself is as sure as it gets. Otherwise, in the order they
    weigh: the title (with who it features set aside), the artist, the same
    kind of recording (a live take or a remix of an original is another
    song's timing), the length, then timing that is whole and inside the
    song, and the album.
    """

    if this:
        score = 70.0
    else:
        sim = max(_title_similarity(want_title, title), _title_similarity(_base_title(want_title), _base_title(title)))
        score = 35.0 * sim
        if want_artist:
            if _artist_matches(want_artist, artist):
                score += 25
            else:
                wa, ra = set(_norm(want_artist).split()), set(_norm(artist).split())
                score += 12.0 * (len(wa & ra) / len(wa)) if wa else 0
        else:
            score += 10
        if _tags(title) - _tags(want_title):
            score -= 30
        elif _tags(want_title) - _tags(title):
            score -= 12
    if want_duration and length:
        off = abs(float(length) - float(want_duration))
        score += 15 * max(0.0, 1 - max(0.0, off - 2) / 13)
    elif not this:
        score += 7
    stamps = [_seconds(m) for m in _STAMP.finditer(synced or '')]
    if stamps:
        score += 12
        lines, last, words, back = _synced_shape(synced or '')
        if words:
            score += 3
        if lines < 3:
            score -= 10
        score -= min(10, 2 * back)
        if want_duration and last > want_duration + _PAST_END:
            score -= 25
    if album and want_album and _norm(album) == _norm(want_album):
        score += 2
    return int(max(0, min(100, round(score))))


def _result(
    source: str,
    rid: str,
    title: str,
    artist: str,
    album: str,
    duration: Any,
    synced: Optional[str],
    plain: Optional[str],
    want_duration: int = 0,
    credit: str = '',
    this: bool = False,
    want_title: str = '',
    want_artist: str = '',
    want_album: str = '',
) -> Optional[dict[str, Any]]:
    lines = parse_lrc(synced)
    words_only = (plain or '').strip() or '\n'.join(l['text'] for l in lines if l['text'])
    if not lines and not words_only:
        return None
    try:
        length = round(float(duration or 0))
    except (TypeError, ValueError):
        length = 0
    _lines, _last, words, _back = _synced_shape(synced or '') if lines else (0, 0.0, False, 0)
    return {
        'id': f'{source}:{rid}',
        'source': source,
        'credit': credit,
        'title': title,
        'artist': artist,
        'album': album,
        'duration': length or None,
        'diff': length - want_duration if length and want_duration else None,
        'synced': lines,
        'plain': words_only or None,
        'words': bool(words),
        'lines': len([l for l in lines if l['text']]) or len(words_only.splitlines()),
        # The recording playing itself, as opposed to one found by its name.
        'this': this,
        'match': match_score(
            title, artist, length, synced, want_title or title, want_artist, want_duration,
            this=this, album=album, want_album=want_album,
        ),
    }


def search_lrclib(title: str, artist: str, duration: int = 0, album: str = '') -> list[dict[str, Any]]:
    """LRCLIB's candidates for a typed title and artist: only the ones the
    automatic lookup accepts for this song, of its length and kind, closest
    first. Others of the same title (a cover, an artist named another way)
    only when nothing of the song itself is there."""

    title, artist = (title or '').strip(), (artist or '').strip()
    if not title:
        return []
    rows = _gather_candidates(title, artist) if artist else (_get_json(f'{LRCLIB_BASE}/search', {'q': title}) or [])
    accepted: list[tuple[float, dict[str, Any]]] = []
    others: list[tuple[float, dict[str, Any]]] = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict) or not ((row.get('syncedLyrics') or '').strip() or (row.get('plainLyrics') or '').strip()):
            continue
        score = _score_row(row, title, artist, duration, album) if artist else float('inf')
        if score != float('inf'):
            accepted.append((score, row))
            continue
        sim = _title_similarity(_base_title(title), _base_title(row.get('trackName') or ''))
        if sim >= 0.6:
            others.append((-sim, row))
    accepted.sort(key=lambda x: x[0])
    others.sort(key=lambda x: x[0])
    right = [
        (score, row) for score, row in accepted
        if _same_cut(title, row.get('trackName') or '', row.get('duration'), row.get('syncedLyrics'), duration)
    ]
    picked = [row for _s, row in right][:SEARCH_LIMIT]
    if not picked:
        # Nothing of this very recording: what is closest to it, then.
        picked = [row for _s, row in accepted][:SEARCH_LIMIT]
    if not picked:
        picked = [row for near, row in others if -near >= 0.85][:4]
    out = []
    seen: set[str] = set()
    for row in picked:
        text = (row.get('syncedLyrics') or row.get('plainLyrics') or '').strip()
        if text in seen:
            continue
        seen.add(text)
        found = _result(
            'lrclib', str(row.get('id') or ''), row.get('trackName') or '', row.get('artistName') or '',
            row.get('albumName') or '', row.get('duration'), row.get('syncedLyrics'), row.get('plainLyrics'),
            want_duration=duration, want_title=title, want_artist=artist, want_album=album,
        )
        if found:
            out.append(found)
    return out


def search_ytm(title: str, artist: str, video_id: str = '', duration: int = 0) -> list[dict[str, Any]]:
    """YouTube Music's lyrics for the recording playing (when its video id
    is given) and for the songs a search for the typed title and artist
    finds."""

    from . import lyrics_ytm

    asked: list[tuple[str, Optional[dict[str, Any]]]] = []
    if lyrics_ytm.is_video_id(video_id):
        asked.append((video_id, None))
    try:
        for song in lyrics_ytm.search_songs(title, artist, 3):
            # YouTube Music's search fills its list with whatever is near:
            # only songs of the title asked for are worth reading.
            near = _title_similarity(_base_title(title), _base_title(song['title']))
            if near < 0.6 and _norm(_base_title(title)) not in _norm(song['title']):
                continue
            # By the artist asked for, and this recording's length and kind:
            # a cover, a live take or a longer cut has its words at other times.
            if artist and song.get('artist') and not _artist_matches(artist, song['artist']):
                continue
            if not _same_cut(title, song['title'], song.get('duration'), None, duration):
                continue
            if song['video_id'] not in {vid for vid, _info in asked}:
                asked.append((song['video_id'], song))
    except Exception as exc:
        logger.debug('YouTube Music song search for lyrics failed: {}', exc.__class__.__name__)
    futures = [(vid, info, _background().submit(_fetch_ytm, vid)) for vid, info in asked]
    out = []
    seen: set[str] = set()
    for vid, info, future in futures:
        try:
            found = future.result(timeout=12)
        except Exception:
            found = None
        if not found or (found.synced or found.plain or '') in seen:
            continue
        if vid != video_id and found.synced and not _same_cut(title, title, 0, found.synced, duration):
            continue
        seen.add(found.synced or found.plain or '')
        info = info or {'title': title, 'artist': artist, 'album': '', 'duration': duration}
        result = _result(
            YTM, vid, info['title'], info['artist'], info.get('album') or '', info.get('duration'),
            found.synced, found.plain, want_duration=duration,
            credit=(found.about or {}).get('credit', ''), this=vid == video_id,
            want_title=title, want_artist=artist,
        )
        if result:
            out.append(result)
    return out


def fetch_by_id(result_id: str) -> Optional[Lyrics]:
    """The lyrics of one search result, asked for again by its id
    (``lrclib:123`` or ``ytm:<video id>``)."""

    from . import lyrics_ytm

    source, _sep, rid = str(result_id or '').partition(':')
    if source == 'lrclib' and rid.isdigit():
        row = _get_json(f'{LRCLIB_BASE}/get/{rid}', {})
        found = _lyrics_from_row(row) if isinstance(row, dict) else None
        if found:
            found.about = {'source': 'lrclib'}
        return found
    if source == YTM and lyrics_ytm.is_video_id(rid):
        return _fetch_ytm(rid)
    return None


_PROVIDER_FNS: dict[str, Callable[[dict[str, Any]], Optional[Lyrics]]] = {
    'lrclib': _fetch_lrclib,
}


def fetch_all_versions(song: dict[str, Any]) -> list[Lyrics]:
    """Return every distinct **synced** lyric version for *song*, best first.

    lrclib often has several synced uploads of the same track with slightly
    different line timings. We return them all (de-duplicated by content) so
    the UI can let the user cycle to whichever syncs best.
    """

    artists = song.get('artists') or []
    title = (song.get('name') or '').strip()
    if not title or not artists:
        return []
    artist = artists[0]
    duration = int(song.get('duration') or 0)
    album = (song.get('album_name') or '').strip()
    versions = _lrclib_versions(title, artist, duration, album)
    video_id = _video_id(song)
    extras = extra_sources()
    if not video_id and not extras:
        return versions
    # With YouTube Music or more sources asked as well: what is shown is the
    # first version, YouTube Music's comes right after LRCLIB's best
    # otherwise, and then the other sources' (lyrics_more.py).
    shown = fetch(song, ['lrclib'])
    if video_id:
        yt = _fetch_ytm(video_id)
        if yt and yt.synced and all(v.synced != yt.synced for v in versions):
            versions.insert(1 if versions else 0, _as_version(yt, duration))
    if extras:
        from .lyrics_more import SOURCES

        with _lyrics_cache_lock:
            found = list(_more_found.get(_cache_key(song) + _extras_tag()) or [])
        at = min(2, len(versions))
        for extra in found:
            if (extra.about or {}).get('source') in SOURCES and extra.synced and all(v.synced != extra.synced for v in versions):
                versions.insert(at, _as_version(extra, duration))
                at += 1
    if shown is not None and shown.synced:
        at = next((i for i, v in enumerate(versions) if v.synced == shown.synced), -1)
        version = versions.pop(at) if at >= 0 else _as_version(shown, duration)
        versions.insert(0, version)
    return versions[:7]


def _as_version(found: Lyrics, duration: int) -> Lyrics:
    lines, _last, words, _back = _synced_shape(found.synced or '')
    about = found.about or {}
    return Lyrics(
        plain=found.plain,
        synced=found.synced,
        about={
            'words': words,
            'lines': lines,
            'length': None,
            'diff': None,
            'source': about.get('source') or 'lrclib',
            'credit': about.get('credit', ''),
        },
    )


def _lrclib_versions(title: str, artist: str, duration: int, album: str) -> list[Lyrics]:
    candidates = _gather_candidates(title, artist)
    scored: list[tuple[float, dict[str, Any]]] = []
    for row in candidates:
        if not (row.get('syncedLyrics') or '').strip():
            continue
        s = _score_row(row, title, artist, duration, album)
        if s != float('inf'):
            scored.append((s, row))
    scored.sort(key=lambda x: x[0])

    versions: list[Lyrics] = []
    seen_text: set[str] = set()
    for _s, row in scored:
        synced = (row.get('syncedLyrics') or '').strip()
        # De-dupe only EXACT duplicates (same timestamps + text). Versions that
        # share words but differ in timing are kept: that's the whole point of
        # the version switcher (small per-line second differences).
        sig = synced
        if sig in seen_text:
            continue
        seen_text.add(sig)
        lines, _last, words, _back = _synced_shape(synced)
        length = row.get('duration') or 0
        versions.append(
            Lyrics(
                plain=(row.get('plainLyrics') or '').strip() or None,
                synced=synced,
                about={
                    'words': words,
                    'lines': lines,
                    'length': round(float(length)) if length else None,
                    'diff': round(float(length) - duration) if length and duration else None,
                    'source': 'lrclib',
                },
            )
        )
        if len(versions) >= 6:  # cap. Nobody needs more than a handful
            break
    return versions


# ---------------------------------------------------------------------------
# Structured helpers used by the live lyrics API + the player UI.
# ---------------------------------------------------------------------------

_LRC_LINE = _re.compile(r'\[(\d+):(\d+(?:\.\d+)?)\]')
# Word times from "enhanced" LRC (<00:12.34>), the time each word is sung.
_LRC_WORD = _re.compile(r'<(\d+):(\d+(?:\.\d+)?)>')


def _seconds(m) -> float:
    return int(m.group(1)) * 60 + float(m.group(2))


def _words(body: str, start: float) -> tuple[str, list[dict[str, Any]], Optional[float]]:
    """The words of an enhanced line, each with when it is sung.

    Returns the plain text, the words (``[{'time', 'text'}]``, the text keeping
    its spaces so they join back into the line) and when the last one ends,
    or ``None`` when the file does not say. A line without word times gives
    no words.
    """

    stamps = list(_LRC_WORD.finditer(body))
    text = ' '.join(_LRC_WORD.sub('', body).split())
    if not stamps:
        return text, [], None
    words: list[dict[str, Any]] = []
    lead = body[: stamps[0].start()]
    if lead.strip():
        words.append({'time': start, 'text': lead})
    end: Optional[float] = None
    for i, m in enumerate(stamps):
        stop = stamps[i + 1].start() if i + 1 < len(stamps) else len(body)
        piece = body[m.end():stop]
        if piece.strip():
            words.append({'time': _seconds(m), 'text': piece})
        elif i + 1 == len(stamps):
            # A closing stamp with nothing after it: when the line ends.
            end = _seconds(m)
        elif words:
            words[-1]['text'] += piece
    # Spaces as the line shows them: one between words, none at either end.
    for w in words:
        w['text'] = _re.sub(r'\s+', ' ', w['text'])
    if words:
        words[0]['text'] = words[0]['text'].lstrip()
        words[-1]['text'] = words[-1]['text'].rstrip()
    times = [w['time'] for w in words]
    if any(b < a for a, b in zip(times, times[1:])):
        return text, [], None  # out of order: the file is not to be trusted
    return text, words, end


def parse_lrc(synced: Optional[str]) -> list[dict[str, Any]]:
    """Parse an LRC string into ``[{'time': float_seconds, 'text': str}, ...]``.

    Multiple timestamps on a single line are expanded. Metadata-only lines
    (``[ar:...]`` etc.) are skipped. Output is sorted by time.

    A line with word times (enhanced LRC) also carries ``words``, each with
    the time it is sung, and ``end`` when the file says when the line ends.
    """

    if not synced:
        return []
    out: list[dict[str, Any]] = []
    for raw_line in synced.splitlines():
        stamps = list(_LRC_LINE.finditer(raw_line))
        if not stamps:
            continue
        body = _LRC_LINE.sub('', raw_line).strip()
        first = _seconds(stamps[0])
        text, words, end = _words(body, first)
        for m in stamps:
            time = _seconds(m)
            row: dict[str, Any] = {'time': time, 'text': text}
            if words:
                # Word times are written for the first time the line is
                # sung; a chorus stamped again is sung the same way later.
                shift = time - first
                row['words'] = [
                    {'time': round(w['time'] + shift, 3), 'text': w['text']} for w in words
                ]
                if end is not None:
                    row['end'] = round(end + shift, 3)
            out.append(row)
    out.sort(key=lambda r: r['time'])
    return out


def fetch_structured(
    song: dict[str, Any], providers: Optional[list[str]] = None
) -> dict[str, Any]:
    """Return ``{'synced': [...], 'plain': str|None, 'has': bool}`` for a song.

    Live lookup against lrclib (the only implemented provider). Used by the
    streaming player so lyrics work even when nothing is downloaded.
    """

    result = fetch(song, providers or ['lrclib'])
    if result is None:
        return {'synced': [], 'plain': None, 'has': False}
    synced_lines = parse_lrc(result.synced)
    plain = result.plain
    if not plain and result.synced:
        plain = '\n'.join(
            line['text'] for line in synced_lines if line['text']
        ) or None
    return {
        'synced': synced_lines,
        'plain': plain,
        'has': bool(synced_lines or plain),
        'source': source_of(result),
    }


def source_of(result: Optional[Lyrics]) -> Optional[dict[str, str]]:
    """Where lyrics came from, for the credit under them: ``{'name': 'ytm' or
    'lrclib', 'credit': 'Musixmatch'}``, or one of lyrics_more.SOURCES with
    its credit (and ``via``, the service it came through). None for lyrics
    kept with a song."""

    if result is None:
        return None
    about = result.about or {}
    if about.get('source') == YTM:
        return {'name': YTM, 'credit': str(about.get('credit') or '')}
    from .lyrics_more import CREDITS

    if about.get('source') in CREDITS:
        # lrc.red's are Apple Music's lyrics: "Lyrics by Apple Music, via lrc.red".
        credit, via = CREDITS[about['source']]
        found = {'name': str(about['source']), 'credit': credit}
        if via:
            found['via'] = via
        return found
    return {'name': 'lrclib', 'credit': ''}


_versions_cache: "_OrderedDict[str, list[Lyrics]]" = _OrderedDict()


def _versions_of(song: dict[str, Any]) -> list[Lyrics]:
    """Every synced version of *song*, best first; one lookup per song."""

    key = _cache_key(song) + _extras_tag()
    named = bool(_base_key(song).strip('|'))
    with _lyrics_cache_lock:
        cached = _versions_cache.get(key) if named else None
    if cached is None:
        cached = fetch_all_versions(song)
        if named:
            with _lyrics_cache_lock:
                _versions_cache[key] = cached
                _versions_cache.move_to_end(key)
                while len(_versions_cache) > 64:
                    _versions_cache.popitem(last=False)
    return cached


def version_text(song: dict[str, Any], index: int) -> Optional[str]:
    """Version *index*'s own LRC text, to keep beside a saved song."""

    versions = [v for v in _versions_of(song) if parse_lrc(v.synced)]
    if 0 <= index < len(versions):
        return versions[index].synced
    return None


def same_words(a: Optional[str], b: Optional[str]) -> bool:
    """Whether two LRC texts are the same lyrics, timed the same way."""

    def norm(text: Optional[str]) -> list[tuple[float, str]]:
        return [(round(l['time'], 1), _norm(l['text'])) for l in parse_lrc(text)]

    na, nb = norm(a), norm(b)
    return bool(na) and na == nb


def fingerprint(lines: Any) -> str:
    """A short mark of one version's words and timing, so a choice can be
    found again wherever that version lands in the list next time (the list
    is re-ranked, and lrclib gains uploads). Takes parsed lines or LRC text."""

    import hashlib  # noqa: PLC0415

    if isinstance(lines, str) or lines is None:
        lines = parse_lrc(lines)
    body = '\n'.join(f"{round(float(l['time']), 1)}|{_norm(l['text'])}" for l in lines)
    if not body:
        return ''
    return hashlib.sha1(body.encode('utf-8')).hexdigest()[:16]


def fetch_versions_structured(song: dict[str, Any]) -> list[dict[str, Any]]:
    """Return all synced versions as ``[{synced:[...], plain, has}, ...]``.

    Cached in memory so the multi-query lrclib sweep is paid once per song.
    """

    cached = _versions_of(song)
    out: list[dict[str, Any]] = []
    for ver in cached:
        lines = parse_lrc(ver.synced)
        if not lines:
            continue
        plain = ver.plain or (
            '\n'.join(l['text'] for l in lines if l['text']) or None
        )
        about = dict(ver.about or {})
        about['source_info'] = source_of(ver)
        out.append({
            'synced': lines, 'plain': plain, 'has': True, 'about': about,
            'pick': fingerprint(lines),
        })
    return out

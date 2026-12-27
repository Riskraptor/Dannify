"""Lyrics: finding, storing, versions, timing offsets and publishing."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Query, Request
from loguru import logger

from .. import library as library_mod
from .. import lyrics as lyrics_mod
from .. import lyrics_index
from .. import lyrics_chosen
from .. import lyrics_offsets
from .. import lyrics_publish
from .. import spotify, streaming
from .common import _effective_lyrics_providers, state, json_object
from .library import _library_file

router = APIRouter()

# ---------------------------------------------------------------------------
# Lyrics (synced + plain) for streamed or downloaded tracks
# ---------------------------------------------------------------------------


def _lyrics_storage_mode() -> str:
    return str(state.settings.get('lyrics_storage') or 'sidecar').lower()


def _persist_lyrics(full: Path, artist: str, title: str, text: str) -> None:
    """Write *text* as the .lrc for this track in the user-chosen location."""
    if not text:
        return
    # The song itself has to be there. Lyrics for one deleted a moment ago
    # (still on screen, still paused) used to be written beside its old name,
    # leaving a lyrics file behind with nothing to belong to.
    if not full.is_file():
        return
    mode = _lyrics_storage_mode()
    try:
        if mode == 'central':
            lyrics_index.store(artist, title, text)
        else:
            full.with_suffix('.lrc').write_text(text, encoding='utf-8')
    except OSError:
        logger.opt(exception=True).debug('Could not write .lrc for {}', full)


def _read_existing_lyrics(full: Path, artist: str, title: str) -> str:
    """Return any already-stored .lrc text for this track, '' if none.

    Looks in BOTH places (sidecar + central) regardless of the current
    setting, so toggling the storage mode doesn't orphan previously
    saved lyrics.
    """
    sidecar = full.with_suffix('.lrc')
    if sidecar.is_file():
        try:
            return sidecar.read_text(encoding='utf-8', errors='ignore')
        except OSError:
            pass
    central = lyrics_index.lookup_text(artist, title)
    return central or ''


async def _song_of_link(url: str) -> dict[str, Any]:
    """The song a Spotify or YouTube link is of. Nothing, for a link that is
    no song or cannot be read right now: it has no lyrics, which is no error."""

    try:
        parsed = spotify.parse_spotify_url(url)
        if parsed is not None and parsed[0] == 'track':
            return await asyncio.to_thread(spotify.track_from_id, parsed[1])
        return await asyncio.to_thread(streaming.resolve_stream, url)
    except Exception as exc:
        logger.info('no song for a lyrics link: {}', type(exc).__name__)
        return {}


def _song_of_file(full: Path, hints: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    """The song a saved file is: its own tags, filled in from what the player
    knows where the download wrote them thinly."""

    meta = library_mod._read_tags(full)
    song = {
        'name': meta.get('title') or '',
        'artists': meta.get('artists') or ([meta['artist']] if meta.get('artist') else []),
        'album_name': meta.get('album') or '',
        'duration': meta.get('duration') or 0,
    }
    hint = hints or {}
    if not song['name']:
        song['name'] = str(hint.get('title') or '')
    if not song['artists']:
        song['artists'] = [a.strip() for a in str(hint.get('artist') or '').split(',') if a.strip()]
    if not song['album_name']:
        song['album_name'] = str(hint.get('album') or '')
    if not song['duration']:
        try:
            song['duration'] = int(hint.get('duration') or 0)
        except (TypeError, ValueError):
            song['duration'] = 0
    if hint.get('video_id'):
        song['video_id'] = str(hint['video_id'])
    return song


def _lyrics_from_file(
    file: str,
    refresh: bool = False,
    hints: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Read synced/plain lyrics from a downloaded file's .lrc or tags.

    When *refresh* is True the local ``.lrc``/embedded copies are skipped and
    fresh lyrics are fetched online (and re-saved), so the reload button always
    re-queries the source.
    """

    if state.download_dir is None:
        raise HTTPException(status_code=500, detail='Library not ready')
    full = _library_file(file)
    if full is None:
        raise HTTPException(status_code=400, detail='Invalid path')

    # Prefer a stored .lrc (sidecar OR central index) unless reloading.
    meta_for_keys = library_mod._read_tags(full)
    keys_artist = meta_for_keys.get('artist', '') or ''
    keys_title = meta_for_keys.get('title', '') or ''
    if not refresh:
        stored = _read_existing_lyrics(full, keys_artist, keys_title)
        if stored:
            lines = lyrics_mod.parse_lrc(stored)
            if lines:
                plain = '\n'.join(
                    ln['text'] for ln in lines if ln['text']
                ) or None
                return {'synced': lines, 'plain': plain, 'has': True}
            txt = stored.strip()
            if txt:
                return {'synced': [], 'plain': txt, 'has': True}

    # Fall back to plain lyrics kept in the file itself.
    plain = None
    try:
        from . import tags as _tags  # noqa: PLC0415

        plain = _tags.lyrics(full) or None
    except Exception:
        logger.opt(exception=True).debug('Embedded lyrics read failed')

    # ------------------------------------------------------------------
    # Online fallback: if the file has no synced lyrics locally, query the
    # online source (lrclib) using the file's own tags, then PERSIST the
    # result as a .lrc sidecar so future loads are instant (offline): unless
    # the user explicitly reloads.
    # ------------------------------------------------------------------
    try:
        meta = library_mod._read_tags(full)
        song = {
            'name': meta.get('title') or '',
            'artists': meta.get('artists') or (
                [meta['artist']] if meta.get('artist') else []
            ),
            'album_name': meta.get('album') or '',
            'duration': meta.get('duration') or 0,
        }
        # A downloaded file's tags are whatever the download managed to
        # write, and they are regularly thinner than what the app itself
        # knows: a missing artist used to skip the online lookup entirely,
        # which is why lyrics published for a downloaded song never came
        # back. Fall back to what the player is showing.
        hint = hints or {}
        if not song['name']:
            song['name'] = str(hint.get('title') or '')
        if not song['artists']:
            song['artists'] = [
                a.strip()
                for a in str(hint.get('artist') or '').split(',')
                if a.strip()
            ]
        if not song['album_name']:
            song['album_name'] = str(hint.get('album') or '')
        if not song['duration']:
            song['duration'] = int(hint.get('duration') or 0)
        # The recording it was saved from: YouTube Music's own lyrics of it.
        if hint.get('video_id'):
            song['video_id'] = str(hint['video_id'])

        if song['name'] and song['artists']:
            if refresh:
                # Reloaded: this song is asked for again, no other.
                lyrics_mod.clear_cache(song)
            raw = None
            # A version chosen for this song stays chosen through a reload.
            prefs = lyrics_offsets.get_prefs(song['name'], song['artists'][0])
            if prefs['version'] > 0 or prefs.get('pick'):
                versions = lyrics_mod.fetch_versions_structured(song)
                chosen = _chosen_index(versions, prefs)
                text = lyrics_mod.version_text(song, chosen) if chosen is not None else None
                if text:
                    raw = lyrics_mod.Lyrics(plain=None, synced=text)
            if raw is None:
                raw = lyrics_mod.fetch(
                    song, _effective_lyrics_providers(state.settings) or ['lrclib']
                )
            # Tags and the player can disagree about how a track is named.
            # If the file's own version found nothing, try the player's.
            if (raw is None or not raw.has_any()) and hint.get('title'):
                alt = {
                    'name': str(hint.get('title') or ''),
                    'artists': [
                        a.strip()
                        for a in str(hint.get('artist') or '').split(',')
                        if a.strip()
                    ],
                    'album_name': str(hint.get('album') or ''),
                    'duration': int(hint.get('duration') or 0),
                    'video_id': str(hint.get('video_id') or ''),
                }
                if alt['name'] and alt['artists'] and alt != song:
                    raw = lyrics_mod.fetch(
                        alt,
                        _effective_lyrics_providers(state.settings) or ['lrclib'],
                    )
            if raw is not None and raw.has_any():
                # Persist using the user-chosen storage location.
                text_to_save = raw.synced or (raw.plain or '')
                if text_to_save:
                    _persist_lyrics(
                        full,
                        meta.get('artist', '') or keys_artist,
                        meta.get('title', '') or keys_title,
                        text_to_save,
                    )

                synced_lines = lyrics_mod.parse_lrc(raw.synced)
                out_plain = raw.plain or plain
                if not out_plain and synced_lines:
                    out_plain = '\n'.join(
                        ln['text'] for ln in synced_lines if ln['text']
                    ) or None
                return {
                    'synced': synced_lines,
                    'plain': out_plain,
                    'has': bool(synced_lines or out_plain),
                    'source': lyrics_mod.source_of(raw),
                }
    except Exception:
        logger.opt(exception=True).debug('Online lyrics fallback failed')

    return {
        'synced': [],
        'plain': plain,
        'has': bool(plain),
    }


@router.get('/api/lyrics')
async def lyrics_endpoint(
    file: str = Query(''),
    url: str = Query(''),
    title: str = Query(''),
    artist: str = Query(''),
    album: str = Query(''),
    duration: int = Query(0),
    refresh: int = Query(0),
    video_id: str = Query(''),
) -> dict[str, Any]:
    """Return ``{synced:[{time,text}], plain, has}`` for a track.

    Accepts either a downloaded ``file`` (reads .lrc/embedded), a Spotify/
    YouTube ``url`` (live lrclib lookup), or raw ``title``/``artist`` hints.
    Pass ``refresh=1`` to bypass the lyrics cache and re-query the source:
    for this song only (every other song's lyrics stay known).
    """

    if file:
        result = await asyncio.to_thread(
            _lyrics_from_file,
            file,
            bool(refresh),
            {
                'title': title,
                'artist': artist,
                'album': album,
                'duration': duration,
                'video_id': video_id,
            },
        )
        # Versions are offered for a saved song too, as long as it is timed:
        # "unknown, ask when the picker opens" (-1), as for a streamed one.
        result['version_count'] = -1 if result.get('synced') else 0
        # Attach the crowd-sourced prefs using the file's own tags.
        try:
            where = _library_file(file)
            if where is None:
                raise ValueError('not in the library')
            meta = library_mod._read_tags(where)
            prefs = lyrics_offsets.get_prefs(
                meta.get('title', ''), meta.get('artist', '')
            )
            result['offset'] = prefs['offset']
            result['version'] = prefs['version']
            result['title'] = meta.get('title', '')
            result['artist'] = meta.get('artist', '')
        except Exception:
            result.setdefault('offset', 0.0)
            result.setdefault('version', 0)
        return result

    song: dict[str, Any]
    if url:
        parsed = spotify.parse_spotify_url(url)
        song = await _song_of_link(url)
    else:
        artists = [a.strip() for a in artist.split(',') if a.strip()]
        song = {
            'name': title,
            'artists': artists,
            'album_name': album,
            'duration': duration,
        }
    if video_id:
        song['video_id'] = video_id
    if not song.get('name'):
        return {
            'synced': [], 'plain': None, 'has': False,
            'offset': 0.0, 'version': 0, 'version_count': 0,
        }
    if refresh:
        lyrics_mod.clear_cache(song)

    song_artists = song.get('artists') or []
    primary = song_artists[0] if song_artists else ''
    prefs = lyrics_offsets.get_prefs(song.get('name', ''), primary)

    # Lyrics picked by hand from a search are the song's until something
    # else is picked: a reload asks the sources again, not over them.
    picked = lyrics_chosen.get(song.get('name', ''), primary)
    if picked:
        lines = lyrics_mod.parse_lrc(picked['text'])
        plain = '\n'.join(l['text'] for l in lines if l['text']) if lines else picked['text']
        return {
            'synced': lines,
            'plain': plain or None,
            'has': True,
            'version_count': -1,
            'version': 0,
            'offset': prefs['offset'],
            'title': song.get('name', ''),
            'artist': primary,
            'source': {'name': picked.get('source') or 'lrclib', 'credit': picked.get('credit') or '', 'picked': True},
        }

    # Lyrics the owner looked over and approved for this song, timed by
    # hand: before the shared catalogue, after what this person chose.
    if video_id and not prefs['version'] and not prefs.get('pick'):
        from .. import owner_lyrics

        approved = owner_lyrics.find(video_id)
        if approved:
            return {
                **approved,
                'has': True,
                'version_count': -1,
                'version': 0,
                'offset': prefs['offset'],
                'title': song.get('name', ''),
                'artist': primary,
                'source': {'name': 'dannify', 'credit': 'Timed for Dannify'},
            }

    chosen_at = None
    versions: list[dict[str, Any]] = []
    if prefs['version'] > 0 or prefs.get('pick'):
        # A version was chosen for this song: it is the one shown, found by
        # its fingerprint wherever the list now puts it.
        versions = await asyncio.to_thread(
            lyrics_mod.fetch_versions_structured, song
        )
        chosen_at = _chosen_index(versions, prefs)
    if chosen_at is not None:
        chosen = versions[chosen_at]
        result = {
            'synced': chosen['synced'],
            'plain': chosen['plain'],
            'has': True,
            'version_count': len(versions),
            'source': (chosen.get('about') or {}).get('source_info'),
        }
    else:
        # FAST PATH: single best-match fetch (one parallel /get+/search round).
        # The version count is discovered lazily by the frontend only when the
        # user opens the switcher: keeping the common load quick. A choice
        # that is no longer among the versions falls back to this too.
        result = await asyncio.to_thread(
            lyrics_mod.fetch_structured,
            song,
            _effective_lyrics_providers(state.settings) or ['lrclib'],
        )
        # -1 means "unknown; ask /api/lyrics/versions on demand".
        if versions:
            result['version_count'] = len(versions)
        else:
            result['version_count'] = -1 if result.get('synced') else 0
        # A slower source is still out: the page asks again in a moment.
        result['improving'] = lyrics_mod.improving(song)

    result['offset'] = prefs['offset']
    result['version'] = chosen_at if chosen_at is not None else 0
    result['title'] = song.get('name', '')
    result['artist'] = primary
    return result


@router.get('/api/lyrics/versions')
async def lyrics_versions_endpoint(
    title: str = Query(''),
    artist: str = Query(''),
    album: str = Query(''),
    duration: int = Query(0),
    url: str = Query(''),
    file: str = Query(''),
    video_id: str = Query(''),
) -> dict[str, Any]:
    """Return ALL synced lyric versions for a song so the UI can switch.

    Each entry: ``{synced:[{time,text}], plain}``. The currently-saved version
    index + offset are included.
    """

    song: dict[str, Any]
    where = _library_file(file) if file else None
    kept = ''
    if where is not None:
        try:
            song = _song_of_file(
                where,
                {'title': title, 'artist': artist, 'album': album, 'duration': duration, 'video_id': video_id},
            )
            artists = song.get('artists') or ['']
            kept = _read_existing_lyrics(where, artists[0], song.get('name', ''))
        except Exception:
            song = {'name': title, 'artists': [artist] if artist else []}
    elif url:
        song = await _song_of_link(url)
    else:
        artists = [a.strip() for a in artist.split(',') if a.strip()]
        song = {
            'name': title,
            'artists': artists,
            'album_name': album,
            'duration': duration,
        }
    if video_id and not song.get('video_id'):
        song['video_id'] = video_id
    if not song.get('name'):
        return {'versions': [], 'version': 0, 'offset': 0.0}
    versions = await asyncio.to_thread(
        lyrics_mod.fetch_versions_structured, song
    )
    song_artists = song.get('artists') or []
    primary = song_artists[0] if song_artists else ''
    prefs = lyrics_offsets.get_prefs(song.get('name', ''), primary)
    found = _chosen_index(versions, prefs)
    current = found if found is not None else 0
    if kept and not lyrics_mod.same_words(kept, lyrics_mod.version_text(song, current)):
        # A saved song shows what is kept beside it: that is the version it is.
        # The one picked is trusted first: two uploads can differ only by a
        # comma, and the first of them is not the one that was chosen.
        for i in range(len(versions)):
            if lyrics_mod.same_words(kept, lyrics_mod.version_text(song, i)):
                current = i
                break
    return {
        'versions': versions,
        'version': current,
        'offset': prefs['offset'],
        'title': song.get('name', ''),
        'artist': primary,
    }


def _chosen_index(versions: list[dict[str, Any]], prefs: dict[str, Any]) -> Optional[int]:
    """Which of *versions* is the one chosen for the song: by its fingerprint
    first, wherever it now sits in the list, then by where it was. None when
    nothing was chosen or it is no longer there."""

    pick = prefs.get('pick') or ''
    if pick:
        for i, version in enumerate(versions):
            if version.get('pick') == pick:
                return i
        return None
    at = int(prefs.get('version') or 0)
    return at if 0 < at < len(versions) else None


@router.post('/api/lyrics/keep')
async def lyrics_keep_endpoint(request: Request) -> dict[str, Any]:
    """Keep version *version* of a saved song's lyrics beside it.

    Body: ``{file, version, title?, artist?, album?, duration?}``. The chosen
    version is written where the song's lyrics live, so it is the one shown
    offline and after a restart, and is remembered for the song.
    """

    payload = await json_object(request)
    where = _library_file(str(payload.get('file') or ''))
    if where is None or not where.is_file():
        raise HTTPException(status_code=400, detail='Invalid path')
    try:
        version = int(payload.get('version'))
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail='version must be an int')

    def keep() -> bool:
        song = _song_of_file(where, payload)
        artists = song.get('artists') or []
        if not song.get('name') or not artists:
            return False
        text = lyrics_mod.version_text(song, version)
        if not text:
            return False
        _persist_lyrics(where, artists[0], song['name'], text)
        lyrics_offsets.set(song['name'], artists[0], None, version, lyrics_mod.fingerprint(text))
        return True

    return {'kept': await asyncio.to_thread(keep)}


@router.post('/api/lyrics/offset')
async def lyrics_offset_endpoint(request: Request) -> dict[str, Any]:
    """Save per-song lyric prefs (timing offset + chosen version). Shared.

    Body: ``{title, artist, offset?, version?}``. Positive offset = lyrics
    appear later; version = index of the synced version that syncs best.
    """

    payload = await json_object(request)
    title = str(payload.get('title') or '').strip()
    artist = str(payload.get('artist') or '').strip()
    if not title or not artist:
        raise HTTPException(status_code=400, detail='title and artist required')
    offset = payload.get('offset')
    version = payload.get('version')
    pick = payload.get('pick')
    pick = None if pick is None else str(pick)[:40]
    try:
        offset = None if offset is None else float(offset)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail='offset must be a number')
    try:
        version = None if version is None else int(version)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail='version must be an int')
    rec = await asyncio.to_thread(
        lyrics_offsets.set, title, artist, offset, version, pick
    )
    if version is not None or pick is not None:
        # A version picked from the list takes over from one found by search.
        await asyncio.to_thread(lyrics_chosen.forget, title, artist)
    return {
        'title': title,
        'artist': artist,
        'offset': rec['offset'],
        'version': rec['version'],
    }


# At most this many lines, each at most this long, are romanised at a time.
ROMAN_LINES = 600
ROMAN_LENGTH = 400


@router.post('/api/lyrics/romanize')
async def lyrics_romanize_endpoint(request: Request) -> dict[str, Any]:
    """A song's lines in Latin letters (lyrics_roman.py), for the smaller
    line the window shows under each one in another script.

    Body: ``{lines: [text, ...]}``, the whole song at once (whether its Han
    characters are Japanese or Chinese is decided by all of it). Answer:
    ``{roman: [text | null, ...]}``, null for a line already in Latin letters.
    Nothing leaves the machine.
    """

    from .. import lyrics_roman

    payload = await json_object(request)
    lines = payload.get('lines')
    if not isinstance(lines, list) or len(lines) > ROMAN_LINES:
        raise HTTPException(status_code=400, detail='lines must be a list of at most %d' % ROMAN_LINES)
    texts = [str(x)[:ROMAN_LENGTH] if isinstance(x, str) else '' for x in lines]
    return {'roman': await asyncio.to_thread(lyrics_roman.romanize, texts)}


@router.get('/api/lyrics/search')
async def lyrics_search_endpoint(
    title: str = Query(''),
    artist: str = Query(''),
    album: str = Query(''),
    duration: int = Query(0),
    video_id: str = Query(''),
    source: str = Query('lrclib'),
) -> dict[str, Any]:
    """Lyrics for a typed title and artist, from one source (``lrclib`` or
    ``ytm``): ``{results: [{id, source, credit, title, artist, album,
    duration, diff, synced, plain, words, lines, this}]}``, closest first."""

    title, artist = title.strip()[:200], artist.strip()[:200]
    if not title:
        raise HTTPException(status_code=400, detail='title required')
    if source == lyrics_mod.YTM:
        results = await asyncio.to_thread(lyrics_mod.search_ytm, title, artist, video_id, duration)
    elif source == 'lrclib':
        results = await asyncio.to_thread(lyrics_mod.search_lrclib, title, artist, duration, album)
    else:
        raise HTTPException(status_code=400, detail='unknown source')
    return {'results': results, 'source': source}


@router.post('/api/lyrics/choose')
async def lyrics_choose_endpoint(request: Request) -> dict[str, Any]:
    """Make one search result a song's lyrics, or go back to what the sources
    find by themselves.

    Body: ``{id, title, artist, album?, duration?, file?}`` with the *song's*
    own title and artist (the search may have been for other words), or
    ``{clear: true, title, artist}``. A saved song keeps the lyrics beside its
    file, as it keeps any; a streamed one, in lyrics_chosen.py.
    """

    payload = await json_object(request)
    title = str(payload.get('title') or '').strip()
    artist = str(payload.get('artist') or '').split(',')[0].strip()
    if payload.get('clear'):
        await asyncio.to_thread(lyrics_chosen.forget, title, artist)
        return {'chosen': False}
    found = await asyncio.to_thread(lyrics_mod.fetch_by_id, str(payload.get('id') or ''))
    text = (found.synced or found.plain or '').strip() if found else ''
    if not text:
        raise HTTPException(status_code=404, detail='not found')
    about = (found.about or {}) if found else {}
    file = str(payload.get('file') or '')
    if file:
        where = _library_file(file)
        if where is None or not where.is_file():
            raise HTTPException(status_code=400, detail='Invalid path')

        def keep() -> bool:
            song = _song_of_file(where, payload)
            artists = song.get('artists') or []
            if not song.get('name') or not artists:
                return False
            _persist_lyrics(where, artists[0], song['name'], text)
            return True

        return {'chosen': await asyncio.to_thread(keep)}
    if not title or not artist:
        raise HTTPException(status_code=400, detail='title and artist required')
    kept = await asyncio.to_thread(
        lyrics_chosen.put, title, artist, text, str(about.get('source') or 'lrclib'), str(about.get('credit') or '')
    )
    return {'chosen': kept}


@router.post('/api/lyrics/publish')
async def lyrics_publish_endpoint(request: Request) -> dict[str, Any]:
    """Submit lyrics to lrclib.

    Body: ``{track, artist, album, duration, plain?, synced?}``.

    The flow is entirely synchronous from the client's POV: this endpoint
    requests a fresh proof-of-work challenge from lrclib, solves it
    (multi-process search, ~10-20 s on a typical box), then posts the
    final lyrics. We invalidate the in-memory lyrics cache for this song
    on success so the next ``/api/lyrics`` lookup picks up the new
    contribution from lrclib.

    Returns ``{published: true}`` on success or ``{published: false,
    reason: '…'}`` on failure (HTTP 200 either way). The reason is one of
    lyrics_publish.PublishError's kinds, which the window says in the
    person's language. What the service itself said goes to the log, never
    to the screen.
    """

    try:
        payload = await json_object(request)
    except HTTPException:
        return {'published': False, 'reason': 'invalid'}

    track = str(payload.get('track') or '').strip()
    artist = str(payload.get('artist') or '').strip()
    album = str(payload.get('album') or '').strip()
    plain = str(payload.get('plain') or '')
    synced = str(payload.get('synced') or '')
    try:
        duration = float(payload.get('duration') or 0)
    except (TypeError, ValueError):
        return {'published': False, 'reason': 'invalid'}

    if not track or not artist:
        return {'published': False, 'reason': 'invalid'}
    if duration <= 0:
        return {'published': False, 'reason': 'invalid'}
    if not plain.strip() and not synced.strip():
        # lrclib's docs allow empty-both (marks track as instrumental),
        # but our UI shouldn't be sending that: guard explicitly.
        return {'published': False, 'reason': 'invalid'}

    # A copy for the owner to look over (and, approved, to send to every
    # copy), whatever the catalogue makes of it.
    from .. import lyrics_review

    try:
        lyrics_review.send(str(payload.get('video_id') or ''), track, artist, synced, plain)
    except Exception:  # noqa: BLE001
        logger.opt(exception=True).debug('lyrics not sent for a look')

    try:
        await asyncio.to_thread(
            lyrics_publish.publish,
            track_name=track,
            artist_name=artist,
            album_name=album,
            duration=duration,
            plain_lyrics=plain,
            synced_lyrics=synced,
        )
    except lyrics_publish.PublishError as exc:
        logger.warning('lyrics publish refused ({}): {}', exc.kind, exc)
        return {'published': False, 'reason': exc.kind}
    except Exception:  # noqa: BLE001
        logger.exception('lyrics publish crashed')
        return {'published': False, 'reason': 'failed'}

    # What was published is this song's lyrics from now on, here: LRCLIB
    # takes a while to serve it, and YouTube Music's come first otherwise.
    # Kept under the title it was published as and the one the player has.
    text = synced if synced.strip() else plain
    song_title = str(payload.get('song_title') or '').strip()
    song_artist = str(payload.get('song_artist') or '').strip()
    for title, who in {(track, artist), (song_title or track, song_artist or artist)}:
        lyrics_chosen.put(title, who, text, 'yours')

    # Drop our caches for this song so the next lookup refreshes from
    # lrclib (which now serves the user's own contribution).
    try:
        song_key = {
            'name': track,
            'artists': [artist],
        }
        lyrics_mod.clear_cache(song_key)
    except Exception:
        logger.opt(exception=True).debug(
            'Could not clear lyrics cache after publish'
        )

    return {'published': True}

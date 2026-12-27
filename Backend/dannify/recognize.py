"""Name that song: what the microphone heard, named by Shazam's lookup.

The window records a few seconds (model/recognize/), sends the sound to this
app's own server (routes/recognize.py), and only a fingerprint of it
(fingerprint.py) goes on from here: the recording never leaves the device.

The lookup is the one Shazam's Android app asks. It is not an offered
service: it has no documentation and no promise behind it, and Apple may
change or close it whenever it likes. So everything here expects it to
fail: a short time limit, a plain "not found" kept apart from "it did not
answer", no internet told apart from the service being down, and the owner
can switch the whole part off for every copy without a release
(control.FEATURES['recognize']).

Nothing about the person goes with a lookup: two random ids made for each
one, the time zone the window gives, and the fingerprint.
"""

from __future__ import annotations

import re
import threading
import time
import uuid
from collections import OrderedDict
from typing import Any, Callable, Optional

import requests
from loguru import logger

from . import fingerprint

LOOKUP = 'https://amp.shazam.com/discovery/v5/en/US/android/-/tag/{one}/{two}'
LOOKUP_QUERY = {
    'sync': 'true',
    'webv3': 'true',
    'sampling': 'true',
    'connected': '',
    'shazamapiversion': 'v3',
    'sharehub': 'true',
    'hubv5minorversion': 'v5.1',
    'hidelb': 'true',
    'video': 'v3',
}
USER_AGENT = 'Dalvik/2.1.0 (Linux; U; Android 14; Pixel 8 Build/UQ1A.240205.004)'
# Seconds to connect, then to answer. Shazam answers in well under a second
# when it answers at all.
TIMEOUT = (6, 10)
# What is listened to, at most and at least.
MAX_SECONDS = 16
MIN_SECONDS = 1.0
MAX_BYTES = MAX_SECONDS * fingerprint.SAMPLE_RATE * 2
# Listenings kept between the window's sends, and for how long untouched.
SESSIONS = 4
SESSION_IDLE = 120.0

_SESSION_ID = re.compile(r'^[A-Za-z0-9-]{8,64}$')
_ZONE = re.compile(r'^[A-Za-z][A-Za-z0-9_+\-/]{0,63}$')
_ARTISTS = re.compile(r'\s*,\s*|\s+(?:&|[Ff]eat\.?|[Ff]t\.|[Ff]eaturing|x)\s+')


class Offline(Exception):
    """No way out to the internet from here."""


class Unavailable(Exception):
    """The lookup did not answer as it should: down, changed or refusing."""


class Busy(Exception):
    """The lookup asked to be left alone for a while (too many asks)."""


# --- Listenings: one fingerprint, built as the sound comes -----------------------


class _Listening:
    def __init__(self) -> None:
        self.builder = fingerprint.SignatureBuilder()
        self.heard = b''  # the sound taken in so far, as it was sent
        self.lock = threading.Lock()
        self.used = time.monotonic()


_listenings: 'OrderedDict[str, _Listening]' = OrderedDict()
_listenings_lock = threading.Lock()


def valid_session(session: str) -> bool:
    return bool(_SESSION_ID.match(session or ''))


def _listening(session: str) -> _Listening:
    now = time.monotonic()
    with _listenings_lock:
        for key in [k for k, v in _listenings.items() if now - v.used > SESSION_IDLE]:
            _listenings.pop(key, None)
        found = _listenings.get(session)
        if found is None:
            found = _listenings[session] = _Listening()
        _listenings.move_to_end(session)
        while len(_listenings) > SESSIONS:
            _listenings.popitem(last=False)
        found.used = now
        return found


def forget(session: str) -> None:
    with _listenings_lock:
        _listenings.pop(session, None)


def hear(session: str, pcm: bytes) -> tuple[bytes, float, int]:
    """Take in *pcm*, the whole recording so far (16 kHz, mono, 16-bit), for
    *session*. The window sends all of it every time, which keeps this
    simple to get right: what was taken in before is not done again when
    the new recording begins with it, and a recording that does not (a new
    start, a send lost on the way) is taken in from the beginning.

    Returns (fingerprint, seconds, points)."""

    pcm = pcm[: min(len(pcm), MAX_BYTES) // 2 * 2]
    listening = _listening(session)
    with listening.lock:
        heard = listening.heard
        if len(pcm) >= len(heard) and pcm.startswith(heard):
            fresh = pcm[len(heard):]
        else:
            listening.builder = fingerprint.SignatureBuilder()
            fresh = pcm
        # Whole steps only; the rest waits inside the builder for the next.
        listening.builder.feed_pcm(fresh)
        listening.heard = pcm
        builder = listening.builder
        return builder.signature(), builder.seconds, builder.peak_count


# --- Asking ----------------------------------------------------------------------


def _post(url: str, params: dict[str, str], body: dict[str, Any], headers: dict[str, str]) -> requests.Response:
    return requests.post(url, params=params, json=body, headers=headers, timeout=TIMEOUT)


def _reachable() -> bool:
    from .routes.system import _reachable as reachable  # noqa: PLC0415

    return reachable()


def lookup(
    signature: bytes,
    seconds: float,
    zone: str = '',
    post: Callable[..., requests.Response] = None,  # type: ignore[assignment]
) -> Optional[dict[str, Any]]:
    """Ask the lookup what *signature* is. The song's details (parse()), or
    None when it does not know it. Raises Offline, Busy or Unavailable."""

    post = post or _post
    url = LOOKUP.format(one=str(uuid.uuid4()).upper(), two=str(uuid.uuid4()).upper())
    body = {
        'timezone': zone if _ZONE.match(zone or '') else 'Etc/UTC',
        'signature': {'uri': fingerprint.data_uri(signature), 'samplems': int(round(seconds * 1000))},
        'timestamp': int(time.time() * 1000),
        'context': {},
        'geolocation': {},
    }
    headers = {'User-Agent': USER_AGENT, 'Content-Language': 'en_US', 'Accept': 'application/json'}
    try:
        answer = post(url, LOOKUP_QUERY, body, headers)
    except (requests.ConnectionError, requests.Timeout) as exc:
        # Told apart by asking somewhere else that always answers.
        if not _reachable():
            raise Offline() from exc
        logger.warning('song lookup did not answer: {}', type(exc).__name__)
        raise Unavailable('no answer') from exc
    except requests.RequestException as exc:
        logger.warning('song lookup failed: {}', type(exc).__name__)
        raise Unavailable(type(exc).__name__) from exc
    status = answer.status_code
    if status == 429:
        raise Busy()
    if status != 200:
        logger.warning('song lookup answered {}', status)
        raise Unavailable(f'status {status}')
    try:
        data = answer.json()
    except ValueError as exc:
        logger.warning('song lookup answered something that is not JSON')
        raise Unavailable('not json') from exc
    if not isinstance(data, dict):
        raise Unavailable('not an object')
    return parse(data)


def _text(value: Any, most: int = 300) -> str:
    return value.strip()[:most] if isinstance(value, str) else ''


def _https(value: Any) -> str:
    text = _text(value, 1000)
    return text if text.startswith('https://') else ''


def parse(data: dict[str, Any]) -> Optional[dict[str, Any]]:
    """The song in a lookup's answer, or None when it found none. Only what
    the window shows is kept, each piece checked for its kind."""

    track = data.get('track')
    matches = data.get('matches')
    if not isinstance(track, dict) or (isinstance(matches, list) and not matches):
        return None
    title = _text(track.get('title'))
    if not title:
        return None
    images = track.get('images') if isinstance(track.get('images'), dict) else {}
    album = year = ''
    for section in track.get('sections') or []:
        if not isinstance(section, dict):
            continue
        for item in section.get('metadata') or []:
            if not isinstance(item, dict):
                continue
            name = _text(item.get('title')).lower()
            if name == 'album' and not album:
                album = _text(item.get('text'))
            elif name in ('released', 'release date') and not year:
                year = _text(item.get('text'), 20)
    isrc = _text(track.get('isrc'), 20).upper()
    genres = track.get('genres') if isinstance(track.get('genres'), dict) else {}
    return {
        'title': title,
        'artist': _text(track.get('subtitle')),
        'album': album,
        'year': year,
        'cover': _https(images.get('coverarthq')) or _https(images.get('coverart')),
        'isrc': isrc if re.match(r'^[A-Z0-9]{12}$', isrc) else '',
        'genre': _text(genres.get('primary'), 60),
        'key': _text(str(track.get('key') or ''), 40),
    }


# --- The same song in the app's own catalogue ------------------------------------


def match(found: dict[str, Any]) -> Optional[dict[str, Any]]:
    """The song on YouTube Music, ready to play and save, the way a pasted
    Spotify song is matched (links.py), or None."""

    from . import links  # noqa: PLC0415

    # "A & B", "A, B", "A feat. B", "A x B": each artist, so the match can
    # see they are the same people.
    artists = [a.strip() for a in _ARTISTS.split(found.get('artist') or '') if a.strip()]
    track = {
        'name': found.get('title') or '',
        'artists': artists[:4] or [found.get('artist') or ''],
        'album_name': found.get('album') or '',
        'duration': 0,
    }
    try:
        return links.match([track])[0]
    except Exception:
        logger.opt(exception=True).info('no catalogue match for a named song')
        return None

"""Lyrics published here, sent to the owner to look over as well.

What someone publishes from the lyrics editor goes to the shared catalogue
(lyrics_publish.py); a copy goes on the live line (hub.py) to the owner's
site, which lists it for the owner to approve. Approved lyrics, timed by
hand, can then reach every copy. Only the song's id, its title and artist,
and the lines are sent; the hub adds this copy's random id.
"""

from __future__ import annotations

import re
from typing import Any

from loguru import logger

_VIDEO_ID = re.compile(r'^[A-Za-z0-9_-]{11}$')
MAX_LINES = 400


def message(video_id: str, title: str, artist: str, synced: str, plain: str) -> dict[str, Any] | None:
    """What goes on the line for these lyrics, or None when there is
    nothing the owner could look at (no song id, no words)."""

    from . import lyrics

    video_id = str(video_id or '').strip()
    title = str(title or '').strip()[:200]
    if not _VIDEO_ID.match(video_id) or not title:
        return None
    timed = lyrics.parse_lrc(synced) if str(synced or '').strip() else []
    if timed:
        lines = [{'t': round(max(0.0, float(row['time'])), 3), 'text': str(row['text'])[:300]} for row in timed]
        # The hub takes times that never go back (parse_lrc sorts them).
        is_synced = True
    else:
        lines = [{'t': None, 'text': text[:300]} for text in str(plain or '').splitlines()]
        is_synced = False
    lines = lines[:MAX_LINES]
    if not any(line['text'].strip() for line in lines):
        return None
    return {
        't': 'lyrics', 'video_id': video_id, 'title': title, 'artist': str(artist or '').strip()[:200],
        'synced': is_synced, 'lines': lines,
    }


def send(video_id: str, title: str, artist: str, synced: str, plain: str) -> bool:
    """Put these lyrics on the line for the owner. True when they were."""

    from . import hub

    found = message(video_id, title, artist, synced, plain)
    if found is None:
        return False
    hub.say(found)
    logger.info('lyrics for {} sent for the owner to look over', video_id)
    return True

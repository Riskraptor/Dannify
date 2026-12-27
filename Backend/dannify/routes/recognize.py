"""Name that song (recognize.py): the window's recording in, the song out.

``POST /api/recognize?session=<id>&ask=0|1&zone=<time zone>`` with the whole
recording so far as the body: 16-bit little-endian mono samples at 16 kHz
(``application/octet-stream``, no header). The window sends it every couple
of seconds while it listens, so the fingerprint is built as the sound comes
(``ask=0``: ``{received, seconds}``), and asks with ``ask=1`` after about 4,
8 and 12 seconds until something is found:

* ``{found: true, title, artist, album, year, cover, isrc, genre, key,
  query, match, seconds}``: ``match`` is the song on YouTube Music, ready to
  play and like (as links.py gives it), or null; ``query`` is what to search
  for when there is none.
* ``{found: false, seconds}``: not known (yet). More sound may find it.
* 503 ``offline`` (no internet), 503 ``busy`` (asked too often), 502
  ``unavailable`` (the lookup is down or has changed), 400 ``too_short`` or
  ``session``, 413 for a recording longer than recognize.MAX_SECONDS. The
  owner switching the part off is answered before this (control.py).

``DELETE /api/recognize?session=<id>`` lets a listening go (cancelled).
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from .. import control, recognize

router = APIRouter()

# How long the answer waits for the song to be found on YouTube Music. A
# slow search leaves it out; the window offers to search instead.
MATCH_WAIT = 8.0


async def _body(request: Request, most: int) -> bytes:
    said = request.headers.get('content-length') or ''
    if said.isdigit() and int(said) > most:
        raise HTTPException(status_code=413, detail='too_long')
    out = bytearray()
    async for part in request.stream():
        out += part
        if len(out) > most:
            raise HTTPException(status_code=413, detail='too_long')
    return bytes(out)


@router.post('/api/recognize')
async def recognize_endpoint(
    request: Request,
    session: str = Query(..., max_length=64),
    ask: int = Query(1, ge=0, le=1),
    zone: str = Query('', max_length=64),
) -> dict[str, Any]:
    if not recognize.valid_session(session):
        raise HTTPException(status_code=400, detail='session')
    # A little over the most it takes, which it then cuts to: a recording a
    # moment too long is still a recording.
    pcm = await _body(request, recognize.MAX_BYTES + 64 * 1024)
    signature, seconds, points = await asyncio.to_thread(recognize.hear, session, pcm)
    out: dict[str, Any] = {'seconds': round(seconds, 2)}
    if not ask:
        return {**out, 'received': True}
    if seconds < recognize.MIN_SECONDS:
        raise HTTPException(status_code=400, detail='too_short')
    if not points:
        # Nothing loud enough to be music: nothing to ask about.
        return {**out, 'found': False}
    try:
        found = await asyncio.to_thread(recognize.lookup, signature, seconds, zone)
    except recognize.Offline as exc:
        raise HTTPException(status_code=503, detail='offline') from exc
    except recognize.Busy as exc:
        raise HTTPException(status_code=503, detail='busy') from exc
    except recognize.Unavailable as exc:
        raise HTTPException(status_code=502, detail='unavailable') from exc
    if not found:
        return {**out, 'found': False}
    recognize.forget(session)
    song = None
    # Found on YouTube Music the way search finds songs: not while the owner
    # has searching switched off.
    if control.allows('browse'):
        try:
            song = await asyncio.wait_for(asyncio.to_thread(recognize.match, found), MATCH_WAIT)
        except asyncio.TimeoutError:
            song = None
    query = ' '.join(part for part in (found['title'], found['artist']) if part)
    return {**out, 'found': True, **found, 'query': query, 'match': song}


@router.delete('/api/recognize')
async def recognize_done_endpoint(session: str = Query(..., max_length=64)) -> dict[str, Any]:
    recognize.forget(session)
    return {'ok': True}

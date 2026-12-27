"""The user's own playlists."""

from __future__ import annotations

import asyncio
import base64
import binascii
from typing import Any

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import FileResponse
from loguru import logger

from .. import playlists as playlists_mod

router = APIRouter()

# ---------------------------------------------------------------------------
# Playlists the listener makes (see playlists.py)
# ---------------------------------------------------------------------------


def _playlist_or_404(fn, *args):
    try:
        return fn(*args)
    except playlists_mod.NotFound as exc:
        raise HTTPException(status_code=404, detail='Playlist not found') from exc


@router.get('/api/playlists')
async def playlists_endpoint() -> dict[str, Any]:
    return {'playlists': playlists_mod.all_playlists()}


@router.post('/api/playlists')
async def playlist_create_endpoint(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    tracks = payload.get('tracks') if isinstance(payload.get('tracks'), list) else []
    try:
        return playlists_mod.create(str(payload.get('name') or ''), tracks)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get('/api/playlists/{pid}')
async def playlist_endpoint(pid: str) -> dict[str, Any]:
    return _playlist_or_404(playlists_mod.get, pid)


@router.patch('/api/playlists/{pid}')
async def playlist_update_endpoint(pid: str, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    if 'sort' in payload:
        # How the songs are shown (playlists.SORTS); checked before anything
        # else is changed, so a bad one changes nothing.
        if payload['sort'] not in playlists_mod.SORTS:
            raise HTTPException(status_code=400, detail='Unknown sort')
        _playlist_or_404(playlists_mod.set_sort, pid, payload['sort'])
    if isinstance(payload.get('name'), str):
        _playlist_or_404(playlists_mod.rename, pid, payload['name'])
    if isinstance(payload.get('tracks'), list):
        return _playlist_or_404(playlists_mod.set_tracks, pid, payload['tracks'])
    return _playlist_or_404(playlists_mod.get, pid)


# The playlist's own picture. The window sends it made small already, as
# base64 in JSON like the other pictures it sends (POST /api/share/image).


@router.get('/api/playlists/{pid}/cover')
async def playlist_cover_endpoint(pid: str, v: int = 0) -> FileResponse:
    found = _playlist_or_404(playlists_mod.cover_file, pid)
    if found is None:
        raise HTTPException(status_code=404, detail='No cover')
    path, mime, version = found
    # Asked for by its version, the picture at that address never changes
    # and can be kept for good; asked for without it, it must be asked again.
    cache = 'private, max-age=31536000, immutable' if v == version else 'no-cache'
    return FileResponse(path, media_type=mime, headers={'Cache-Control': cache})


@router.put('/api/playlists/{pid}/cover')
async def playlist_cover_set_endpoint(pid: str, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    raw = str(payload.get('data') or '')
    if raw.startswith('data:'):
        raw = raw.partition(',')[2]
    # Refused before decoding when it cannot be under the limit anyway.
    if len(raw) > playlists_mod.COVER_MAX * 4 // 3 + 8:
        raise HTTPException(status_code=413, detail='Picture too big')
    try:
        data = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(status_code=400, detail='Not a picture') from None
    try:
        return await asyncio.to_thread(_playlist_or_404, playlists_mod.set_cover, pid, data)
    except playlists_mod.CoverTooBig:
        raise HTTPException(status_code=413, detail='Picture too big') from None
    except playlists_mod.NotAPicture:
        raise HTTPException(status_code=415, detail='Not a picture') from None
    except OSError as exc:
        logger.warning('could not save a playlist cover: {}', exc)
        raise HTTPException(status_code=500, detail='Could not save') from None


@router.delete('/api/playlists/{pid}/cover')
async def playlist_cover_remove_endpoint(pid: str) -> dict[str, Any]:
    return await asyncio.to_thread(_playlist_or_404, playlists_mod.remove_cover, pid)


@router.post('/api/playlists/{pid}/tracks')
async def playlist_add_endpoint(pid: str, payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    tracks = payload.get('tracks') if isinstance(payload.get('tracks'), list) else []
    position = payload.get('position')
    return _playlist_or_404(
        playlists_mod.add_tracks, pid, tracks, int(position) if isinstance(position, int) else None
    )


@router.delete('/api/playlists/{pid}')
async def playlist_delete_endpoint(pid: str) -> dict[str, Any]:
    _playlist_or_404(playlists_mod.delete, pid)
    return {'deleted': True}

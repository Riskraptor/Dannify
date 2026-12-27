"""Your Dannify profile (profile.py) and the songs liked in Dannify (likes.py).

Neither needs a Google account, and neither is behind the owner's switch for
the account (control.py): they are the app's own, kept on this device. The
addresses are chosen so no switch's prefix covers them (``/api/likes`` is not
``/api/liked``, which is YouTube's).
"""

from __future__ import annotations

import asyncio
import base64
import binascii
from typing import Any

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import FileResponse

from .. import likes, profile

router = APIRouter()


@router.get('/api/profile')
async def profile_endpoint() -> dict[str, Any]:
    return profile.get()


@router.patch('/api/profile')
async def profile_update_endpoint(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    if 'name' in payload:
        return await asyncio.to_thread(profile.set_name, payload.get('name'))
    return profile.get()


@router.get('/api/profile/picture')
async def profile_picture_endpoint(v: int = 0) -> FileResponse:
    found = profile.picture()
    if found is None:
        raise HTTPException(status_code=404, detail='No picture')
    path, mime = found
    # Asked for by its version, the picture at that address never changes
    # and can be kept for good; asked for without it, it must be asked again.
    cache = 'private, max-age=31536000, immutable' if v and v == profile.get()['version'] else 'no-cache'
    return FileResponse(path, media_type=mime, headers={'Cache-Control': cache, 'X-Content-Type-Options': 'nosniff'})


@router.put('/api/profile/picture')
async def profile_picture_set_endpoint(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """``{data}``: the picture as base64 or a data URL, made small by the
    window first (model/me.js), as the other pictures it sends are."""

    raw = str(payload.get('data') or '')
    if raw.startswith('data:'):
        raw = raw.partition(',')[2]
    # Refused before decoding when it cannot be under the limit anyway.
    if len(raw) > profile.PICTURE_MAX * 4 // 3 + 8:
        raise HTTPException(status_code=413, detail='big')
    try:
        data = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(status_code=415, detail='type') from None
    try:
        return await asyncio.to_thread(profile.set_picture, data)
    except profile.BadPicture as why:
        code = {'big': 413, 'type': 415}.get(str(why), 400)
        raise HTTPException(status_code=code, detail=str(why)) from None


@router.delete('/api/profile/picture')
async def profile_picture_remove_endpoint() -> dict[str, Any]:
    return await asyncio.to_thread(profile.clear_picture)


@router.get('/api/likes')
async def likes_endpoint() -> dict[str, Any]:
    return {'songs': likes.all_songs()}


@router.post('/api/likes')
async def likes_set_endpoint(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """``{song, liked}``: like or unlike a song in Dannify. Signed in, the
    window also tells YouTube Music (/api/rate); this is the copy kept here."""

    try:
        return await asyncio.to_thread(likes.set_liked, payload.get('song'), bool(payload.get('liked')))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

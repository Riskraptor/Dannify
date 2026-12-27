"""Live radio: the stations Radio Browser lists (radio.py), and playing one
(radio_stream.py).

The lists are under /api/radio/ and the streams under /api/stream/, so the
owner's switches cover them as they cover the rest: browsing from the
internet, and playing from it (control.FEATURES).
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import PlainTextResponse, Response, StreamingResponse

from .. import radio, radio_stream
from .common import state

router = APIRouter()


def _trouble(exc: radio.RadioError) -> HTTPException:
    return HTTPException(status_code=503 if exc.reason == 'offline' else 502, detail=exc.reason)


async def _station(uuid: str, u: str = '', name: str = '') -> dict[str, Any]:
    """A station by its id. One someone added themselves ("my-") comes with
    its stream link *u* (and its *name*): it is kept on their device only."""

    if str(uuid or '').strip().lower().startswith(radio.MINE_PREFIX):
        found = radio.mine(uuid, u, name)
        if not found:
            raise HTTPException(status_code=404, detail='gone')
        return found
    try:
        found = await asyncio.to_thread(radio.known, uuid)
    except radio.RadioError as exc:
        raise _trouble(exc) from exc
    if not found:
        raise HTTPException(status_code=404, detail='gone')
    return found


def _logos() -> Optional[Path]:
    return Path(state.data_dir) / 'radio-logos' if state.data_dir else None


async def _list(make, *args) -> Any:
    try:
        found = await asyncio.to_thread(make, *args)
    except radio.RadioError as exc:
        raise _trouble(exc) from exc
    # The first stations' servers looked up now, and their pictures fetched,
    # so neither a tap nor the list's pictures wait on it.
    stations: list[dict[str, Any]] = []
    if isinstance(found, dict):
        stations = (found.get('near') or []) + (found.get('more') or [])
    elif isinstance(found, list) and found and isinstance(found[0], dict) and 'urls' in found[0]:
        stations = found
    if stations:
        radio_stream.warm_names(stations)
        radio_stream.warm_logos(stations, _logos())
    return found


@router.get('/api/radio/near')
async def radio_near_endpoint(
    country: str = Query('', max_length=2), zone: str = Query('', max_length=64), limit: int = Query(60)
) -> dict[str, Any]:
    """Stations near someone, nearest first (radio.near)."""

    return await _list(radio.near, country, zone, limit)


@router.get('/api/radio/popular')
async def radio_popular_endpoint(
    country: str = Query('', max_length=2), limit: int = Query(60), offset: int = Query(0),
    order: str = Query('clickcount', max_length=12),
) -> dict[str, Any]:
    """The most played stations (or *order* clicktrend: rising now; votes:
    best liked), a page at a time."""

    found = await _list(radio.popular, country, limit, offset, order)
    return {'stations': found, 'next': radio.next_offset(found, offset, limit)}


@router.get('/api/radio/tag')
async def radio_tag_endpoint(
    tag: str = Query(..., max_length=40), country: str = Query('', max_length=2), limit: int = Query(60),
    offset: int = Query(0),
) -> dict[str, Any]:
    found = await _list(radio.by_tag, tag, country, limit, offset)
    return {'stations': found, 'next': radio.next_offset(found, offset, limit)}


@router.get('/api/radio/regions')
async def radio_regions_endpoint(country: str = Query(..., max_length=2)) -> dict[str, Any]:
    """A country's regions and cities with stations, the most first."""

    return {'regions': await _list(radio.regions, country)}


@router.get('/api/radio/region')
async def radio_region_endpoint(
    country: str = Query(..., max_length=2), region: str = Query(..., max_length=60), limit: int = Query(60),
    offset: int = Query(0),
) -> dict[str, Any]:
    found = await _list(radio.by_region, country, region, limit, offset)
    return {'stations': found, 'next': radio.next_offset(found, offset, limit)}


@router.get('/api/radio/search')
async def radio_search_endpoint(
    q: str = Query(..., max_length=80), country: str = Query('', max_length=2), limit: int = Query(60)
) -> dict[str, Any]:
    return {'stations': await _list(radio.search, q, country, limit)}


@router.get('/api/radio/countries')
async def radio_countries_endpoint() -> dict[str, Any]:
    return {'countries': await _list(radio.countries)}


@router.get('/api/radio/station')
async def radio_station_endpoint(uuid: str = Query(..., max_length=40)) -> dict[str, Any]:
    return await _station(uuid)


@router.post('/api/radio/played')
async def radio_played_endpoint(uuid: str = Query(..., max_length=40)) -> dict[str, Any]:
    """A station started playing: Radio Browser is told (radio.click)."""

    return {'counted': radio.click(uuid)}


LOGO_KEPT_FOR = 30 * 86400  # a station's own picture, kept by the window too
LOGO_AGAIN_AFTER = 3600  # one drawn while its own could not be fetched


def _picture(kind: str, data: bytes, lasts: bool) -> Response:
    return Response(
        data,
        media_type=kind,
        headers={
            'Cache-Control': f'public, max-age={LOGO_KEPT_FOR}, immutable' if lasts else f'max-age={LOGO_AGAIN_AFTER}',
            'X-Content-Type-Options': 'nosniff',
            'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'",
        },
    )


@router.get('/api/radio/logo')
async def radio_logo_endpoint(
    uuid: str = Query(..., max_length=40), png: int = Query(0), u: str = Query('', max_length=2048),
    name: str = Query('', max_length=120),
) -> Response:
    """The station's picture; with *png*, never an SVG (for a phone's
    notification and home screen player, and the system's media controls).
    One already on the disk is given at once, the station not even looked up."""

    keep = _logos()
    kept = radio_stream.kept_logo(uuid, keep, bool(png))
    if kept:
        return _picture(*kept, lasts=True)
    station = await _station(uuid, u, name)
    kind, data = await asyncio.to_thread(radio_stream.logo, station, keep, bool(png))
    return _picture(kind, data, radio_stream.logo_lasts(station, keep))


@router.get('/api/stream/radio-probe')
async def radio_probe_endpoint(u: str = Query(..., max_length=2048)) -> dict[str, Any]:
    """What a link someone wants to add plays ("Add a station"): its stream,
    its name and its id (radio_stream.probe). Only looked at, never kept."""

    try:
        return await asyncio.to_thread(radio_stream.probe, u)
    except radio_stream.StreamError as exc:
        raise HTTPException(status_code=422, detail=exc.reason) from exc


@router.get('/api/stream/radio')
async def radio_stream_endpoint(
    uuid: str = Query(..., max_length=40), n: int = Query(0, ge=0, le=9), u: str = Query('', max_length=2048),
):
    """A station's live stream, from its *n*-th address (radio_stream)."""

    station = await _station(uuid, u)
    radio_stream.use_folder(Path(state.data_dir) if state.data_dir else None)
    try:
        mime, pieces = await asyncio.to_thread(radio_stream.open_station, station, n)
    except radio_stream.StreamError as exc:
        raise HTTPException(status_code=502, detail=exc.reason) from exc
    return StreamingResponse(
        pieces,
        media_type=mime,
        headers={'Cache-Control': 'no-store', 'Accept-Ranges': 'none', 'X-Content-Type-Options': 'nosniff'},
    )


@router.post('/api/stream/radio-warm')
async def radio_warm_endpoint(
    uuid: str = Query(..., max_length=40), hls: int = Query(0), u: str = Query('', max_length=2048),
) -> dict[str, Any]:
    """A station about to be played (a finger on it, the pointer resting on
    it): started now, so the tap finds it ready (radio_stream.warm_station).
    An HLS station the window plays itself has its playlist and newest
    pieces fetched ahead instead."""

    station = await _station(uuid, u)
    radio_stream.use_folder(Path(state.data_dir) if state.data_dir else None)
    if hls and station.get('hls'):

        def ahead() -> None:
            try:
                radio_stream.hls_playlist(station)
            except radio_stream.StreamError:
                pass

        asyncio.get_running_loop().run_in_executor(None, ahead)
        return {'warming': True}
    return {'warming': radio_stream.warm_station(station)}


@router.get('/api/stream/radio-hls')
async def radio_hls_endpoint(
    uuid: str = Query('', max_length=40), n: int = Query(0, ge=0, le=9), k: str = Query('', max_length=64),
    u: str = Query('', max_length=2048),
) -> Response:
    """An HLS station for a window that plays HLS itself: its playlist (by
    *uuid*), or a piece of it (by the name *k* the playlist gave it)."""

    try:
        if k:
            kind, body = await asyncio.to_thread(radio_stream.hls_part, k)
            return Response(body, media_type=kind, headers={'Cache-Control': 'no-store'})
        station = await _station(uuid, u)
        text = await asyncio.to_thread(radio_stream.hls_playlist, station, n)
    except radio_stream.StreamError as exc:
        raise HTTPException(status_code=404 if exc.reason == 'gone' else 502, detail=exc.reason) from exc
    return PlainTextResponse(text, media_type='application/vnd.apple.mpegurl', headers={'Cache-Control': 'no-store'})


@router.get('/api/stream/radio-now')
def radio_now_endpoint(uuid: str = Query(..., max_length=40)) -> dict[str, Any]:
    """What the station says it is playing now (its stream's own titles)."""

    return radio_stream.now_playing(uuid)

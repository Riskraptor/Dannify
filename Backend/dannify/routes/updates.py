"""Checking for, preparing and applying updates."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Body, HTTPException, Query, Request
from loguru import logger

from .. import osenv
from .. import control, device_name, layout, live, updates
from .common import state

router = APIRouter()


# "Check again", or the window back on the screen: a quick look (live.py,
# a few dozen bytes asked of git, no cache in front of it) at most this often.
QUICK_GAP = 5.0
_quick = {'at': 0.0}


def _look_now() -> None:
    """Look at the owner's files now. The quick look sees a change the moment
    it is published; when it reached nothing, the whole look stands in, at
    most once a minute (live.refresh_soon)."""

    now = time.time()
    if now - _quick['at'] < QUICK_GAP:
        return  # looked a moment ago
    _quick['at'] = now
    heard = live.last_heard()
    try:
        live.quick_look()
    except Exception:
        logger.debug('quick look failed: the whole look stands in')
    else:
        if live.last_heard() != heard:
            return
    live.refresh_soon()


@router.get('/api/live')
async def live_endpoint(refresh: int = Query(0), away: int = Query(0)) -> dict[str, Any]:
    """What the signed live file says for this copy (see live.py): an
    important fix to take now, a notice for everyone, and the owner's pause
    and switches (control.py), with this server's time for the window's
    countdowns. ``refresh=1`` looks again first; ``away=1`` is the window
    asking while it is out of sight."""

    # Asked by the window on screen: quick looks come faster.
    if not away:
        live.window_seen()
    if refresh:
        try:
            await asyncio.to_thread(_look_now)
        except Exception:
            logger.opt(exception=True).debug('live file not looked at again')
    return {
        **live.status(state.version or '0.0.0'), **control.status(),
        # This server's time, for the window's countdowns, and when it last
        # heard from the owner's files ("checked a moment ago").
        'now': time.time(), 'heard': live.last_heard(),
    }


def _tell_window(status: dict[str, Any]) -> None:
    """The owner's status changed (a pause, a switch, a welcome): every open
    window hears it now over its live channel, not at its next ask."""

    loop = state.loop
    if loop is None or loop.is_closed() or not state.connections.connected:
        return
    message = {'type': 'control', **status, 'now': time.time()}
    try:
        asyncio.run_coroutine_threadsafe(state.connections.broadcast(message), loop)
    except RuntimeError:
        logger.debug('the window was not told: the server is stopping')


control.on_status(_tell_window)

# What the window was last nudged about (see _nudge_window).
_window_view: dict[str, Optional[str]] = {'key': None}


def _nudge_window() -> None:
    """Live settings were taken (a look found them, or the hub brought them):
    when what the window shows from them changed, every open window is told
    to ask now. So it need ask only now and then while its live channel is
    open (model/control.js), and still has what is new the moment it is here."""

    import json

    try:
        view = {**live.status(state.version or '0.0.0'), **control.status()}
        key = json.dumps(view, sort_keys=True, default=str)
    except Exception:
        logger.opt(exception=True).debug('live status not read')
        return
    if key == _window_view['key']:
        return
    _window_view['key'] = key
    loop = state.loop
    if loop is None or loop.is_closed() or not state.connections.connected:
        return
    try:
        asyncio.run_coroutine_threadsafe(state.connections.broadcast({'type': 'live'}), loop)
    except RuntimeError:
        logger.debug('the window was not nudged: the server is stopping')


live.on_tick(_nudge_window)


@router.get('/api/rooms/config')
def rooms_config_endpoint() -> dict[str, Any]:
    """Where listening rooms connect (control.room_servers), and this
    device's own name for the one it is known by there. Behind the owner's
    switch for rooms, like everything under /api/rooms."""

    return {'servers': control.room_servers(), 'device': device_name.name()}


@router.post('/api/rooms/save-media')
async def rooms_save_media_endpoint(request: Request) -> dict[str, Any]:
    """A picture or a file from a listening room, kept in Downloads:
    ``{url, name}`` -> ``{saved: true, path}`` or ``{saved: false, reason}``
    ('link', 'gone', 'big', 'failed')."""

    from .. import room_media

    try:
        body = await request.json()
    except Exception:
        return {'saved': False, 'reason': 'link'}
    if not isinstance(body, dict):
        return {'saved': False, 'reason': 'link'}
    try:
        path = await asyncio.to_thread(room_media.save, str(body.get('url') or ''), str(body.get('name') or ''))
    except room_media.NotSaved as why:
        return {'saved': False, 'reason': str(why)}
    return {'saved': True, 'path': str(path)}


@router.get('/api/check_update')
def check_update() -> Optional[dict[str, Any]]:
    return None


@router.get('/api/update/check')
async def update_check_endpoint(force: int = Query(0)) -> dict[str, Any]:
    return await asyncio.to_thread(
        updates.check, state.version or '0.0.0', bool(force)
    )


@router.post('/api/update/download')
async def update_download_endpoint(
    payload: dict[str, Any] = Body(default={})
) -> dict[str, Any]:
    """Get the new version ready, streaming progress over the websocket.

    An installed copy builds the new version beside itself and the launcher
    swaps it in at the next start ('staged'). Anything else downloads the
    installer ('installer').
    """

    info = await asyncio.to_thread(updates.check, state.version or '0.0.0', False)
    # Only ever forward. The newest release named is fetched whatever it is,
    # and a signed older one (marked latest by mistake, or by whoever took
    # over the repository) would have been put in place of this version;
    # so would a version the launcher had to take back out.
    if not info.get('available'):
        raise HTTPException(status_code=409, detail='no_update')
    loop = state.loop or asyncio.get_running_loop()

    def _progress(percent: float, stage: str = '', done: int = 0, total: int = 0) -> None:
        # A stage name and byte counts, not a sentence: the interface says it
        # in the user's language.
        asyncio.run_coroutine_threadsafe(
            state.connections.broadcast(
                {
                    'type': 'update_progress',
                    'progress': round(percent, 1),
                    'stage': stage,
                    'done': int(done or 0),
                    'total': int(total or 0),
                }
            ),
            loop,
        )

    if layout.managed() and info.get('package_url'):
        try:
            staged = await asyncio.to_thread(updates.stage, info, _progress)
        except Exception as exc:
            logger.opt(exception=True).info('update could not be prepared')
            raise HTTPException(status_code=502, detail='update_failed') from exc
        return {'path': str(staged), 'version': info.get('version', ''), 'kind': 'staged'}

    if not osenv.IS_WINDOWS and not info.get('self_update'):
        # A Linux or macOS copy that cannot install over itself (run from
        # source, or an app moved somewhere it cannot be replaced) is pointed
        # at the download page instead.
        raise HTTPException(status_code=409, detail='manual_update')
    # Only ever the address the release itself names. The interface used to
    # be able to send one of its own, and whatever came back was offered to
    # run as the installer.
    url = str(info.get('download_url') or '')
    if not url:
        raise HTTPException(status_code=404, detail='no_download')
    dest = Path(state.data_dir or Path.home()) / 'updates'
    try:
        path = await asyncio.to_thread(
            updates.download,
            url,
            dest,
            _progress,
            str(info.get('version') or ''),
            str(info.get('installer_signature_url') or ''),
            str(info.get('installer_kind') or 'installer'),
            int(info.get('size') or 0),
            str(info.get('sha256') or ''),
        )
    except Exception as exc:
        logger.opt(exception=True).info('update download failed')
        raise HTTPException(status_code=502, detail='update_failed') from exc
    if osenv.IS_ANDROID:
        layout.note_android_update(str(info.get('version') or ''), str(info.get('notes') or ''))
    return {
        'path': str(path),
        'version': info.get('version', ''),
        'kind': 'installer',
    }


@router.get('/api/update/status')
def update_status_endpoint() -> dict[str, Any]:
    """What the launcher and the last update left for the interface to say."""

    waiting = layout.pending()
    fresh = layout.just_updated()
    # A version the launcher had to take back out because it would not
    # start. It used to happen in silence: the update simply never arrived
    # and nobody knew why. Only while it is newer than what runs, so a later
    # release that did install puts an end to the message.
    bad = layout.skipped_version()
    rolled_back = (
        {'version': bad, 'running': state.version or ''}
        if bad and state.version and updates.is_newer(bad, state.version)
        else None
    )
    return {
        'managed': layout.managed(),
        'pending': {'version': str(waiting.get('version') or '')} if waiting else None,
        'just_updated': (
            {'version': state.version, 'notes': str(fresh.get('notes') or '')[:4000]}
            if fresh
            else None
        ),
        'rolled_back': rolled_back,
    }


@router.post('/api/update/acknowledge')
def update_acknowledge_endpoint() -> dict[str, Any]:
    """The "what is new" note was seen: do not show it again."""

    layout.acknowledge_update()
    return {'ok': True}


@router.post('/api/update/discard')
def update_discard_endpoint() -> dict[str, Any]:
    """Skipping a version also drops it if it was already waiting."""

    updates.discard_staged()
    return {'ok': True}

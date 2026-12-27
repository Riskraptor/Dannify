"""Your devices (dannify/devices.py): what the window asks of device control.

Loopback only, behind the session gate like every other route. The window
hears back on its live channel (``{'type': 'device', ...}``); these answer at
once.
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Body

from .. import devices

router = APIRouter()


def _body(payload: Any) -> dict[str, Any]:
    return payload if isinstance(payload, dict) else {}


@router.get('/api/devices')
async def devices_status_endpoint() -> dict[str, Any]:
    """The line, this device, the household's devices, and any pairing."""

    return await asyncio.to_thread(devices.status)


@router.post('/api/devices/attach')
async def devices_attach_endpoint(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """The window says what this device is ready for (``ready``, ``room``,
    ``caps``); the status."""

    return await asyncio.to_thread(devices.attach, _body(payload))


@router.post('/api/devices/send')
async def devices_send_endpoint(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """``{to, k, body}``: sent on the line now, or not at all. ``{sent, i}``,
    the message's id (what an ack names)."""

    body = _body(payload)
    sent = await asyncio.to_thread(devices.post, body.get('to'), body.get('k'), body.get('body'))
    return {'sent': bool(sent), 'i': sent}


@router.post('/api/devices/pair/open')
async def devices_pair_open_endpoint() -> dict[str, Any]:
    """A code for adding a device: ``{ok, code, link, svg, ends}``."""

    opened = await asyncio.to_thread(devices.open_pairing)
    return {'ok': True, **opened} if opened else {'ok': False, 'why': 'offline'}


@router.post('/api/devices/pair/join')
async def devices_pair_join_endpoint(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """``{code}`` (typed, or a pair link): ``{ok, number}`` or ``{ok, why}``."""

    return await asyncio.to_thread(devices.join_pairing, str(_body(payload).get('code') or '')[:300])


@router.post('/api/devices/pair/answer')
async def devices_pair_answer_endpoint(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """``{number}``: the one the person tapped on the door."""

    number = _body(payload).get('number')
    if not isinstance(number, int) or isinstance(number, bool):
        return {'ok': False}
    return {'ok': await asyncio.to_thread(devices.answer, number)}


@router.post('/api/devices/pair/close')
async def devices_pair_close_endpoint() -> dict[str, Any]:
    return {'ok': await asyncio.to_thread(devices.close_pairing)}


@router.post('/api/devices/leave')
async def devices_leave_endpoint() -> dict[str, Any]:
    return {'ok': await asyncio.to_thread(devices.leave)}


@router.post('/api/devices/drop')
async def devices_drop_endpoint(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    """``{d}``: that device asked to leave, and no longer listed."""

    return {'ok': await asyncio.to_thread(devices.drop, _body(payload).get('d'))}


@router.post('/api/devices/start-over')
async def devices_start_over_endpoint() -> dict[str, Any]:
    return {'ok': await asyncio.to_thread(devices.start_over)}


@router.post('/api/devices/rename')
async def devices_rename_endpoint(payload: dict[str, Any] = Body(default={})) -> dict[str, Any]:
    return {'ok': await asyncio.to_thread(devices.rename, str(_body(payload).get('name') or ''))}

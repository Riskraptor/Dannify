"""The headphones' correction (autoeq.py): finding a model, and its filters.

* ``GET /api/autoeq/search?q=<words>``: ``{results: [{name, source, rig,
  form, path}]}``, the best matches first, at most autoeq.MOST_RESULTS.
* ``GET /api/autoeq/profile?path=<path from a result>``: ``{name, source,
  rig, form, preamp, filters: [{type, f, gain, q}]}``, ``type`` being a Web
  Audio filter's (peaking, lowshelf, highshelf).

503 ``offline`` when AutoEq cannot be reached and nothing was kept from
before; 404 ``unknown`` for a path AutoEq does not list (nothing else is ever
fetched); 502 ``unreadable`` for a model whose file has no filters in it.
"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, Query

from .. import autoeq

router = APIRouter()


@router.get('/api/autoeq/search')
async def autoeq_search_endpoint(q: str = Query('', max_length=80)) -> dict[str, Any]:
    if not q.strip():
        return {'results': []}
    try:
        found = await asyncio.to_thread(autoeq.search, q)
    except autoeq.Offline as exc:
        raise HTTPException(status_code=503, detail='offline') from exc
    return {'results': found}


@router.get('/api/autoeq/profile')
async def autoeq_profile_endpoint(path: str = Query(..., max_length=400)) -> dict[str, Any]:
    try:
        return await asyncio.to_thread(autoeq.profile, path)
    except autoeq.Unknown as exc:
        raise HTTPException(status_code=404, detail='unknown') from exc
    except autoeq.Offline as exc:
        raise HTTPException(status_code=503, detail='offline') from exc
    except ValueError as exc:
        raise HTTPException(status_code=502, detail='unreadable') from exc

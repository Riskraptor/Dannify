"""Podcasts: finding a show on YouTube Music (podcasts.py). A show's page is
/api/explore/playlist with its MPSP id (explorer.podcast)."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from loguru import logger

from .. import podcasts

router = APIRouter()


@router.get('/api/explore/podcasts')
async def podcasts_search_endpoint(q: str = Query(..., max_length=100), limit: int = Query(20)) -> dict[str, Any]:
    try:
        return {'shows': await asyncio.to_thread(podcasts.search, q, limit)}
    except Exception as exc:
        logger.warning('podcast search failed: {}', type(exc).__name__)
        raise HTTPException(status_code=502, detail='unavailable') from exc

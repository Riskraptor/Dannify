"""Podcasts on YouTube Music: finding a show by name.

A show's page and its episodes are explorer.podcast's (the show opens as a
playlist of episodes, each played like a song). Subscribing and where each
episode was stopped are kept by the window on the device, so both work
without a YouTube Music account, as everything else in Dannify does.
"""

from __future__ import annotations

from typing import Any

from . import explorer


def search(text: str, limit: int = 20) -> list[dict[str, Any]]:
    """Shows on YouTube Music matching *text*: ``{browse_id, name, cover_url}``."""

    text = ' '.join(str(text or '').split())[:100]
    if len(text) < 2:
        return []
    limit = max(1, min(40, int(limit or 20)))
    key = f'podcast-search::{text.casefold()}::{limit}'
    cached = explorer._cache_get(key)
    if cached is not None:
        return cached
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in explorer._ytm().search(text, filter='podcasts', limit=limit) or []:
        if not isinstance(row, dict):
            continue
        bid = str(row.get('browseId') or '')
        if not bid.startswith('MPSP') or bid in seen:
            continue
        seen.add(bid)
        author = row.get('author')
        if isinstance(author, dict):
            author = author.get('name', '')
        out.append({
            'browse_id': bid,
            'name': str(row.get('title') or '')[:200],
            'author': str(author or '')[:120],
            'cover_url': explorer._thumb(row),
        })
    explorer._cache_put(key, out)
    return out

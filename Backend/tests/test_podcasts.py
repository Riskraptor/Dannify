"""Finding a podcast on YouTube Music (podcasts.py)."""

from __future__ import annotations

import asyncio

import pytest
from fastapi import HTTPException

from dannify import explorer, podcasts
from dannify.routes import podcasts as podcast_routes


class Shows:
    def __init__(self, rows):
        self.rows = rows
        self.asked = []

    def search(self, text, filter=None, limit=20):
        self.asked.append((text, filter, limit))
        return self.rows


@pytest.fixture(autouse=True)
def no_cache(monkeypatch):
    monkeypatch.setattr(explorer, '_cache_get', lambda key, refresh=None: None)
    monkeypatch.setattr(explorer, '_cache_put', lambda key, value: None)


def test_shows_are_found_by_name(monkeypatch):
    ytm = Shows([
        {'resultType': 'podcast', 'title': 'The Rest Is History', 'browseId': 'MPSPPLabc',
         'thumbnails': [{'url': 'https://i.ytimg.com/x=w60-h60', 'width': 60}]},
        {'resultType': 'podcast', 'title': 'Duplicate', 'browseId': 'MPSPPLabc'},
        {'resultType': 'video', 'title': 'Not a show', 'browseId': 'UCxyz'},
        'junk',
    ])
    monkeypatch.setattr(explorer, '_ytm', lambda: ytm)
    found = podcasts.search('  history  ')
    assert [s['browse_id'] for s in found] == ['MPSPPLabc']
    assert found[0]['name'] == 'The Rest Is History' and found[0]['cover_url']
    assert ytm.asked == [('history', 'podcasts', 20)]
    assert podcasts.search('h') == []


def test_a_search_that_fails_says_unavailable(monkeypatch):
    def broken():
        raise RuntimeError('YouTube said no')

    monkeypatch.setattr(explorer, '_ytm', broken)
    with pytest.raises(HTTPException) as err:
        asyncio.run(podcast_routes.podcasts_search_endpoint('history', 20))
    assert err.value.status_code == 502

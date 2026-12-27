"""The library's three lists (/api/library, /api/artists, /api/albums) carry
a version (ETag). The window sends back the one it has, and while nothing in
the folder changed it is told "not changed" (304) with nothing in it, rather
than being sent every song again each time it comes back to the front."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from fastapi import FastAPI

from dannify import library
from dannify.routes import library as routes
from dannify.routes.common import state


@pytest.fixture
def folder(monkeypatch, tmp_path):
    """A library whose folder 'changes' when told to, and counts its scans."""

    look = {'sig': 1, 'scans': 0}

    def build(base):
        look['scans'] += 1
        return {
            'tracks': [{'file': f'a{look["sig"]}.mp3', 'title': 'One'}],
            'artists': [{'name': 'Artist', 'count': 1, 'cover': 'a.mp3', 'cover_v': 1, 'albums': []}],
            'albums': [{'name': 'Album', 'artist': 'Artist', 'tracks': [{'file': 'a.mp3'}]}],
        }

    monkeypatch.setattr(library, '_build', build)
    monkeypatch.setattr(library, '_folder_signature', lambda base: look['sig'])
    library.invalidate_cache()
    monkeypatch.setattr(state, 'download_dir', tmp_path)
    yield look
    library.invalidate_cache()


def test_the_version_stays_while_the_folder_does_and_moves_when_it_changes(folder, tmp_path):
    data, first = library.kept(tmp_path)
    assert library.kept(tmp_path)[1] == first
    assert folder['scans'] == 1
    folder['sig'] = 2
    data, second = library.kept(tmp_path)
    assert second != first
    assert data['tracks'][0]['file'] == 'a2.mp3', 'the version is of the data it came with'
    library.invalidate_cache()
    assert library.kept(tmp_path)[1] not in (first, second)


def _app():
    app = FastAPI()
    app.include_router(routes.router)
    return app


def _get(app, path, headers=()):
    scope = {
        'type': 'http', 'http_version': '1.1', 'method': 'GET', 'scheme': 'http',
        'path': path, 'raw_path': path.encode(), 'query_string': b'', 'root_path': '',
        'headers': [(b'host', b'127.0.0.1:8765'), *headers],
        'client': ('127.0.0.1', 5000), 'server': ('127.0.0.1', 8765),
    }
    got = {'body': b''}

    async def receive():
        return {'type': 'http.request', 'body': b'', 'more_body': False}

    async def send(message):
        if message['type'] == 'http.response.start':
            got['status'] = message['status']
            got['headers'] = {k.decode(): v.decode() for k, v in message['headers']}
        elif message['type'] == 'http.response.body':
            got['body'] += message.get('body', b'')

    asyncio.run(app(scope, receive, send))
    return got


@pytest.mark.parametrize('path', ['/api/library', '/api/artists', '/api/albums'])
def test_a_list_asked_for_with_its_own_version_is_not_sent_again(folder, path):
    app = _app()
    first = _get(app, path)
    assert first['status'] == 200 and first['body']
    tag = first['headers']['etag']
    assert first['headers']['cache-control'] == 'no-store'

    same = _get(app, path, [(b'if-none-match', tag.encode())])
    assert same['status'] == 304
    assert same['body'] == b''
    assert same['headers']['etag'] == tag

    folder['sig'] = 3  # a song saved, moved or deleted
    changed = _get(app, path, [(b'if-none-match', tag.encode())])
    assert changed['status'] == 200 and changed['body']
    assert changed['headers']['etag'] != tag


def test_each_list_has_a_version_of_its_own(folder):
    app = _app()
    tags = {p: _get(app, p)['headers']['etag'] for p in ('/api/library', '/api/artists', '/api/albums')}
    assert len(set(tags.values())) == 3
    # The library's version is no use for the artists.
    assert _get(app, '/api/artists', [(b'if-none-match', tags['/api/library'].encode())])['status'] == 200


def test_an_old_or_strange_version_gets_the_list(folder):
    app = _app()
    for tag in (b'"library-old-1"', b'*', b'nonsense'):
        assert _get(app, '/api/library', [(b'if-none-match', tag)])['status'] == 200

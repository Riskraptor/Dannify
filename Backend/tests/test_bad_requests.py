"""What a request cannot break: a body of the wrong kind, of bytes, or nested
thousands deep is refused, a link that is no song has no lyrics, a year nobody
listened in is an empty year, and what a failure said stays in the log.

Against the real app, in a child process with its own data folder, as
test_gateway.py does: the app reads where its data lives at import time.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent

PROBE = textwrap.dedent('''
    import asyncio, json, sys
    sys.path.insert(0, sys.argv[1])
    import main
    from dannify import api, explorer

    app = main.build_app()
    api.state.auth_token = ''

    async def call(path, body=b'', method='GET', query='', ctype='application/json'):
        scope = {
            'type': 'http', 'http_version': '1.1', 'method': method,
            'scheme': 'http', 'path': path, 'raw_path': path.encode(),
            'query_string': query.encode(), 'root_path': '',
            'headers': [(b'host', b'127.0.0.1:8765'), (b'content-type', ctype.encode())],
            'client': ('127.0.0.1', 5000), 'server': ('127.0.0.1', 8765),
        }
        got = {'body': b''}
        sent = False

        async def receive():
            nonlocal sent
            if not sent:
                sent = True
                return {'type': 'http.request', 'body': body, 'more_body': False}
            await asyncio.sleep(3600)

        async def send(message):
            if message['type'] == 'http.response.start':
                got['status'] = message['status']
            elif message['type'] == 'http.response.body':
                got['body'] += message.get('body', b'')
        await app(scope, receive, send)
        return got['status'], got['body'].decode('utf-8', 'replace')

    async def main_():
        out = {}
        wrong = [b'[]', b'[null]', b'0', b'1.5', b'true', b'"text"', b'null']
        for path in ('/api/lyrics/keep', '/api/lyrics/offset', '/api/lyrics/choose', '/api/download/batch'):
            out[path] = sorted({(await call(path, b, 'POST'))[0] for b in wrong})
        out['publish'] = sorted({(await call('/api/lyrics/publish', b, 'POST'))[1] for b in wrong})

        # What a route that wants an object cannot make sense of.
        out['bytes'] = await call('/api/playlists', bytes(range(256)) * 10, 'POST', ctype='application/octet-stream')
        out['deep'] = await call('/api/playlists', b'[' * 3000 + b']' * 3000, 'POST')
        out['echo'] = await call('/api/explore/charts', query='country=C:%5CWindows%5Cwin.ini')

        # A link that is no song.
        out['lyrics_link'] = await call('/api/lyrics', query='url=abc')
        out['versions_link'] = await call('/api/lyrics/versions', query='url=abc')

        # An address from long ago, and one from far off.
        out['year_old'] = (await call('/api/listens/story', query='period=year&year=1800'))[0]
        out['year_far'] = (await call('/api/listens/story', query='period=year&year=9999'))[0]
        out['recap_old'] = (await call('/api/listens/recap', query='year=1'))[0]

        # A music folder no system can have, and a file for one.
        out['folder_nul'] = await call('/api/settings/update', json.dumps({'download_dir': 'C:/a\\x00b'}).encode(), 'POST')
        out['folder_file'] = await call('/api/settings/update', json.dumps({'download_dir': sys.executable}).encode(), 'POST')

        # What a failure said is for the log.
        def no_way_out(*_):
            raise RuntimeError("HTTPSConnectionPool(host='music.youtube.com', port=443): Max retries exceeded")
        explorer.home_now = no_way_out
        explorer.artist = no_way_out
        out['home'] = await call('/api/home')
        out['artist'] = await call('/api/explore/artist', query='id=abc')
        return out

    print(json.dumps(asyncio.run(main_())))
''')


def _run(tmp_path):
    env = dict(os.environ)
    env['DANNIFY_DATA_DIR'] = str(tmp_path / 'data')
    env['WEB_GUI_LOCATION'] = str(BACKEND.parent / 'frontend')
    env.pop('DOWNLOAD_DIR', None)
    env.pop('HOST', None)
    run = subprocess.run(
        [sys.executable, '-c', PROBE, str(BACKEND)],
        cwd=str(BACKEND), env=env, capture_output=True, text=True, encoding='utf-8', timeout=180,
    )
    assert run.returncode == 0, run.stderr[-3000:]
    return json.loads(run.stdout.strip().splitlines()[-1])


def test_nothing_a_request_says_is_a_500(tmp_path):
    out = _run(tmp_path)

    # A body that is not the object these routes read: refused, plainly.
    for path in ('/api/lyrics/keep', '/api/lyrics/offset', '/api/lyrics/choose', '/api/download/batch'):
        assert out[path] == [400], path
    assert out['publish'] == ['{"published":false,"reason":"invalid"}']

    # Bytes, and a list nested deeper than can be written back: refused too.
    assert out['bytes'][0] == 422
    assert out['deep'][0] in (400, 422)

    # What was wrong, never what it said.
    assert out['echo'][0] == 422
    assert 'win.ini' not in out['echo'][1]
    assert 'country' in out['echo'][1]

    # A link that is no song has no lyrics, which is no error.
    assert out['lyrics_link'][0] == 200 and json.loads(out['lyrics_link'][1])['has'] is False
    assert out['versions_link'][0] == 200 and json.loads(out['versions_link'][1])['versions'] == []

    # Years nobody listened in.
    assert out['year_old'] == 200
    assert out['year_far'] == 200
    assert out['recap_old'] == 200

    # A music folder that cannot be, in plain words and no more.
    for name in ('folder_nul', 'folder_file'):
        status, body = out[name]
        assert status == 400, name
        assert 'Errno' not in body and 'WinError' not in body and 'python' not in body.lower(), body

    # The failure's own words stay out of the answer.
    for name in ('home', 'artist'):
        status, body = out[name]
        assert status == 502, name
        assert json.loads(body) == {'detail': 'no_answer'}

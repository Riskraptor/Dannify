"""The control site's push (sources.push_to_hub) against the real hub
(rooms/server.py) running on this machine."""

from __future__ import annotations

import asyncio
import json
import sys
import threading
from pathlib import Path

from websockets.asyncio.client import connect
from websockets.asyncio.server import serve

from control.sources import push_to_hub

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'rooms'))
import server as hub  # noqa: E402

TOKEN = 'test-owner-token-' + 'x' * 32


def test_the_site_pushes_and_the_app_on_the_line_gets_the_signed_file(monkeypatch):
    monkeypatch.setenv('ROOMS_STATS_TOKEN', TOKEN)
    result = {}

    async def go():
        relay = hub.Relay()
        async with serve(relay.handle, '127.0.0.1', 0, process_request=relay.process_request,
                         max_size=hub.MAX_MESSAGE) as srv:
            url = f'ws://127.0.0.1:{srv.sockets[0].getsockname()[1]}/ws'
            async with connect(url) as app:
                await app.send(json.dumps({'t': 'hello', 'v': 3, 'app': {'id': 'c' * 32, 'platform': 'linux', 'version': '5.0.0'}}))
                json.loads(await app.recv())
                done = threading.Event()

                def site():
                    result['push'] = push_to_hub(url, TOKEN, 'control', 31, b'{"version": 31}', 'abcd')
                    result['wrong'] = push_to_hub(url, 'nope', 'control', 32, b'{"version": 32}', 'abcd')
                    done.set()

                threading.Thread(target=site).start()
                got = json.loads(await asyncio.wait_for(app.recv(), 10))
                result['app'] = got
                while not done.is_set():
                    await asyncio.sleep(0.02)

    asyncio.run(asyncio.wait_for(go(), 20))
    assert result['push'] == ('sent', 1, '')
    assert result['wrong'][0] == 'failed'
    assert result['app']['t'] == 'push' and result['app']['version'] == 31

"""Holes found in the 4.18 security review, each closed and kept closed."""

from __future__ import annotations

import asyncio
import os

import pytest
from fastapi import HTTPException

from dannify import layout, updates
from dannify.routes import updates as update_routes


# --- Updates only ever go forward -------------------------------------------------


@pytest.mark.parametrize('why', ['older', 'rolled back'])
def test_an_update_that_is_not_newer_is_never_fetched(monkeypatch, why):
    """The newest release named was fetched whatever it was: a signed older
    one marked latest, or the version the launcher took back out, was put in
    place of the running one."""

    fetched = []
    monkeypatch.setattr(updates, 'check', lambda current, force=False: {
        'available': False, 'version': '4.10.0' if why == 'older' else '4.19.0',
        'download_url': 'https://github.com/Riskraptor/Dannify/releases/download/v4.10.0/Dannify-Setup-4.10.0.exe',
        'package_url': 'https://github.com/x/package-4.10.0.zip', 'self_update': True,
        'installer_signature_url': 'https://github.com/x/Dannify-Setup-4.10.0.exe.dsig',
    })
    monkeypatch.setattr(updates, 'download', lambda *a, **k: fetched.append(a))
    monkeypatch.setattr(updates, 'stage', lambda *a, **k: fetched.append(a))
    monkeypatch.setattr(layout, 'managed', lambda: True)
    with pytest.raises(HTTPException) as refused:
        asyncio.run(update_routes.update_download_endpoint({}))
    assert refused.value.status_code == 409 and refused.value.detail == 'no_update'
    assert fetched == []


# --- The library's files: only ever inside the music folder --------------------


def test_a_file_name_is_checked_by_its_shape_before_the_disk_is_touched(tmp_path, monkeypatch):
    import os
    from pathlib import Path

    from dannify import served

    (tmp_path / 'Artist').mkdir()
    song = tmp_path / 'Artist' / 'Song.dnf'
    song.write_bytes(b'x')
    assert served.inside(tmp_path, 'Artist/Song.dnf') == song.resolve()

    resolved = []
    real = Path.resolve

    def watched(self, *a, **k):
        resolved.append(str(self))
        return real(self, *a, **k)

    monkeypatch.setattr(Path, 'resolve', watched)
    refused = ['../outside.mp3', 'Artist/../../outside.mp3', '/etc/passwd', '']
    if os.name == 'nt':
        # A network name: resolving it is a connection to that host.
        refused += [r'\\evil.example\share\x.mp3', '//evil.example/share/x.mp3', r'C:\Windows\win.ini',
                    r'Artist\Song.dnf:hidden', r'\\?\C:\Windows\win.ini']
    for name in refused:
        assert served.inside(tmp_path, name) is None, name
    assert not any(p.startswith((r'\\', '//')) or 'Windows' in p for p in resolved), resolved


def _ask(app, method: str, path: str, query: str = '') -> tuple[int, bytes]:
    got: dict = {'body': b''}

    async def receive():
        return {'type': 'http.request', 'body': b'', 'more_body': False}

    async def send(message):
        if message['type'] == 'http.response.start':
            got['status'] = message['status']
        elif message['type'] == 'http.response.body':
            got['body'] += message.get('body', b'')

    scope = {
        'type': 'http', 'http_version': '1.1', 'method': method, 'scheme': 'http', 'path': path,
        'raw_path': path.encode('utf-8'), 'query_string': query.encode(), 'root_path': '',
        'headers': [(b'host', b'127.0.0.1')], 'client': ('127.0.0.1', 5000), 'server': ('127.0.0.1', 8840),
    }
    asyncio.run(app(scope, receive, send))
    return got['status'], got['body']


def test_covers_songs_and_deleting_refuse_a_name_from_elsewhere(tmp_path):
    import json
    from urllib.parse import quote

    from fastapi import FastAPI

    from dannify import api, served

    app = FastAPI()
    served.mount(app, tmp_path)
    old = api.state.download_dir
    api.state.download_dir = tmp_path
    try:
        # Only Windows reads this as another computer's name; elsewhere it is
        # a file's name like any other, and no such file is here.
        elsewhere = 400 if os.name == 'nt' else 404
        assert _ask(app, 'GET', '/cover', 'file=' + quote(r'\\evil.example\share\x.mp3'))[0] == elsewhere
        assert _ask(app, 'GET', '/cover', 'file=' + quote('../x.mp3'))[0] == 400
        assert _ask(app, 'GET', '/downloads/' + r'\\evil.example\share\x.mp3')[0] in (403, 404)
        assert _ask(app, 'GET', '/downloads/../x.mp3')[0] in (403, 404)
        status, body = _ask(app, 'DELETE', '/delete', 'file=' + quote('../x.mp3'))
        assert json.loads(body)['deleted'] is False
    finally:
        api.state.download_dir = old


# --- Linux notifications: a message is words, never markup --------------------


def _linux_notify(monkeypatch):
    import importlib
    import sys
    import types

    class Variant:
        def __init__(self, sig, value):
            self.sig, self.value = sig, value

    gtk = types.ModuleType('dannify.shell.linux.gtk')
    gtk.APP_ID = 'dannify'
    gtk.GLib = types.SimpleNamespace(Variant=Variant)
    gtk.Gio = types.SimpleNamespace(DBusCallFlags=types.SimpleNamespace(NONE=0))
    gtk.on_ui = lambda fn, wait=True, timeout=0: fn()
    monkeypatch.setitem(sys.modules, 'dannify.shell.linux.gtk', gtk)
    monkeypatch.delitem(sys.modules, 'dannify.shell.linux.notify', raising=False)
    return importlib.import_module('dannify.shell.linux.notify')


SAID = 'look <a href="https://evil.example">here</a> & <img src="file:///home/me/.ssh/id_rsa">'


def test_a_room_message_cannot_put_a_link_or_a_picture_in_a_linux_notification(monkeypatch, tmp_path):
    notify = _linux_notify(monkeypatch)
    calls = []

    class Answer:
        def unpack(self):
            return (7,)

    class Proxy:
        def call_sync(self, method, params, *rest):
            calls.append((method, params))
            return Answer()

    note = notify.Notifier(tmp_path / 'icon.png', lambda tag: None)
    note._tried, note._proxy = True, Proxy()
    assert note._show_dbus('Ana', SAID, 'room-chat') is True
    body = calls[-1][1].value[4]
    assert '<a' not in body and '<img' not in body
    assert body == 'look &lt;a href="https://evil.example"&gt;here&lt;/a&gt; &amp; &lt;img src="file:///home/me/.ssh/id_rsa"&gt;'
    # A service that shows the body as it is gets it as it is.
    note._markup = False
    note._show_dbus('Ana', SAID, 'room-chat')
    assert calls[-1][1].value[4] == SAID


def test_notify_send_takes_a_name_starting_with_a_dash_as_words(monkeypatch, tmp_path):
    notify = _linux_notify(monkeypatch)
    ran = []
    monkeypatch.setattr(notify.shutil, 'which', lambda name: '/usr/bin/notify-send')
    monkeypatch.setattr(notify.subprocess, 'Popen', lambda args, **k: ran.append(args))
    note = notify.Notifier(tmp_path / 'icon.png', lambda tag: None)
    assert note._show_command('--icon=/etc/passwd', '-u critical ' + SAID) is True
    args = ran[-1]
    assert args[args.index('--') + 1] == '--icon=/etc/passwd'
    assert '<a' not in args[-1]

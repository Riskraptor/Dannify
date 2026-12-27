"""A playlist made the listener's own: a picture of their choosing, and its
songs shown in the order they pick, without the order they arranged being
lost."""

from __future__ import annotations

import asyncio
import base64
import json

import pytest
from fastapi import FastAPI

from dannify import playlists
from dannify.routes import playlists as route

JPEG = b'\xff\xd8\xff\xe0' + b'\x00' * 60 + b'\xff\xd9'
PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 60
WEBP = b'RIFF\x40\x00\x00\x00WEBPVP8 ' + b'\x00' * 52


@pytest.fixture(autouse=True)
def fresh(tmp_path):
    playlists._data = {'version': 1, 'playlists': []}
    playlists.init(tmp_path)
    yield tmp_path
    playlists._data = {'version': 1, 'playlists': []}
    playlists._path = None
    playlists._covers = None


def song(i, **extra):
    return {'video_id': f'vid{i:08d}', 'title': f'Song {i}', 'artists': ['A'], 'duration': 200, **extra}


def covers_on_disk(folder):
    return sorted(p.name for p in (folder / 'playlist-covers').glob('*')) if (folder / 'playlist-covers').exists() else []


# --- The picture -----------------------------------------------------------------


def test_a_cover_is_kept_beside_the_playlists_and_shown_everywhere(fresh):
    pid = playlists.create('Mine', [song(1)])['id']
    assert playlists.get(pid)['cover'] == ''
    got = playlists.set_cover(pid, JPEG)
    assert got['cover'].startswith(f'/api/playlists/{pid}/cover?v=')
    assert (fresh / 'playlist-covers' / f'{pid}.jpg').read_bytes() == JPEG
    # The list of playlists says so too, so the side bar and the phone's
    # library show it, and so does the next start.
    assert next(p for p in playlists.all_playlists() if p['id'] == pid)['cover'] == got['cover']
    playlists._data = {'version': 1, 'playlists': []}
    playlists.init(fresh)
    assert playlists.get(pid)['cover'] == got['cover']
    path, mime, _ = playlists.cover_file(pid)
    assert path.read_bytes() == JPEG and mime == 'image/jpeg'


def test_a_new_cover_has_a_new_address_and_takes_the_old_ones_place(fresh):
    pid = playlists.create('Mine')['id']
    first = playlists.set_cover(pid, JPEG)['cover']
    second = playlists.set_cover(pid, PNG)['cover']
    assert first != second
    assert covers_on_disk(fresh) == [f'{pid}.png']
    assert playlists.cover_file(pid)[1] == 'image/png'
    playlists.set_cover(pid, WEBP)
    assert covers_on_disk(fresh) == [f'{pid}.webp']


def test_only_pictures_are_taken_whatever_they_claim_to_be(fresh):
    pid = playlists.create('Mine')['id']
    for bad in (b'', b'GIF89a' + b'\x00' * 30, b'<svg xmlns="http://www.w3.org/2000/svg"/>', b'RIFF\x00\x00\x00\x00WAVE'):
        with pytest.raises(playlists.NotAPicture):
            playlists.set_cover(pid, bad)
    with pytest.raises(playlists.CoverTooBig):
        playlists.set_cover(pid, JPEG[:4] + b'\x00' * playlists.COVER_MAX)
    assert playlists.get(pid)['cover'] == '' and covers_on_disk(fresh) == []


def test_removing_the_cover_brings_back_the_songs_covers(fresh):
    pid = playlists.create('Mine', [song(1, cover_url='https://x/1.jpg')])['id']
    playlists.set_cover(pid, JPEG)
    back = playlists.remove_cover(pid)
    assert back['cover'] == '' and back['covers'] == ['https://x/1.jpg']
    assert covers_on_disk(fresh) == [] and playlists.cover_file(pid) is None


def test_deleting_a_playlist_deletes_its_cover(fresh):
    keep = playlists.create('Keep')['id']
    gone = playlists.create('Gone')['id']
    playlists.set_cover(keep, JPEG)
    playlists.set_cover(gone, PNG)
    playlists.delete(gone)
    assert covers_on_disk(fresh) == [f'{keep}.jpg']


def test_a_cover_whose_file_went_missing_is_forgotten(fresh):
    pid = playlists.create('Mine')['id']
    playlists.set_cover(pid, JPEG)
    (fresh / 'playlist-covers' / f'{pid}.jpg').unlink()
    playlists._data = {'version': 1, 'playlists': []}
    playlists.init(fresh)
    assert playlists.get(pid)['cover'] == ''


def test_an_odd_id_from_an_old_file_stays_inside_the_covers_folder(fresh):
    (fresh / 'playlists.json').write_text(
        json.dumps({'version': 1, 'playlists': [{'id': '../../evil', 'name': 'Odd', 'tracks': []}]}),
        encoding='utf-8',
    )
    playlists._data = {'version': 1, 'playlists': []}
    playlists.init(fresh)
    playlists.set_cover('../../evil', JPEG)
    written = list((fresh / 'playlist-covers').glob('*'))
    assert len(written) == 1 and written[0].parent == fresh / 'playlist-covers'
    assert playlists.get('../../evil')['cover'].startswith('/api/playlists/..%2F..%2Fevil/cover?v=')


def test_covers_for_unknown_playlists():
    with pytest.raises(playlists.NotFound):
        playlists.set_cover('nope', JPEG)
    with pytest.raises(playlists.NotFound):
        playlists.remove_cover('nope')
    with pytest.raises(playlists.NotFound):
        playlists.cover_file('nope')


# --- How the songs are shown -----------------------------------------------------


def test_the_way_songs_are_shown_is_kept_and_never_reorders_them(fresh):
    pid = playlists.create('Mix', [song(2), song(1), song(3)])['id']
    assert playlists.get(pid)['sort'] == 'custom'
    updated = playlists.get(pid)['updated']
    got = playlists.set_sort(pid, 'title')
    assert got['sort'] == 'title'
    assert [t['title'] for t in got['tracks']] == ['Song 2', 'Song 1', 'Song 3']
    # A way of looking, not an edit: the playlist does not jump up the list
    # of recently changed ones.
    assert got['updated'] == updated
    assert next(p for p in playlists.all_playlists() if p['id'] == pid)['sort'] == 'title'
    playlists._data = {'version': 1, 'playlists': []}
    playlists.init(fresh)
    assert playlists.get(pid)['sort'] == 'title'
    assert playlists.set_sort(pid, 'custom')['sort'] == 'custom'
    with pytest.raises(ValueError):
        playlists.set_sort(pid, 'shuffle')


def test_songs_are_marked_with_when_they_were_added(monkeypatch):
    ticks = iter(range(1000, 2000))
    monkeypatch.setattr(playlists.time, 'time', lambda: float(next(ticks)))
    pid = playlists.create('Mix', [song(1)])['id']  # made at 1000
    playlists.add_tracks(pid, [song(2, added=5.0)])  # added at 1001; what the window said is ignored
    tracks = playlists.get(pid)['tracks']
    assert [t['added'] for t in tracks] == [1000.0, 1001.0]


def test_a_reorder_keeps_when_each_song_was_added_even_when_not_sent_back():
    pid = playlists.create('Mix', [song(1), song(2)])['id']
    before = {t['video_id']: t['added'] for t in playlists.get(pid)['tracks']}
    # An older window sends the songs back without it.
    bare = [{k: v for k, v in t.items() if k != 'added'} for t in playlists.get(pid)['tracks']]
    playlists.set_tracks(pid, list(reversed(bare)))
    after = playlists.get(pid)['tracks']
    assert [t['video_id'] for t in after] == ['vid00000002', 'vid00000001']
    assert {t['video_id']: t['added'] for t in after} == before


def test_songs_from_before_have_no_added_time_and_keep_their_place(fresh):
    (fresh / 'playlists.json').write_text(
        json.dumps({'version': 1, 'playlists': [{'id': 'old1', 'name': 'Old', 'tracks': [song(1), song(2)]}]}),
        encoding='utf-8',
    )
    playlists._data = {'version': 1, 'playlists': []}
    playlists.init(fresh)
    playlists.add_tracks('old1', [song(3)])
    tracks = playlists.get('old1')['tracks']
    assert ['added' in t for t in tracks] == [False, False, True]
    assert playlists.get('old1')['sort'] == 'custom'


# --- The addresses ---------------------------------------------------------------


def call(method: str, path: str, body=None, query: str = ''):
    application = FastAPI()
    application.include_router(route.router)
    raw = json.dumps(body).encode() if body is not None else b''
    headers = [(b'host', b'127.0.0.1'), (b'content-length', str(len(raw)).encode())]
    if body is not None:
        headers.append((b'content-type', b'application/json'))
    scope = {
        'type': 'http', 'http_version': '1.1', 'method': method, 'scheme': 'http',
        'path': path, 'raw_path': path.encode(), 'query_string': query.encode(),
        'root_path': '', 'headers': headers,
        'client': ('127.0.0.1', 5000), 'server': ('127.0.0.1', 8765),
    }
    got = {'body': b'', 'headers': {}}
    sent = False

    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return {'type': 'http.request', 'body': raw, 'more_body': False}
        await asyncio.sleep(3600)

    async def send(message):
        if message['type'] == 'http.response.start':
            got['status'] = message['status']
            got['headers'] = {k.decode().lower(): v.decode() for k, v in message.get('headers', [])}
        elif message['type'] == 'http.response.body':
            got['body'] += message.get('body', b'')

    asyncio.run(application(scope, receive, send))
    return got


def as_json(got):
    return json.loads(got['body'] or b'null')


def test_a_cover_sent_shown_and_taken_away_through_the_api():
    pid = playlists.create('Mine')['id']
    sent = call('PUT', f'/api/playlists/{pid}/cover', {'data': 'data:image/jpeg;base64,' + base64.b64encode(JPEG).decode()})
    assert sent['status'] == 200
    url = as_json(sent)['cover']
    path, _, query = url.partition('?')
    shown = call('GET', path, query=query)
    assert shown['status'] == 200 and shown['body'] == JPEG
    assert shown['headers']['content-type'] == 'image/jpeg'
    assert 'immutable' in shown['headers']['cache-control']
    # Without its version (an old address), it must be asked for again.
    assert 'no-cache' in call('GET', path)['headers']['cache-control']
    gone = call('DELETE', f'/api/playlists/{pid}/cover')
    assert gone['status'] == 200 and as_json(gone)['cover'] == ''
    assert call('GET', path, query=query)['status'] == 404


def test_what_is_no_picture_is_refused_through_the_api():
    pid = playlists.create('Mine')['id']
    bad = call('PUT', f'/api/playlists/{pid}/cover', {'data': base64.b64encode(b'<html></html>').decode()})
    assert bad['status'] == 415
    assert call('PUT', f'/api/playlists/{pid}/cover', {'data': 'not base64 at all!'})['status'] == 400
    huge = base64.b64encode(JPEG[:4] + b'\x00' * (playlists.COVER_MAX + 10)).decode()
    assert call('PUT', f'/api/playlists/{pid}/cover', {'data': huge})['status'] == 413
    assert call('PUT', '/api/playlists/nope/cover', {'data': base64.b64encode(JPEG).decode()})['status'] == 404
    assert call('GET', '/api/playlists/nope/cover')['status'] == 404
    assert call('GET', f'/api/playlists/{pid}/cover')['status'] == 404


def test_the_sort_is_set_through_the_api_and_a_bad_one_changes_nothing():
    pid = playlists.create('Mix', [song(1)])['id']
    got = call('PATCH', f'/api/playlists/{pid}', {'sort': 'artist'})
    assert got['status'] == 200 and as_json(got)['sort'] == 'artist'
    bad = call('PATCH', f'/api/playlists/{pid}', {'sort': 'nonsense', 'name': 'Renamed'})
    assert bad['status'] == 400
    assert playlists.get(pid)['name'] == 'Mix' and playlists.get(pid)['sort'] == 'artist'

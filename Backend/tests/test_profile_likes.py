"""Your Dannify profile and the songs liked in Dannify: kept on this device,
with or without a Google account, and read back by the next start."""

from __future__ import annotations

import asyncio
import base64
import json

import pytest
from fastapi import HTTPException

from dannify import control, likes, profile
from dannify.routes import profile as route

JPEG = b'\xff\xd8\xff\xe0' + b'\x00' * 64
PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 64
WEBP = b'RIFF\x24\x00\x00\x00WEBPVP8 ' + b'\x00' * 64


@pytest.fixture(autouse=True)
def fresh(tmp_path):
    profile.init(tmp_path)
    likes.init(tmp_path)
    yield tmp_path
    profile._dir = None
    profile._data = {'name': '', 'picture': '', 'picture_v': 0}
    likes._path = None
    likes._songs = []


# --- The profile --------------------------------------------------------------------


def test_a_new_profile_is_empty():
    assert profile.get() == {'name': '', 'picture': False, 'version': 0}
    assert profile.picture() is None


def test_the_name_is_tidied_kept_and_read_back(fresh):
    assert profile.set_name('  Dan \n\t Mwangi\x00 ')['name'] == 'Dan Mwangi'
    assert profile.set_name('x' * 80)['name'] == 'x' * profile.NAME_LIMIT
    profile.set_name('Dan 🎧')
    profile.init(fresh)
    assert profile.get()['name'] == 'Dan 🎧'
    # Not a string at all: no name rather than "None" or "123".
    assert profile.set_name(None)['name'] == '' and profile.set_name(123)['name'] == ''


def test_a_picture_is_told_by_its_bytes_and_one_kept_at_a_time(fresh):
    first = profile.set_picture(JPEG)
    assert first['picture'] is True and first['version'] > 0
    assert profile.picture() == (fresh / 'profile_picture.jpg', 'image/jpeg')
    second = profile.set_picture(PNG)
    assert second['version'] > first['version']
    assert (fresh / 'profile_picture.png').is_file() and not (fresh / 'profile_picture.jpg').exists()
    assert profile.set_picture(WEBP)['picture'] and profile.picture()[1] == 'image/webp'
    profile.init(fresh)
    assert profile.get()['picture'] is True and profile.picture()[1] == 'image/webp'


@pytest.mark.parametrize('data, why', [
    (b'', 'empty'),
    (b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>', 'type'),
    (b'GIF', 'type'),
    (b'MZ\x90\x00 an exe', 'type'),
])
def test_anything_but_a_picture_is_refused(data, why):
    with pytest.raises(profile.BadPicture) as refused:
        profile.set_picture(data)
    assert str(refused.value) == why
    assert profile.get()['picture'] is False


def test_a_picture_too_big_is_refused(monkeypatch):
    monkeypatch.setattr(profile, 'PICTURE_MAX', 100)
    with pytest.raises(profile.BadPicture, match='big'):
        profile.set_picture(JPEG + b'\x00' * 200)


def test_the_picture_goes_and_one_missing_from_the_folder_is_none(fresh):
    profile.set_picture(JPEG)
    assert profile.clear_picture() == {'name': '', 'picture': False, 'version': 0}
    assert not list(fresh.glob('profile_picture.*'))
    profile.set_picture(JPEG)
    (fresh / 'profile_picture.jpg').unlink()
    profile.init(fresh)
    assert profile.get()['picture'] is False


def test_a_broken_profile_file_starts_empty(fresh):
    (fresh / 'profile.json').write_text('{not json', encoding='utf-8')
    profile.init(fresh)
    assert profile.get()['name'] == ''


def test_the_addresses(fresh):
    run = asyncio.run
    assert run(route.profile_update_endpoint({'name': 'Wanjiru'}))['name'] == 'Wanjiru'
    data = 'data:image/jpeg;base64,' + base64.b64encode(JPEG).decode()
    got = run(route.profile_picture_set_endpoint({'data': data}))
    assert got['picture'] is True
    served = run(route.profile_picture_endpoint(v=got['version']))
    assert served.media_type == 'image/jpeg' and 'immutable' in served.headers['cache-control']
    assert run(route.profile_picture_endpoint(v=0)).headers['cache-control'] == 'no-cache'
    for bad, code in (({'data': '***'}, 415), ({'data': base64.b64encode(b'<svg/>').decode()}, 415), ({}, 400)):
        with pytest.raises(HTTPException) as refused:
            run(route.profile_picture_set_endpoint(bad))
        assert refused.value.status_code == code
    run(route.profile_picture_remove_endpoint())
    with pytest.raises(HTTPException) as gone:
        run(route.profile_picture_endpoint(v=0))
    assert gone.value.status_code == 404


# --- Likes --------------------------------------------------------------------------


def song(i, **extra):
    vid = f'vid{i:08d}'
    return {'video_id': vid, 'song_id': vid, 'name': f'Song {i}', 'artists': ['Bien'],
            'artist_ids': [{'name': 'Bien', 'id': 'UCb'}], 'duration': 200,
            'cover_url': 'https://i.ytimg.com/x.jpg', **extra}


def test_a_like_is_kept_newest_first_and_read_back(fresh):
    likes.set_liked(song(1), True)
    likes.set_liked(song(2), True)
    assert [s['name'] for s in likes.all_songs()] == ['Song 2', 'Song 1']
    assert likes.is_liked('vid00000001')
    saved = json.loads((fresh / 'likes.json').read_text(encoding='utf-8'))
    assert [s['video_id'] for s in saved['songs']] == ['vid00000002', 'vid00000001']
    likes._songs = []
    likes.init(fresh)
    kept = likes.all_songs()
    assert [s['name'] for s in kept] == ['Song 2', 'Song 1'] and kept[0]['liked_at'] > 0


def test_liking_again_brings_it_to_the_top_once_and_unliking_takes_it_away():
    for i in (1, 2, 3):
        likes.set_liked(song(i), True)
    likes.set_liked(song(1, name='Song 1 (live)'), True)
    assert [s['name'] for s in likes.all_songs()] == ['Song 1 (live)', 'Song 3', 'Song 2']
    assert likes.set_liked('vid00000003', False) == {'video_id': 'vid00000003', 'liked': False}
    likes.set_liked({'song_id': 'vid00000002'}, False)
    assert [s['video_id'] for s in likes.all_songs()] == ['vid00000001']
    # Unliking one that is not liked changes nothing, and says so plainly.
    assert likes.set_liked('vid00000009', False)['liked'] is False


def test_whatever_the_window_was_holding_is_kept_in_the_one_shape():
    # A player track: title, artist and cover rather than name, artists, cover_url.
    likes.set_liked({'video_id': 'QtrUp3-HLkw', 'title': 'Inauma', 'artists': [{'name': 'Bien', 'id': 'UCb'}],
                     'cover_url': 'javascript:alert(1)', 'duration': 'long', 'file': 'C:/secret.dnf',
                     'like_status': 'LIKE', 'huge': 'x' * 100000}, True)
    kept = likes.all_songs()[0]
    assert kept['name'] == 'Inauma' and kept['artists'] == ['Bien']
    assert kept['cover_url'] == '' and kept['duration'] == 0
    assert 'file' not in kept and 'huge' not in kept and 'like_status' not in kept
    assert kept['url'] == 'https://music.youtube.com/watch?v=QtrUp3-HLkw'
    assert kept['artist_ids'] == [{'name': 'Bien', 'id': 'UCb'}]


def test_a_player_track_is_read_too():
    # Liked from the player: title, one line of artists, cover, album.
    likes.set_liked({'song_id': 'QtrUp3-HLkw', 'title': 'Inauma', 'artist': 'Bien, Sauti Sol ,',
                     'cover': '/cover?file=Bien%2FInauma.dnf', 'album': 'Inauma', 'duration': 211.6}, True)
    kept = likes.all_songs()[0]
    assert kept['name'] == 'Inauma' and kept['artists'] == ['Bien', 'Sauti Sol']
    assert kept['cover_url'] == '/cover?file=Bien%2FInauma.dnf' and kept['album_name'] == 'Inauma'
    assert kept['duration'] == 211 and kept['artist_ids'] == []


@pytest.mark.parametrize('bad', [None, 'nope', {'name': 'no id'}, {'video_id': '../../etc'}])
def test_a_song_with_nothing_to_play_by_is_refused(bad):
    with pytest.raises(ValueError):
        likes.set_liked(bad, True)
    with pytest.raises(ValueError):
        likes.set_liked(bad, False)


def test_a_broken_likes_file_is_kept_aside_not_written_over(fresh):
    (fresh / 'likes.json').write_text('{"songs": [', encoding='utf-8')
    likes.init(fresh)
    assert likes.all_songs() == []
    assert list(fresh.glob('likes.broken-*.json'))


def test_likes_stop_at_the_cap(monkeypatch):
    monkeypatch.setattr(likes, 'MAX_LIKES', 3)
    for i in range(5):
        likes.set_liked(song(i), True)
    assert [s['video_id'] for s in likes.all_songs()] == ['vid00000004', 'vid00000003', 'vid00000002']


def test_the_likes_addresses():
    run = asyncio.run
    got = run(route.likes_set_endpoint({'song': song(1), 'liked': True}))
    assert got['video_id'] == 'vid00000001' and got['liked'] is True
    # The song as kept, for the window to show in place of what it sent.
    assert got['song']['name'] == 'Song 1' and got['song']['cover_url'] == 'https://i.ytimg.com/x.jpg'
    assert [s['video_id'] for s in run(route.likes_endpoint())['songs']] == ['vid00000001']
    with pytest.raises(HTTPException) as refused:
        run(route.likes_set_endpoint({'song': {'name': 'x'}, 'liked': True}))
    assert refused.value.status_code == 400


def test_the_owners_switch_for_the_account_leaves_them_alone(monkeypatch):
    # Likes kept in Dannify and the profile are the app's own; liking on
    # YouTube (/api/rate, /api/liked) and switching channels are the account's.
    monkeypatch.setattr(control, 'paused', lambda now=None: None)
    monkeypatch.setattr(control, 'switched_off', lambda now=None: {'account': {'text': {}}})
    for path in ('/api/likes', '/api/profile', '/api/profile/picture'):
        assert control.blocked(path, 'POST') is None, path
    for path in ('/api/liked', '/api/rate', '/api/account/channels', '/api/account/channel'):
        assert control.blocked(path, 'POST')[0] == 403, path

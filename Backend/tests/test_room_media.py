import io

import pytest

from dannify import control, room_media

ID = 'A' * 24


@pytest.fixture(autouse=True)
def _relays(monkeypatch):
    monkeypatch.setattr(control, 'room_servers', lambda: ['wss://dannify-relay.onrender.com/ws'])


def test_only_a_room_file_on_the_relay_is_fetched():
    assert room_media.link_ok(f'https://dannify-relay.onrender.com/m/{ID}')
    assert not room_media.link_ok(f'http://dannify-relay.onrender.com/m/{ID}')
    assert not room_media.link_ok(f'https://evil.example/m/{ID}')
    assert not room_media.link_ok('https://dannify-relay.onrender.com/stats')
    assert not room_media.link_ok(f'https://dannify-relay.onrender.com/m/{ID}?x=1')
    assert not room_media.link_ok(f'https://dannify-relay.onrender.com.evil.example/m/{ID}')


class Answer(io.BytesIO):
    def __init__(self, data, length=None):
        super().__init__(data)
        self.headers = {'Content-Length': str(len(data) if length is None else length)}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_a_file_is_kept_under_a_safe_name_beside_one_already_there(tmp_path, monkeypatch):
    monkeypatch.setattr(room_media.urllib.request, 'urlopen', lambda request, timeout: Answer(b'hello'))
    url = f'https://dannify-relay.onrender.com/m/{ID}'
    first = room_media.save(url, '../notes:1.txt', folder=tmp_path)
    second = room_media.save(url, '../notes:1.txt', folder=tmp_path)
    assert first == tmp_path / 'notes1.txt' and first.read_bytes() == b'hello'
    assert second == tmp_path / 'notes1 (2).txt'


def test_what_is_too_big_or_gone_is_not_kept(tmp_path, monkeypatch):
    url = f'https://dannify-relay.onrender.com/m/{ID}'
    monkeypatch.setattr(room_media.urllib.request, 'urlopen', lambda request, timeout: Answer(b'x', length=room_media.MOST + 1))
    with pytest.raises(room_media.NotSaved, match='big'):
        room_media.save(url, 'a.bin', folder=tmp_path)

    def gone(request, timeout):
        raise room_media.urllib.error.HTTPError(url, 404, 'Not Found', {}, None)

    monkeypatch.setattr(room_media.urllib.request, 'urlopen', gone)
    with pytest.raises(room_media.NotSaved, match='gone'):
        room_media.save(url, 'a.bin', folder=tmp_path)
    with pytest.raises(room_media.NotSaved, match='link'):
        room_media.save('https://evil.example/m/' + ID, 'a.bin', folder=tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_a_saved_file_is_marked_as_from_the_internet(tmp_path, monkeypatch):
    import sys

    monkeypatch.setattr(room_media.urllib.request, 'urlopen', lambda request, timeout: Answer(b'MZ'))
    url = f'https://dannify-relay.onrender.com/m/{ID}'
    saved = room_media.save(url, 'song.mp3.exe', folder=tmp_path)
    if sys.platform == 'win32':
        mark = open(f'{saved}:Zone.Identifier', encoding='utf-8').read()
        assert 'ZoneId=3' in mark and url in mark

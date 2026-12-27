"""A device moving to another network: an address given on the old one may never
answer, so nothing kept for it is used. Seen on a real phone joining Wi-Fi: a song
stood still for over half a minute while one that had never played started at once."""

from __future__ import annotations

import pytest
import requests

from dannify import netpool, resolve, streaming


class _Way:
    """What the system says this device's way out is."""

    def __init__(self, monkeypatch) -> None:  # noqa: ANN001
        self.here = '10.0.0.1'
        monkeypatch.setattr(netpool, 'way_out', lambda: self.here)
        monkeypatch.setattr(netpool, '_way', '')
        monkeypatch.setattr(netpool, '_way_asked', -100.0)
        monkeypatch.setattr(netpool, '_MOVED_GAP', 0.0)
        netpool.check_moved()


@pytest.fixture
def way(monkeypatch):
    return _Way(monkeypatch)


def test_a_new_address_is_a_move_and_is_said_once(way):
    assert netpool.check_moved() is False
    before = netpool.moves()
    way.here = '192.168.1.5'
    assert netpool.check_moved() is True
    assert netpool.moves() == before + 1
    assert netpool.check_moved() is False


def test_no_way_out_for_a_while_is_not_a_move(way):
    way.here = ''
    assert netpool.check_moved() is False
    way.here = '10.0.0.1'
    assert netpool.check_moved() is False, 'back on the same network, all still holds'


def test_being_offline_then_on_another_network_is_a_move(way):
    way.here = ''
    netpool.check_moved()
    way.here = '192.168.1.5'
    assert netpool.check_moved() is True


def test_a_move_forgets_addresses_and_answers_from_the_old_network(way, monkeypatch):
    streaming._direct_cache['song'] = {'url': 'https://old.example/x', 'ts': streaming.time.time()}
    resolve._known[('old.example',)] = (0.0, ['1.2.3.4'])
    way.here = '192.168.1.5'
    assert netpool.check_moved() is True
    assert 'song' not in streaming._direct_cache
    assert resolve._known == {}


def test_the_same_address_is_not_asked_again_after_a_move(way, monkeypatch):
    asked = []

    class Session:
        def get(self, url, **kwargs):  # noqa: ANN001, ANN003
            asked.append(url)
            way.here = '192.168.1.5'
            raise requests.exceptions.ConnectionError('gone')

    monkeypatch.setattr(streaming, '_proxy_session', lambda: Session())
    monkeypatch.setattr(streaming.time, 'sleep', lambda seconds: None)
    with pytest.raises(requests.exceptions.ConnectionError):
        streaming._http_get_range('https://old.example/x', 'bytes=0-')
    assert len(asked) == 1, 'it used to be asked three times over, for about 25 s'


def test_a_kept_address_that_does_not_answer_is_replaced_at_once(way, monkeypatch):
    asked = []

    def ask(url, wanted, **kwargs):  # noqa: ANN001, ANN003
        asked.append((url, kwargs.get('tries')))
        if 'old' in url:
            raise requests.exceptions.ConnectionError('no answer')

        class Answer:
            status_code, url, headers = 206, 'https://new.example/x', {'Content-Range': 'bytes 0-1/2'}

            def iter_content(self, _size):  # noqa: ANN001
                return iter([b'ab'])

            def close(self) -> None:
                pass

        return Answer()

    given = {'url': 'https://old.example/x', 'ts': 0.0}
    monkeypatch.setattr(streaming, '_http_get_range', ask)
    monkeypatch.setattr(streaming, '_extract_direct', lambda video_id, **k: given if not asked else {'url': 'https://new.example/x', 'ts': streaming.time.time()})
    monkeypatch.setattr(streaming, '_keep_a_spare', lambda source: None)
    monkeypatch.setattr(streaming, '_proxy_mime_for', lambda *a: 'audio/mp4')
    streaming.open_proxy('song', 'bytes=0-')
    assert asked[0] == ('https://old.example/x', 1), 'asked once, not three times over'
    assert asked[1][0] == 'https://new.example/x'


def test_a_song_being_fetched_carries_on_from_the_new_network(way, monkeypatch):
    class Part:
        def __init__(self, status, headers, parts, then=None):  # noqa: ANN001
            self.status_code, self.headers, self.parts, self.then = status, headers, parts, then

        def iter_content(self, _size):  # noqa: ANN001
            yield from self.parts
            if self.then:
                self.then()

        def close(self) -> None:
            pass

    def cut():
        way.here = '192.168.1.5'
        netpool.check_moved()
        raise requests.exceptions.ConnectionError('gone')

    first = Part(206, {'Content-Range': 'bytes 0-5/6'}, [b'abc'], cut)
    second = Part(206, {'Content-Range': 'bytes 3-5/6'}, [b'def'])
    used = []

    def ask(source, wanted, *a, **k):  # noqa: ANN001, ANN002, ANN003
        used.append((source, wanted))
        return second

    monkeypatch.setattr(streaming, '_http_get_range', ask)
    monkeypatch.setattr(streaming, '_extract_direct', lambda video_id, **k: {'url': 'https://new.example/x'})
    monkeypatch.setattr(streaming, '_keep_a_spare', lambda source: None)
    assert b''.join(streaming._relay('song', first, 'https://old.example/x')) == b'abcdef'
    assert used == [('https://new.example/x', 'bytes=3-5')]


def test_while_a_song_is_fetched_a_move_is_looked_for_by_itself(way, monkeypatch):
    monkeypatch.setattr(netpool, '_WATCH_EVERY', 0.01)
    monkeypatch.setattr(netpool, '_watcher', None)
    monkeypatch.setattr(netpool, '_watching', 0)
    before = netpool.moves()
    netpool.start_watching()
    way.here = '192.168.1.5'
    for _ in range(200):
        if netpool.moves() != before:
            break
        netpool.time.sleep(0.01)
    netpool.stop_watching()
    assert netpool.moves() == before + 1
    for _ in range(200):
        if netpool._watcher is None:
            break
        netpool.time.sleep(0.01)
    assert netpool._watcher is None, 'and nothing keeps running once no song is being fetched'


def test_the_way_out_is_read_without_sending_anything():
    # A datagram socket that only chooses a route: this works, or says nothing.
    assert isinstance(netpool.way_out(), str)

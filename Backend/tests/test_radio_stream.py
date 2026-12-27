"""Playing a live radio station (radio_stream.py), with the network faked."""

from __future__ import annotations

import socket
import struct
import time
import zlib

import pytest
import requests

from dannify import radio, radio_stream

U1 = '11111111-1111-1111-1111-111111111111'


@pytest.fixture(autouse=True)
def out_there(monkeypatch):
    # Every name is somewhere on the internet, unless a test says otherwise.
    monkeypatch.setattr(socket, 'getaddrinfo', lambda host, port, **k: [(0, 0, 0, '', ('93.184.216.34', port))])
    radio_stream._now.clear()
    radio_stream._works.clear()
    radio_stream._kept_pieces.clear()
    radio_stream._warm.clear()
    radio_stream._named.clear()
    monkeypatch.setattr(radio_stream, '_works_file', None)


def station(**more):
    s = {'uuid': U1, 'name': 'Kiss FM', 'urls': ['http://kiss.example/live'], 'codec': 'MP3', 'hls': False, 'favicon': ''}
    s.update(more)
    return s


class Upstream:
    """A fake server: address -> (status, headers, body pieces)."""

    def __init__(self, sites):
        self.sites = sites
        self.asked = []
        self.headers = {}

    def get(self, url, headers=None, stream=False, timeout=None, allow_redirects=True):
        self.asked.append((url, dict(headers or {})))
        if url not in self.sites:
            raise requests.ConnectionError('nobody there')
        status, head, pieces = self.sites[url]
        return FakeResponse(status, head, pieces)


class FakeResponse:
    def __init__(self, status, headers, pieces):
        self.status_code = status
        self.headers = headers
        self.pieces = pieces
        self.closed = False

    def iter_content(self, chunk_size=1):
        yield from self.pieces

    def close(self):
        self.closed = True


def icy(blocks, every):
    """A stream with a metadata block after every *every* bytes of sound."""

    out = bytearray()
    for sound, title in blocks:
        assert len(sound) == every
        out += sound
        if title is None:
            out += b'\x00'
        else:
            meta = f"StreamTitle='{title}';".encode('utf-8')
            meta += b'\x00' * (-len(meta) % 16)
            out += bytes([len(meta) // 16]) + meta
    return bytes(out)


# ---------------------------------------------------------------------------
# What the station says it is playing
# ---------------------------------------------------------------------------

def test_titles_are_taken_out_and_the_sound_is_left_whole():
    data = icy([(b'a' * 8, 'Sauti Sol - Suzanna'), (b'b' * 8, None), (b'c' * 8, "Don't Stop")], 8)
    titles = []
    reader = radio_stream.IcyReader(8, titles.append)
    sound = b''.join(reader.feed(data[i:i + 3]) for i in range(0, len(data), 3))  # split anywhere
    assert sound == b'a' * 8 + b'b' * 8 + b'c' * 8
    assert titles == ['Sauti Sol - Suzanna', "Don't Stop"]


def test_a_stream_without_titles_passes_through():
    reader = radio_stream.IcyReader(0, lambda t: None)
    assert reader.feed(b'\x00\x01abc') == b'\x00\x01abc'


def test_a_title_in_another_encoding_still_reads():
    assert radio_stream.stream_title("StreamTitle='Beyonc\xe9';".encode('cp1252')) == 'Beyoncé'
    assert radio_stream.stream_title(b"StreamTitle='';") == ''
    assert radio_stream.stream_title(b'StreamUrl=x;') is None


def test_an_emoji_written_out_as_its_code_is_shown_as_the_emoji():
    # As At254 Radio sent it: the pair with its backslashes lost.
    assert radio_stream.stream_title(b"StreamTitle='JAZZ GROOVE ud83dudfe1 Still Thinking';") == 'JAZZ GROOVE \U0001F7E1 Still Thinking'
    # And with them.
    assert radio_stream.stream_title(b"StreamTitle='Love \\ud83d\\udc96 Song';") == 'Love \U0001F496 Song'
    # A lone written character with its backslash, and words that only look
    # like codes, stay as they should.
    assert radio_stream.stream_title(b"StreamTitle='Caf\\u00e9 udon';") == 'Café udon'
    assert radio_stream.stream_title(b"StreamTitle='Studio d82 udemy';") == 'Studio d82 udemy'


# ---------------------------------------------------------------------------
# What an address turns out to be
# ---------------------------------------------------------------------------

def test_playlist_files_lead_to_the_stream():
    pls = b'[playlist]\nNumberOfEntries=1\nFile1=http://kiss.example:8000/live\nTitle1=Kiss\n'
    assert radio_stream.first_address(pls, 'http://x/') == 'http://kiss.example:8000/live'
    m3u = b'#EXTM3U\n#EXTINF:-1,Kiss\nlive.mp3\n'
    assert radio_stream.first_address(m3u, 'http://kiss.example/list.m3u') == 'http://kiss.example/live.mp3'
    asx = b'<asx version="3.0"><entry><ref href="https://kiss.example/a" /></entry></asx>'
    assert radio_stream.first_address(asx, 'http://x/') == 'https://kiss.example/a'
    assert radio_stream.first_address(b'nothing here', 'http://x/') == ''


def test_hls_is_told_from_a_plain_list():
    assert radio_stream.is_hls(b'#EXTM3U\n#EXT-X-VERSION:3\n#EXTINF:6,\na.ts\n')
    assert not radio_stream.is_hls(b'#EXTM3U\n#EXTINF:-1,Kiss\nhttp://x/live\n')


def test_a_stream_is_named_as_a_type_the_window_plays():
    assert radio_stream.audio_type('audio/aacp', '') == 'audio/aac'
    assert radio_stream.audio_type('application/ogg', '') == 'audio/ogg'
    assert radio_stream.audio_type('application/octet-stream', 'AAC+') == 'audio/aac'
    assert radio_stream.audio_type('', 'MP3') == 'audio/mpeg'


# ---------------------------------------------------------------------------
# Only what is out there
# ---------------------------------------------------------------------------

@pytest.mark.parametrize('address', ['127.0.0.1', '192.168.1.1', '10.0.0.8', '169.254.1.1', '::1', 'fe80::1'])
def test_nothing_on_this_device_or_network_is_fetched(monkeypatch, address):
    monkeypatch.setattr(socket, 'getaddrinfo', lambda host, port, **k: [(0, 0, 0, '', (address, port))])
    assert radio_stream._public('http://router.example/admin') is False
    with pytest.raises(radio_stream.StreamError) as err:
        radio_stream._open('http://router.example/admin')
    assert err.value.reason == 'refused'


def test_only_web_addresses_are_fetched():
    assert radio_stream._public('https://kiss.example/live') is True
    assert radio_stream._public('file:///etc/passwd') is False
    assert radio_stream._public('gopher://kiss.example/') is False


def test_a_redirect_somewhere_private_is_refused(monkeypatch):
    def lookup(host, port, **k):
        return [(0, 0, 0, '', ('10.1.1.1' if host == 'inside.example' else '93.184.216.34', port))]

    monkeypatch.setattr(socket, 'getaddrinfo', lookup)
    up = Upstream({'http://kiss.example/live': (302, {'location': 'http://inside.example/x'}, [])})
    monkeypatch.setattr(radio_stream, '_session', lambda: up)
    with pytest.raises(radio_stream.StreamError) as err:
        radio_stream.open_station(station())
    assert err.value.reason == 'refused'


# ---------------------------------------------------------------------------
# Playing one
# ---------------------------------------------------------------------------

def test_a_station_plays_and_its_titles_are_kept(monkeypatch):
    body = icy([(b'x' * 16, 'Nyashinski - Malaika'), (b'y' * 16, None)], 16)
    up = Upstream({
        'http://kiss.example/live': (302, {'location': 'https://kiss.example/live2'}, []),
        'https://kiss.example/live2': (200, {'Content-Type': 'audio/aacp', 'icy-metaint': '16'}, [body[:20], body[20:]]),
    })
    monkeypatch.setattr(radio_stream, '_session', lambda: up)
    mime, pieces = radio_stream.open_station(station(codec='AAC+'))
    assert mime == 'audio/aac'
    assert b''.join(pieces) == b'x' * 16 + b'y' * 16
    assert up.asked[0][1] == {'Icy-MetaData': '1'}
    assert radio_stream.now_playing(U1)['title'] == 'Nyashinski - Malaika'


def test_a_playlist_address_is_followed_to_its_stream(monkeypatch):
    up = Upstream({
        'http://kiss.example/live': (200, {'Content-Type': 'audio/x-scpls'}, [b'[playlist]\nFile1=http://kiss.example/s\n']),
        'http://kiss.example/s': (200, {'Content-Type': 'audio/mpeg'}, [b'ID3sound']),
    })
    monkeypatch.setattr(radio_stream, '_session', lambda: up)
    mime, pieces = radio_stream.open_station(station())
    assert mime == 'audio/mpeg' and b''.join(pieces) == b'ID3sound'


def test_a_web_page_is_not_a_station(monkeypatch):
    up = Upstream({'http://kiss.example/live': (200, {'Content-Type': 'text/html; charset=utf-8'}, [b'<html>'])})
    monkeypatch.setattr(radio_stream, '_session', lambda: up)
    with pytest.raises(radio_stream.StreamError) as err:
        radio_stream.open_station(station())
    assert err.value.reason == 'not_audio'


def test_a_station_that_sends_nothing_fails_at_once(monkeypatch):
    up = Upstream({'http://kiss.example/live': (200, {'Content-Type': 'audio/mpeg'}, [])})
    monkeypatch.setattr(radio_stream, '_session', lambda: up)
    with pytest.raises(radio_stream.StreamError) as err:
        radio_stream.open_station(station())
    assert err.value.reason == 'no_sound'


def test_a_gone_station_and_an_address_out_of_range(monkeypatch):
    up = Upstream({'http://kiss.example/live': (404, {}, [])})
    monkeypatch.setattr(radio_stream, '_session', lambda: up)
    with pytest.raises(radio_stream.StreamError) as err:
        radio_stream.open_station(station())
    assert err.value.reason == 'gone'
    with pytest.raises(radio_stream.StreamError):
        radio_stream.open_station(station(), 3)


def test_an_old_shoutcast_server_is_still_heard():
    class Wrapped(Exception):
        pass

    from http.client import BadStatusLine

    inner = BadStatusLine('ICY 200 OK\r\n')
    outer = Wrapped('Connection aborted.', inner)
    assert radio_stream._old_server(outer)
    assert not radio_stream._old_server(ConnectionResetError('reset'))


# ---------------------------------------------------------------------------
# Stations in pieces (HLS)
# ---------------------------------------------------------------------------

def test_an_hls_playlist_points_back_here_and_only_to_its_own_pieces():
    text = '#EXTM3U\n#EXT-X-MAP:URI="init.mp4"\n#EXTINF:6,\nseg1.aac\n#EXTINF:6,\nhttps://cdn.example/seg2.aac\n'
    out = radio_stream.rewrite_playlist(text, 'https://h.example/live/playlist.m3u8')
    assert 'seg1' not in out and 'cdn.example' not in out
    keys = [line.split('k=')[1].rstrip('"') for line in out.splitlines() if 'k=' in line]
    assert len(keys) == 3
    assert {radio_stream._parts[k] for k in keys} == {
        'https://h.example/live/init.mp4', 'https://h.example/live/seg1.aac', 'https://cdn.example/seg2.aac',
    }
    with pytest.raises(radio_stream.StreamError):
        radio_stream.hls_part('made-up')


def test_a_master_playlist_picks_a_radio_quality():
    master = (
        '#EXTM3U\n#EXT-X-STREAM-INF:BANDWIDTH=320000\nhi.m3u8\n'
        '#EXT-X-STREAM-INF:BANDWIDTH=128000\nmid.m3u8\n#EXT-X-STREAM-INF:BANDWIDTH=48000\nlo.m3u8\n'
    )
    listing = radio_stream._playlist_lines(master, 'https://h.example/p/master.m3u8')
    assert radio_stream.choose_variant(listing['variants']) == 'https://h.example/p/mid.m3u8'
    assert radio_stream.choose_variant([(500000, 'a'), (400000, 'b')]) == 'b'
    media = '#EXTM3U\n#EXT-X-TARGETDURATION:4\n#EXT-X-KEY:METHOD=AES-128,URI="k"\n#EXTINF:4,\na.ts\n#EXT-X-ENDLIST\n'
    got = radio_stream._playlist_lines(media, 'https://h.example/p/x.m3u8')
    assert got['pieces'] == ['https://h.example/p/a.ts'] and got['target'] == 4 and got['ended'] and got['locked']


# ---------------------------------------------------------------------------
# Pictures
# ---------------------------------------------------------------------------

def test_a_station_without_a_picture_gets_one_drawn(tmp_path):
    kind, data = radio_stream.logo(station(name='Radio <Jambo>'), tmp_path)
    assert kind == 'image/svg+xml'
    assert b'RJ' in data and b'<Jambo>' not in data


def test_a_picture_is_kept_and_a_document_is_never_passed_on(monkeypatch, tmp_path):
    png = b'\x89PNG\r\n\x1a\n' + b'0' * 20
    up = Upstream({
        'https://kiss.example/logo.png': (200, {'Content-Type': 'image/png'}, [png]),
        'https://kiss.example/logo.svg': (200, {'Content-Type': 'image/svg+xml'}, [b'<svg onload="x()"/>']),
    })
    monkeypatch.setattr(radio_stream, '_session', lambda: up)
    assert radio_stream.logo(station(favicon='https://kiss.example/logo.png'), tmp_path) == ('image/png', png)
    up.sites.clear()  # kept: not asked again
    assert radio_stream.logo(station(favicon='https://kiss.example/logo.png'), tmp_path) == ('image/png', png)
    up.sites['https://kiss.example/logo.svg'] = (200, {'Content-Type': 'image/svg+xml'}, [b'<svg onload="x()"/>'])
    other = station(uuid='22222222-2222-2222-2222-222222222222', favicon='https://kiss.example/logo.svg')
    kind, data = radio_stream.logo(other, tmp_path)
    assert kind == 'image/svg+xml' and b'onload' not in data  # the drawn one


def test_radio_browser_is_not_asked_for_a_station_it_already_listed(monkeypatch):
    radio._known.clear()
    radio.station_of({'stationuuid': U1, 'name': 'Kiss', 'url': 'http://kiss.example/live'})

    def never(*a, **k):
        raise AssertionError('asked')

    monkeypatch.setattr(radio, 'ask', never)
    assert radio.known(U1)['name'] == 'Kiss'


# ---------------------------------------------------------------------------
# Fast to start
# ---------------------------------------------------------------------------

class SlowRaw:
    """A connection that has a little now and the rest later: read1 gives
    what has come, read(n) waits for all n."""

    def __init__(self, now, later):
        self.now, self.later = now, later
        self.waited = False

    def read1(self, amt, decode_content=None):
        if self.now:
            piece, self.now = self.now, b''
            return piece
        self.waited = True
        piece, self.later = self.later, b''
        return piece

    def release_conn(self):
        pass


def test_the_first_sound_goes_out_as_soon_as_it_comes(monkeypatch):
    class Reply(FakeResponse):
        def __init__(self):
            super().__init__(200, {'Content-Type': 'audio/mpeg'}, [])
            self.raw = SlowRaw(b'ID3first', b'rest')

    class Up(Upstream):
        def get(self, url, **k):
            self.asked.append((url, {}))
            return Reply()

    up = Up({})
    monkeypatch.setattr(radio_stream, '_session', lambda: up)
    mime, pieces = radio_stream.open_station(station())
    first = next(iter(pieces))
    assert first == b'ID3first'  # not held back until a full block had come


def test_every_address_is_tried_at_once_and_the_first_to_sound_plays(monkeypatch):
    up = Upstream({'http://b.example/live': (200, {'Content-Type': 'audio/mpeg'}, [b'sound'])})
    monkeypatch.setattr(radio_stream, '_session', lambda: up)
    s = station(urls=['http://a.example/dead', 'http://b.example/live'])
    mime, pieces = radio_stream.open_station(s)
    assert b''.join(pieces) == b'sound'
    assert {u for u, _ in up.asked} == {'http://a.example/dead', 'http://b.example/live'}
    # Remembered: next time it is tried first.
    assert radio_stream.worked(U1) == 'http://b.example/live'


def test_where_a_station_last_played_from_is_tried_too_and_kept(monkeypatch, tmp_path):
    monkeypatch.setattr(radio_stream, '_works_file', None)
    radio_stream.use_folder(tmp_path)
    up = Upstream({
        'http://kiss.example/live': (302, {'location': 'https://cdn.example/kiss/live'}, []),
        'https://cdn.example/kiss/live': (200, {'Content-Type': 'audio/mpeg'}, [b'one']),
    })
    monkeypatch.setattr(radio_stream, '_session', lambda: up)
    b''.join(radio_stream.open_station(station())[1])
    assert radio_stream.worked(U1) == 'https://cdn.example/kiss/live'
    assert 'cdn.example' in (tmp_path / 'radio-streams.json').read_text(encoding='utf-8')
    up.asked.clear()
    b''.join(radio_stream.open_station(station())[1])
    assert up.asked[0][0] in ('https://cdn.example/kiss/live', 'http://kiss.example/live')
    assert 'https://cdn.example/kiss/live' in [u for u, _ in up.asked]


def test_the_plainest_reason_is_given_when_no_address_plays(monkeypatch):
    up = Upstream({'http://b.example/x': (404, {}, [])})
    monkeypatch.setattr(radio_stream, '_session', lambda: up)
    with pytest.raises(radio_stream.StreamError) as err:
        radio_stream.open_station(station(urls=['http://a.example/dead', 'http://b.example/x']))
    assert err.value.reason == 'gone'


def test_an_hls_stations_next_pieces_are_fetched_before_they_are_asked_for(monkeypatch):
    media = (
        b'#EXTM3U\n#EXT-X-TARGETDURATION:6\n#EXTINF:6,\ns1.aac\n#EXTINF:6,\ns2.aac\n'
        b'#EXTINF:6,\ns3.aac\n#EXTINF:6,\ns4.aac\n'
    )
    up = Upstream({
        'https://h.example/live/playlist.m3u8': (200, {'Content-Type': 'application/vnd.apple.mpegurl'}, [media]),
        **{f'https://h.example/live/s{i}.aac': (200, {'Content-Type': 'audio/aac'}, [b'piece%d' % i]) for i in range(1, 5)},
    })
    monkeypatch.setattr(radio_stream, '_session', lambda: up)
    s = station(hls=True, urls=['https://h.example/live/playlist.m3u8'])
    text = radio_stream.hls_playlist(s)
    for _ in range(100):
        if sum(1 for u, _ in up.asked if u.endswith('.aac')) >= 3:
            break
        time.sleep(0.02)
    fetched = sorted(u for u, _ in up.asked if u.endswith('.aac'))
    assert fetched == ['https://h.example/live/s2.aac', 'https://h.example/live/s3.aac', 'https://h.example/live/s4.aac']
    key = [line for line in text.splitlines() if 'k=' in line][-1].split('k=')[1]
    for _ in range(100):
        if 'https://h.example/live/s4.aac' in radio_stream._kept_pieces:
            break
        time.sleep(0.02)
    asked = len(up.asked)
    assert radio_stream.hls_part(key) == ('audio/aac', b'piece4')
    assert len(up.asked) == asked  # served from what was fetched ahead


def test_a_stream_of_sound_is_not_read_as_a_playlist(monkeypatch):
    up = Upstream({'http://kiss.example/live': (200, {'Content-Type': 'audio/mpeg'}, [b'x' * 10])})
    monkeypatch.setattr(radio_stream, '_session', lambda: up)
    with pytest.raises(radio_stream.StreamError) as err:
        radio_stream.hls_playlist(station(hls=True))
    assert err.value.reason == 'not_hls'


def test_a_phone_gets_a_png_it_can_draw_for_a_station_without_a_picture(tmp_path):
    kind, data = radio_stream.logo(station(name='Radio Jambo'), tmp_path, raster=True)
    assert kind == 'image/png' and data.startswith(b'\x89PNG\r\n\x1a\n')
    width, height = struct.unpack('>II', data[16:24])
    assert (width, height) == (192, 192)
    at, pixels = 8, b''
    while at < len(data):
        size = struct.unpack('>I', data[at:at + 4])[0]
        kind_ = data[at + 4:at + 8]
        body = data[at + 8:at + 8 + size]
        assert struct.unpack('>I', data[at + 8 + size:at + 12 + size])[0] == zlib.crc32(kind_ + body) & 0xFFFFFFFF
        if kind_ == b'IDAT':
            pixels += body
        at += 12 + size
    rows = zlib.decompress(pixels)
    assert len(rows) == 192 * (1 + 192 * 3)
    assert b'\xff\xff\xff' in rows  # the initials, in white
    # Accents and letters with no dots of their own still draw something.
    assert radio_stream.drawn_png({'uuid': 'x', 'name': 'Émission ኢትዮጵያ'}).startswith(b'\x89PNG')
    # The window keeps its own drawing.
    assert radio_stream.logo(station(), tmp_path)[0] == 'image/svg+xml'


def test_a_station_started_ahead_is_ready_when_it_is_played(monkeypatch):
    up = Upstream({'http://kiss.example/live': (200, {'Content-Type': 'audio/mpeg'}, [b'early', b'more'])})
    monkeypatch.setattr(radio_stream, '_session', lambda: up)
    assert radio_stream.warm_station(station()) is True
    assert radio_stream.warm_station(station()) is False  # already on its way
    mime, pieces = radio_stream.open_station(station())
    assert b''.join(pieces) == b'earlymore'
    assert len(up.asked) == 1  # the one connection, made ahead
    assert radio_stream._warm == {}


def test_a_warm_up_for_another_station_lets_the_first_go(monkeypatch):
    closed = []

    class Up(Upstream):
        def get(self, url, **k):
            reply = super().get(url, **k)
            reply.close = lambda url=url: closed.append(url)
            return reply

    up = Up({
        'http://kiss.example/live': (200, {'Content-Type': 'audio/mpeg'}, [b'kiss']),
        'http://jambo.example/live': (200, {'Content-Type': 'audio/mpeg'}, [b'jambo']),
    })
    monkeypatch.setattr(radio_stream, '_session', lambda: up)
    radio_stream.warm_station(station())
    radio_stream._warm['done'].wait(5)
    other = station(uuid='22222222-2222-2222-2222-222222222222', urls=['http://jambo.example/live'])
    radio_stream.warm_station(other)
    assert 'http://kiss.example/live' in closed
    mime, pieces = radio_stream.open_station(other)
    assert b''.join(pieces) == b'jambo'


def test_a_warm_up_that_failed_is_tried_again_at_the_tap(monkeypatch):
    up = Upstream({})
    monkeypatch.setattr(radio_stream, '_session', lambda: up)
    radio_stream.warm_station(station())
    radio_stream._warm['done'].wait(5)
    up.sites['http://kiss.example/live'] = (200, {'Content-Type': 'audio/mpeg'}, [b'now'])
    mime, pieces = radio_stream.open_station(station())
    assert b''.join(pieces) == b'now'


def test_a_lists_servers_are_looked_up_ahead_once(monkeypatch):
    looked = []
    monkeypatch.setattr(socket, 'getaddrinfo', lambda host, port, **k: looked.append(host) or [(0, 0, 0, '', ('93.184.216.34', port))])
    stations = [station(urls=['https://a.example/x']), station(uuid='u2', urls=['http://b.example/y']), station(uuid='u3', urls=['https://a.example/z'])]
    radio_stream.warm_names(stations)
    for _ in range(100):
        if len(looked) >= 2:
            break
        time.sleep(0.01)
    time.sleep(0.05)
    assert sorted(looked) == ['a.example', 'b.example']
    radio_stream.warm_names(stations)
    time.sleep(0.05)
    assert len(looked) == 2  # not again for a while


# ---------------------------------------------------------------------------
# Pictures, fast
# ---------------------------------------------------------------------------

def png_size(data):
    """A PNG's width and height, after checking every part of it is whole."""

    assert data.startswith(b'\x89PNG\r\n\x1a\n')
    at, pixels = 8, b''
    while at < len(data):
        size = struct.unpack('>I', data[at:at + 4])[0]
        kind = data[at + 4:at + 8]
        body = data[at + 8:at + 8 + size]
        assert struct.unpack('>I', data[at + 8 + size:at + 12 + size])[0] == zlib.crc32(kind + body) & 0xFFFFFFFF
        if kind == b'IDAT':
            pixels += body
        at += 12 + size
    width, height, _depth, colour = struct.unpack('>IIBB', data[16:26])
    channels = {2: 3, 6: 4}[colour]
    assert len(zlib.decompress(pixels)) == height * (1 + width * channels)
    return width, height


def icon(width, height, bpp=32, pixels=None, png=None):
    """An icon file (.ico) of one picture: dots from the bottom row up (as
    icons keep them), or a PNG inside."""

    if png is not None:
        entry = png
    else:
        head = struct.pack('<IiiHHIIiiII', 40, width, height * 2, 1, bpp, 0, 0, 0, 0, 0, 0)
        entry = head + (pixels if pixels is not None else b'\x10\x20\x30\x80' * width * height) + b'\x00' * (4 * height)
    directory = struct.pack('<HHH', 0, 1, 1) + struct.pack('<BBBBHHII', width, height, 0, 0, 1, bpp, len(entry), 22)
    return directory + entry


def test_an_icon_becomes_a_png_a_phone_can_draw(monkeypatch, tmp_path):
    ico = icon(2, 2)
    up = Upstream({'https://kiss.example/favicon.ico': (200, {'Content-Type': 'image/x-icon'}, [ico])})
    monkeypatch.setattr(radio_stream, '_session', lambda: up)
    s = station(favicon='https://kiss.example/favicon.ico')
    assert radio_stream.logo(s, tmp_path) == ('image/x-icon', ico)  # the window draws it as it is
    kind, data = radio_stream.logo(s, tmp_path, raster=True)
    assert kind == 'image/png' and png_size(data) == (128, 128)  # made bigger by whole dots, still sharp
    # An icon with a PNG inside gives that PNG; one of 256 colours cannot be made one.
    inner = radio_stream.drawn_png(station(), 48)
    assert radio_stream._ico_png(icon(48, 48, png=inner)) == inner
    assert radio_stream._ico_png(icon(2, 2, bpp=8, pixels=b'\x00' * 4)) is None
    assert radio_stream._ico_png(b'\x00\x00\x01\x00\xff') is None


def test_a_kept_picture_is_given_from_the_disk_without_looking_the_station_up(monkeypatch, tmp_path):
    import asyncio

    from dannify.routes import radio as radio_routes

    png = b'\x89PNG\r\n\x1a\n' + b'1' * 20
    up = Upstream({'https://kiss.example/logo.png': (200, {'Content-Type': 'image/png'}, [png])})
    monkeypatch.setattr(radio_stream, '_session', lambda: up)
    monkeypatch.setattr(radio_routes.state, 'data_dir', str(tmp_path))
    keep = tmp_path / 'radio-logos'
    radio_stream.logo(station(favicon='https://kiss.example/logo.png'), keep)
    assert radio_stream.kept_logo(U1, keep) == ('image/png', png)

    def never(uuid):
        raise AssertionError('looked up')

    monkeypatch.setattr(radio, 'known', never)
    reply = asyncio.run(radio_routes.radio_logo_endpoint(U1, 0, '', ''))
    assert reply.body == png and 'immutable' in reply.headers['cache-control']
    # One drawn because its own could not be fetched just now is asked again soon.
    other = station(uuid='22222222-2222-2222-2222-222222222222', favicon='https://kiss.example/gone.png')
    monkeypatch.setattr(radio, 'known', lambda uuid: other)
    reply = asyncio.run(radio_routes.radio_logo_endpoint(other['uuid'], 0, '', ''))
    assert reply.media_type == 'image/svg+xml' and reply.headers['cache-control'] == 'max-age=3600'


def test_the_first_pictures_of_a_list_are_fetched_as_it_goes_out(monkeypatch, tmp_path):
    class RightAway:
        def submit(self, fn, *args):
            fn(*args)

    monkeypatch.setattr(radio_stream, '_logo_pool', RightAway())
    radio_stream._logo_asked.clear()
    pictures = {
        f'https://p.example/{n}.png': (200, {'Content-Type': 'image/png'}, [b'\x89PNG\r\n\x1a\n' + bytes([n])])
        for n in range(5)
    }
    up = Upstream(pictures)
    monkeypatch.setattr(radio_stream, '_session', lambda: up)
    stations = [
        station(uuid=f'{n}' * 8 + '-1111-1111-1111-111111111111', favicon=f'https://p.example/{n}.png') for n in range(5)
    ]
    stations.insert(1, station(uuid='99999999-1111-1111-1111-111111111111', favicon=''))  # nothing to fetch
    assert radio_stream.warm_logos(stations, tmp_path, most=3) == 2
    assert radio_stream.kept_logo(stations[0]['uuid'], tmp_path) and radio_stream.kept_logo(stations[2]['uuid'], tmp_path)
    assert radio_stream.kept_logo(stations[3]['uuid'], tmp_path) is None
    asked = len(up.asked)
    assert radio_stream.warm_logos(stations, tmp_path, most=3) == 0 and len(up.asked) == asked  # kept: not again
    assert radio_stream.warm_logos(stations, None) == 0  # nowhere to keep them


# ---------------------------------------------------------------------------
# A link someone gives ("Add a station")
# ---------------------------------------------------------------------------

def test_a_stream_link_says_what_it_is(monkeypatch):
    up = Upstream({'http://kiss.example/live': (200, {
        'Content-Type': 'audio/mpeg', 'icy-name': 'Kiss 100', 'icy-genre': 'Pop, Hits', 'icy-br': '128,128',
        'icy-url': 'https://kiss.example',
    }, [b'ID3' + b'\x00' * 100])})
    monkeypatch.setattr(radio_stream, '_session', lambda: up)
    got = radio_stream.probe(' http://kiss.example/live ')
    assert got == {
        'url': 'http://kiss.example/live', 'name': 'Kiss 100', 'genre': 'Pop', 'bitrate': 128, 'codec': 'MP3',
        'hls': False, 'homepage': 'https://kiss.example', 'uuid': radio.mine_id('http://kiss.example/live'),
    }
    assert got['uuid'].startswith('my-') and radio.mine(got['uuid'], got['url'])['urls'] == [got['url']]


def test_a_streams_own_name_is_read_whatever_it_was_sent_as(monkeypatch):
    sent = 'Mädchen FM'.encode('utf-8').decode('latin-1')
    up = Upstream({
        'http://a.example/live': (200, {'Content-Type': 'audio/aacp', 'icy-name': sent}, [b'\xff\xf1' + b'\x00' * 50]),
        'http://b.example/live': (200, {'Content-Type': 'audio/mpeg', 'icy-name': 'Unspecified name'}, [b'ID3x']),
    })
    monkeypatch.setattr(radio_stream, '_session', lambda: up)
    got = radio_stream.probe('http://a.example/live')
    assert got['name'] == 'Mädchen FM' and got['codec'] == 'AAC'
    assert radio_stream.probe('http://b.example/live')['name'] == ''  # no name at all


def test_a_playlist_link_and_an_hls_link_are_kept_as_given(monkeypatch):
    up = Upstream({
        'http://kiss.example/listen.pls': (200, {'Content-Type': 'audio/x-scpls'}, [b'[playlist]\nFile1=http://kiss.example/s\n']),
        'http://kiss.example/s': (200, {'Content-Type': 'audio/mpeg', 'icy-name': 'Kiss'}, [b'ID3...']),
        'https://h.example/live.m3u8': (
            200, {'Content-Type': 'application/vnd.apple.mpegurl'}, [b'#EXTM3U\n#EXT-X-TARGETDURATION:6\ns1.aac\n'],
        ),
    })
    monkeypatch.setattr(radio_stream, '_session', lambda: up)
    got = radio_stream.probe('http://kiss.example/listen.pls')
    assert got['url'] == 'http://kiss.example/listen.pls' and got['name'] == 'Kiss'  # the playlist may move its servers
    assert radio_stream.probe('https://h.example/live.m3u8')['hls'] is True


PAGE = b'''<html><head><title>Kiss 100 &amp; More</title>
  <link rel="icon" href="/favicon.png"><script src="/app.js"></script></head>
  <body><a href="/about">About</a>
  <script>var player = {"art": "https:\\/\\/cdn.example\\/cover.png", "stream": "https:\\/\\/cdn.example\\/kiss\\/live.mp3"};</script>
  <audio src="/listen"></audio></body></html>'''


def test_a_stations_own_page_has_its_stream_found_in_it(monkeypatch):
    up = Upstream({
        'https://kiss.example/player': (200, {'Content-Type': 'text/html; charset=utf-8'}, [PAGE]),
        'https://cdn.example/kiss/live.mp3': (200, {'Content-Type': 'audio/mpeg'}, [b'ID3...']),
    })
    monkeypatch.setattr(radio_stream, '_session', lambda: up)
    got = radio_stream.probe('https://kiss.example/player')
    assert got['url'] == 'https://cdn.example/kiss/live.mp3' and got['uuid'] == radio.mine_id(got['url'])
    assert got['name'] == 'Kiss 100 & More' and got['homepage'] == 'https://kiss.example/player'
    # The likeliest first: an address ending as a stream does, then "listen".
    assert radio_stream.page_streams(PAGE, 'https://kiss.example/player') == [
        'https://cdn.example/kiss/live.mp3', 'https://kiss.example/listen',
    ]


def test_a_page_whose_only_stream_is_on_a_private_network_finds_nothing(monkeypatch):
    def lookup(host, port, **k):
        return [(0, 0, 0, '', ('10.0.0.5' if host == 'inside.example' else '93.184.216.34', port))]

    monkeypatch.setattr(socket, 'getaddrinfo', lookup)
    up = Upstream({
        'https://kiss.example/': (200, {'Content-Type': 'text/html'}, [b'<audio src="http://inside.example/live.mp3"></audio>']),
        'http://inside.example/live.mp3': (200, {'Content-Type': 'audio/mpeg'}, [b'ID3']),
    })
    monkeypatch.setattr(radio_stream, '_session', lambda: up)
    with pytest.raises(radio_stream.StreamError) as err:
        radio_stream.probe('https://kiss.example/')
    assert err.value.reason == 'not_audio'
    assert all(url != 'http://inside.example/live.mp3' for url, _ in up.asked)  # never fetched


@pytest.mark.parametrize('link, reason', [
    ('ftp://kiss.example/live', 'not_web'),
    ('javascript:alert(1)', 'not_web'),
    ('kiss.example/live', 'not_web'),
    ('http://router.example/live', 'refused'),
    ('http://kiss.example/cover.png', 'not_audio'),
    ('http://kiss.example/data', 'not_audio'),
    ('http://kiss.example/quiet', 'no_sound'),
    ('http://kiss.example/nothing', 'not_audio'),
])
def test_a_link_that_does_not_play_says_why(monkeypatch, link, reason):
    def lookup(host, port, **k):
        return [(0, 0, 0, '', ('192.168.1.1' if host == 'router.example' else '93.184.216.34', port))]

    monkeypatch.setattr(socket, 'getaddrinfo', lookup)
    up = Upstream({
        'http://kiss.example/cover.png': (200, {'Content-Type': 'image/png'}, [b'\x89PNG']),
        'http://kiss.example/data': (200, {'Content-Type': 'application/octet-stream'}, [b'not sound at all' * 10]),
        'http://kiss.example/quiet': (200, {'Content-Type': 'audio/mpeg'}, []),
        'http://kiss.example/nothing': (200, {'Content-Type': 'text/html'}, [b'<p>Welcome</p>']),
    })
    monkeypatch.setattr(radio_stream, '_session', lambda: up)
    with pytest.raises(radio_stream.StreamError) as err:
        radio_stream.probe(link)
    assert err.value.reason == reason


def test_sound_that_does_not_say_what_it_is_is_heard_by_its_first_bytes():
    frame = b'\xff\xfb\x90\x00' + b'\x00' * 413
    assert radio_stream._sounds('application/octet-stream', frame * 3)
    assert radio_stream._sounds('', b'OggS\x00\x02')
    assert not radio_stream._sounds('application/octet-stream', b'\xff\xfb' + b'\x00' * 5000)  # one frame is chance
    assert not radio_stream._sounds('text/plain', b'ID3')

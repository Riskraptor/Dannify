"""The full extractor (yt-dlp) hands the player an audio FILE, never a playlist
of pieces (HLS, an .m3u8). The player is sent the address's bytes as they are:
a playlist's text played nothing, and the address was kept, so the song went
on failing rather than being looked up again. Some YouTube clients now offer
only playlists for a song. Nothing here reaches the network."""

from __future__ import annotations

import pytest

from dannify import streaming

HLS = {'format_id': '233', 'protocol': 'm3u8_native', 'acodec': 'mp4a.40.5', 'ext': 'mp4',
       'abr': 48, 'url': 'https://manifest.googlevideo.com/api/manifest/hls_playlist/x.m3u8'}
FILE = {'format_id': '140', 'protocol': 'https', 'acodec': 'mp4a.40.2', 'ext': 'm4a',
        'abr': 129, 'url': 'https://rr1.googlevideo.com/videoplayback?itag=140'}
OPUS = {'format_id': '251', 'protocol': 'https', 'acodec': 'opus', 'ext': 'webm',
        'abr': 140, 'url': 'https://rr1.googlevideo.com/videoplayback?itag=251'}


def _extractor(monkeypatch, info):
    asked = []

    class FakeYDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def extract_info(self, url, download=False):
            return dict(info)

    monkeypatch.setattr(streaming.yt_dlp, 'YoutubeDL', FakeYDL)
    monkeypatch.setattr(streaming, '_serves', lambda url: asked.append(url) or True)
    return asked


def test_a_song_offered_only_as_a_playlist_is_not_taken(monkeypatch):
    asked = _extractor(monkeypatch, {'duration': 200, 'formats': [HLS]})
    assert streaming._extract_with('aaaaaaaaaaa', ['web_embedded']) is None
    assert asked == [], 'a playlist is not even tried'


def test_a_playlist_chosen_by_the_extractor_is_passed_over_for_a_file(monkeypatch):
    # yt-dlp's own pick (info['url']) was the playlist; a file was offered too.
    _extractor(monkeypatch, {'duration': 200, 'formats': [HLS, OPUS, FILE], **HLS})
    got = streaming._extract_with('aaaaaaaaaaa', ['web_embedded'])
    assert got['url'] == FILE['url']
    assert got['acodec'] == 'mp4a.40.2' and got['ext'] == 'm4a'


def test_a_file_the_extractor_chose_is_taken_as_before(monkeypatch):
    _extractor(monkeypatch, {'duration': 200, 'formats': [HLS, FILE], **OPUS})
    got = streaming._extract_with('aaaaaaaaaaa', ['web_embedded'])
    assert got['url'] == OPUS['url'] and got['acodec'] == 'opus'


@pytest.mark.parametrize('clients', [['web_music'], ['tv_simply']])
def test_the_extractor_is_asked_for_files_only(clients):
    wanted = streaming._ydl_opts(clients)['format']
    for choice in wanted.split('/'):
        assert '[protocol^=http]' in choice, choice

"""Finding lyrics by hand: what each source offers for a typed title and
artist, and keeping the one picked. Nothing here reaches the network."""

import asyncio

import pytest

from dannify import lyrics, lyrics_chosen
from dannify.routes import lyrics as lyrics_routes

TIMED = '[00:10.00] hello\n[00:15.00] it is me'


def _row(rid, title='Hello', artist='Adele', duration=296, synced=TIMED, plain='hello\nit is me'):
    return {'id': rid, 'trackName': title, 'artistName': artist, 'albumName': '25',
            'duration': duration, 'syncedLyrics': synced, 'plainLyrics': plain}


class _Req:
    def __init__(self, body):
        self._body = body

    async def json(self):
        return self._body


def test_lrclib_offers_only_this_song_closest_first(monkeypatch):
    rows = [
        _row(1, duration=310, synced='[00:11.00] hello\n[00:16.00] it is me'),
        _row(2),
        _row(3, artist='Some Cover Band', synced='[00:12.00] hello\n[00:17.00] it is me'),
        _row(4, title='Goodbye', artist='Someone'),
        _row(5, duration=420, synced='[00:12.00] hello\n[00:18.00] it is me'),  # another cut
        _row(6, title='Hello (Live)', synced='[00:13.00] hello\n[00:19.00] it is me'),
        _row(7, synced='[00:10.00] hello\n[06:00.00] it is me'),  # sung after the song ends
    ]
    monkeypatch.setattr(lyrics, '_gather_candidates', lambda title, artist: rows)
    found = lyrics.search_lrclib('Hello', 'Adele', 296)
    assert [r['id'] for r in found] == ['lrclib:2', 'lrclib:1']
    first = found[0]
    assert first['diff'] == 0 and first['lines'] == 2 and first['source'] == 'lrclib'
    assert first['synced'][0]['text'] == 'hello' and first['synced'][0]['time'] == 10.0


def test_the_same_lyrics_uploaded_twice_are_offered_once(monkeypatch):
    monkeypatch.setattr(lyrics, '_gather_candidates', lambda title, artist: [_row(1), _row(2)])
    assert len(lyrics.search_lrclib('Hello', 'Adele', 296)) == 1


def test_a_cover_is_offered_only_when_the_song_itself_is_not_there(monkeypatch):
    rows = [_row(3, artist='Some Cover Band'), _row(4, title='Goodbye', artist='Someone')]
    monkeypatch.setattr(lyrics, '_gather_candidates', lambda title, artist: rows)
    assert [r['id'] for r in lyrics.search_lrclib('Hello', 'Adele', 296)] == ['lrclib:3']
    # Of another length only: still better than nothing.
    monkeypatch.setattr(lyrics, '_gather_candidates', lambda title, artist: [_row(5, duration=420)])
    assert [r['id'] for r in lyrics.search_lrclib('Hello', 'Adele', 296)] == ['lrclib:5']


def test_words_without_timing_are_offered_too(monkeypatch):
    monkeypatch.setattr(lyrics, '_gather_candidates', lambda title, artist: [_row(5, synced='', plain='one\ntwo\nthree')])
    (only,) = lyrics.search_lrclib('Hello', 'Adele', 296)
    assert only['synced'] == [] and only['plain'] == 'one\ntwo\nthree' and only['lines'] == 3


def test_youtube_music_offers_the_recording_playing_then_others_of_this_song(monkeypatch):
    from dannify import lyrics_ytm

    monkeypatch.setattr(lyrics_ytm, 'search_songs', lambda title, artist, limit: [
        {'video_id': 'Ei8UnOPJX7w', 'title': 'Hello', 'artist': 'Adele', 'album': '25', 'duration': 296},
        {'video_id': 'BBBBBBBBBBB', 'title': 'Hello', 'artist': 'Adele', 'album': '', 'duration': 299},
        {'video_id': 'CCCCCCCCCCC', 'title': 'Somebody To Love', 'artist': 'Queen', 'album': '', 'duration': 296},
        {'video_id': 'DDDDDDDDDDD', 'title': 'Hello (Live)', 'artist': 'Adele', 'album': '', 'duration': 300},
        {'video_id': 'EEEEEEEEEEE', 'title': 'Hello', 'artist': 'Lionel Richie', 'album': '', 'duration': 296},
        {'video_id': 'FFFFFFFFFFF', 'title': 'Hello', 'artist': 'Adele', 'album': '', 'duration': 380},
    ])
    asked = []

    def ytm(video_id):
        asked.append(video_id)
        return lyrics.Lyrics(synced=f'[00:01.00] {video_id}', about={'source': 'ytm', 'credit': 'Musixmatch'})

    monkeypatch.setattr(lyrics, '_fetch_ytm', ytm)
    found = lyrics.search_ytm('Hello', 'Adele', 'Ei8UnOPJX7w', 296)
    assert [r['id'] for r in found] == ['ytm:Ei8UnOPJX7w', 'ytm:BBBBBBBBBBB']
    assert found[0]['this'] and not found[1]['this'] and found[0]['credit'] == 'Musixmatch'
    # A cover, a live take or another cut is not even asked for.
    assert asked == ['Ei8UnOPJX7w', 'BBBBBBBBBBB']


def test_a_result_is_asked_for_again_by_its_id(monkeypatch):
    monkeypatch.setattr(lyrics, '_get_json', lambda url, params: _row(7) if url.endswith('/get/7') else None)
    monkeypatch.setattr(lyrics, '_fetch_ytm', lambda video_id: lyrics.Lyrics(plain='words', about={'source': 'ytm'}))
    assert lyrics.fetch_by_id('lrclib:7').synced == TIMED
    assert lyrics.fetch_by_id('ytm:Ei8UnOPJX7w').plain == 'words'
    assert lyrics.fetch_by_id('lrclib:nope') is None
    assert lyrics.fetch_by_id('elsewhere:1') is None


def test_lyrics_picked_for_a_streamed_song_are_its_own_until_cleared(monkeypatch, tmp_path):
    lyrics_chosen.init(tmp_path)
    monkeypatch.setattr(lyrics, 'fetch_by_id', lambda rid: lyrics.Lyrics(synced=TIMED, about={'source': 'ytm', 'credit': 'LyricFind'}))
    out = asyncio.run(lyrics_routes.lyrics_choose_endpoint(_Req({'id': 'ytm:Ei8UnOPJX7w', 'title': 'Hello', 'artist': 'Adele, Someone'})))
    assert out == {'chosen': True}
    monkeypatch.setattr(lyrics, 'fetch_structured', lambda *a, **k: pytest.fail('the sources are not asked'))
    shown = asyncio.run(lyrics_routes.lyrics_endpoint(
        file='', url='', title='Hello', artist='Adele', album='', duration=296, refresh=1, video_id=''))
    assert shown['synced'][0]['text'] == 'hello'
    assert shown['source'] == {'name': 'ytm', 'credit': 'LyricFind', 'picked': True}
    # As after a restart.
    lyrics_chosen.init(tmp_path)
    assert lyrics_chosen.get('Hello', 'Adele')['source'] == 'ytm'
    asyncio.run(lyrics_routes.lyrics_choose_endpoint(_Req({'clear': True, 'title': 'Hello', 'artist': 'Adele'})))
    assert lyrics_chosen.get('Hello', 'Adele') is None


def test_a_version_picked_from_the_list_takes_over_from_a_search(monkeypatch, tmp_path):
    lyrics_chosen.init(tmp_path)
    from dannify import lyrics_offsets

    lyrics_offsets.init(tmp_path)
    lyrics_chosen.put('Hello', 'Adele', TIMED, 'lrclib')
    asyncio.run(lyrics_routes.lyrics_offset_endpoint(_Req({'title': 'Hello', 'artist': 'Adele', 'version': 1})))
    assert lyrics_chosen.get('Hello', 'Adele') is None


def test_nothing_found_by_that_id_is_said(monkeypatch, tmp_path):
    lyrics_chosen.init(tmp_path)
    monkeypatch.setattr(lyrics, 'fetch_by_id', lambda rid: None)
    with pytest.raises(lyrics_routes.HTTPException) as e:
        asyncio.run(lyrics_routes.lyrics_choose_endpoint(_Req({'id': 'lrclib:1', 'title': 'Hello', 'artist': 'Adele'})))
    assert e.value.status_code == 404


def test_the_store_keeps_the_newest_and_refuses_what_is_not_lyrics(tmp_path, monkeypatch):
    lyrics_chosen.init(tmp_path)
    monkeypatch.setattr(lyrics_chosen, 'LIMIT', 2)
    for name in ('one', 'two', 'three'):
        assert lyrics_chosen.put(name, 'Artist', TIMED, 'lrclib')
    assert lyrics_chosen.get('one', 'Artist') is None and lyrics_chosen.get('three', 'Artist')
    assert not lyrics_chosen.put('big', 'Artist', 'x' * (lyrics_chosen.MAX_TEXT + 1), 'lrclib')
    assert not lyrics_chosen.put('', 'Artist', TIMED, 'lrclib')


def test_every_result_says_how_sure_it_is_on_one_scale():
    sure = lambda **k: lyrics.match_score(**{  # noqa: E731
        'title': 'Hello', 'artist': 'Adele', 'length': 296, 'synced': TIMED + '\n[00:20.00] three',
        'want_title': 'Hello', 'want_artist': 'Adele', 'want_duration': 296, **k})
    best = sure()
    assert best >= 80
    assert sure(this=True) >= best - 5, 'the recording itself is as sure as it gets'
    assert sure(length=330) < best, 'another length'
    assert sure(title='Hello (Live)') < best - 25, 'a live take of an original'
    assert sure(artist='Some Cover Band') < best - 15
    assert sure(synced='') < best, 'words alone'
    assert sure(synced='[00:10.00] a\n[02:00.00] b\n[09:00.00] c') < best - 20, 'sung after the song is over'
    assert 0 <= sure(title='Goodbye', artist='Nobody', length=600, synced='') <= 40


def test_results_carry_their_score(monkeypatch):
    other = _row(1, duration=310, synced='[00:11.00] hello\n[00:16.00] it is me')
    monkeypatch.setattr(lyrics, '_gather_candidates', lambda title, artist: [_row(2), other])
    found = lyrics.search_lrclib('Hello', 'Adele', 296)
    assert found[0]['match'] > found[1]['match'] > 0

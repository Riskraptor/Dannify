"""The lookup with the extra sources (lyrics.py with lyrics_more.py and
lyrics_checks.py): which source is asked when, what is shown for the songs
that went wrong before, and that switching the extras off gives the lookup
as it was. Every source answers from recorded fixtures (tests/fixtures/
lyrics_cases.json); nothing here reaches the network."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from pathlib import Path

import pytest

from dannify import lyrics, lyrics_more, lyrics_ytm

CASES = json.loads((Path(__file__).parent / 'fixtures' / 'lyrics_cases.json').read_text(encoding='utf-8'))


@pytest.fixture(autouse=True)
def _quiet(monkeypatch):
    def nowhere(*a, **k):
        raise AssertionError('no network in tests')

    monkeypatch.setattr(lyrics_more._session, 'get', nowhere)
    monkeypatch.setattr(lyrics._session, 'get', nowhere)
    monkeypatch.setattr(lyrics, '_persist_cache', lambda: None)
    monkeypatch.setattr(lyrics, '_lrclib_quiet_until', 0.0)
    lyrics_more._quiet_until.clear()
    lyrics.clear_cache()
    with lyrics._lyrics_cache_lock:
        lyrics._ytm_cache.clear()
        lyrics._more_found.clear()
    yield
    lyrics.clear_cache()


def install(monkeypatch, name, extras=lyrics_more.SOURCES, sources=None, slow=None, fail=None):
    """Answer for case *name*, from its recorded sources. Returns the song
    and the names of the sources asked, in order."""

    case = CASES[name]
    recorded = dict(case['sources'])
    if 'lrcred_album' in recorded:
        recorded['lrcred'] = recorded.pop('lrcred_album')
    if sources is not None:
        recorded = {k: v for k, v in recorded.items() if k in sources}
    asked: list[str] = []
    lock = threading.Lock()

    def note(source):
        with lock:
            asked.append(source)

    def ytm(video_id):
        note('ytm')
        s = recorded.get('ytm')
        if not s:
            return None
        return lyrics.Lyrics(plain=s.get('plain'), synced=s.get('synced'), about={'source': 'ytm', 'credit': s.get('credit') or ''})

    def lrclib(song):
        note('lrclib')
        s = recorded.get('lrclib')
        if not s:
            return None, False
        found = lyrics.Lyrics(plain=s.get('plain'), synced=s.get('synced'))
        found.about = {'source': 'lrclib', 'length': float(s.get('length') or 0), 'title': s.get('title') or ''}
        return found, bool(s.get('strong'))

    def provider(source):
        def ask(song):
            note(source)
            if fail and source in fail:
                raise fail[source]
            if slow and source in slow:
                time.sleep(slow[source])
            s = recorded.get(source)
            if not s:
                return None
            return lyrics_more.Found(source, s['synced'], None, float(s.get('length') or 0), s.get('title') or '', '', bool(s.get('words')))

        return ask

    monkeypatch.setattr(lyrics, '_fetch_ytm', ytm)
    monkeypatch.setattr(lyrics, '_fetch_lrclib_ranked', lrclib)
    for source in lyrics_more.SOURCES:
        monkeypatch.setitem(lyrics_more.PROVIDERS, source, provider(source))
    kind = 'MUSIC_VIDEO_TYPE_OMV' if case['video'] else 'MUSIC_VIDEO_TYPE_ATV'
    monkeypatch.setattr(lyrics_ytm, 'video_type', lambda video_id: kind)
    monkeypatch.setattr(lyrics, '_extras', tuple(extras))
    song = dict(case['song'], video_id=case['video_id'])
    return song, asked


def words_of(found) -> bool:
    lines = lyrics.parse_lrc(found.synced)
    return bool(lines) and sum(1 for line in lines if line.get('words')) >= 0.5 * len(lines)


# --- The songs that went wrong --------------------------------------------------

@pytest.mark.parametrize(('name', 'source', 'words', 'before'), [
    # YouTube Music's tab and LRCLIB's exact match both carried another song.
    ('jeje', 'lrcred', True, 'lrclib'),
    # LRCLIB's text salted with Cyrillic look-alikes, its lines drifting.
    ('achii', 'lrcred', False, 'lrclib'),
    # LRCLIB matched a cut 3 s shorter: every line 2 s early.
    ('ninanoki', 'lrcred', False, 'lrclib'),
    # LRCLIB's exact match is the original's words for the remix.
    ('calm_down', 'lrcred', True, 'ytm'),
    # A music video: Apple's album timing runs 40 s off its intro.
    ('in_da_club', 'lrclib', False, 'lrclib'),
    # YouTube Music 3.3 s late against everything else.
    ('last_last', 'lrcred', True, 'ytm'),
])
def test_the_songs_that_went_wrong_now_get_the_right_lyrics(monkeypatch, name, source, words, before):
    song, asked = install(monkeypatch, name)
    found = lyrics.fetch(song, ['lrclib'])
    assert (found.about or {}).get('source') == source
    assert words_of(found) is words
    expected = CASES[name]['sources'][source if name != 'in_da_club' else 'lrclib']['synced']
    shown = [(round(line['time'], 1), line['text']) for line in lyrics.parse_lrc(found.synced) if line['text']]
    assert shown == [(round(line['time'], 1), line['text']) for line in lyrics.parse_lrc(expected) if line['text']]
    # And with the extra sources off, it is what it was.
    lyrics.clear_cache()
    song, asked = install(monkeypatch, name, extras=())
    old = lyrics.fetch(song, ['lrclib'])
    assert ((old.about or {}).get('source') or 'lrclib') == before
    assert set(asked) <= {'ytm', 'lrclib'}


def test_with_the_extra_sources_off_the_choice_is_youtube_music_s_and_lrclib_s_as_before(monkeypatch):
    for name in CASES:
        lyrics.clear_cache()
        song, asked = install(monkeypatch, name, extras=())
        case = CASES[name]
        yt = case['sources'].get('ytm')
        lr = case['sources'].get('lrclib')
        expected = lyrics.choose(
            lyrics.Lyrics(plain=lr.get('plain'), synced=lr.get('synced')) if lr else None,
            bool(lr and lr.get('strong')),
            lyrics.Lyrics(plain=yt.get('plain'), synced=yt.get('synced')) if yt else None,
            case['song']['duration'],
        )
        found = lyrics.fetch(song, ['lrclib'])
        assert (found.synced, found.plain) == (expected.synced, expected.plain), name
        assert 'lrcred' not in asked and 'kugou' not in asked and 'qq' not in asked


# --- Who is asked when ------------------------------------------------------------

def test_kugou_is_asked_only_when_nothing_word_timed_was_found(monkeypatch):
    # Apple's word timing, vouched for by YouTube Music: nothing more to ask.
    song, asked = install(monkeypatch, 'blinding_lights')
    found = lyrics.fetch(song, ['lrclib'])
    assert found.about['source'] == 'lrcred' and words_of(found)
    assert 'kugou' not in asked and 'qq' not in asked
    # lrc.red timed line by line only: KuGou is asked, QQ Music is not.
    lyrics.clear_cache()
    song, asked = install(monkeypatch, 'huu_mwaka')
    found = lyrics.fetch(song, ['lrclib'])
    assert 'kugou' in asked and 'qq' not in asked
    assert found.about['source'] == 'ytm'


def test_qq_is_asked_when_word_timing_has_nothing_to_vouch_for_it(monkeypatch):
    song, asked = install(monkeypatch, 'jeje')
    lyrics.fetch(song, ['lrclib'])
    assert asked.index('kugou') < asked.index('qq'), 'KuGou first, then QQ Music'
    lyrics.clear_cache()
    song, asked = install(monkeypatch, 'calm_down')
    lyrics.fetch(song, ['lrclib'])
    assert 'qq' not in asked


def test_each_extra_source_can_be_switched_off_on_its_own(monkeypatch):
    song, asked = install(monkeypatch, 'calm_down', extras=('kugou', 'qq'))
    found = lyrics.fetch(song, ['lrclib'])
    assert 'lrcred' not in asked
    assert found.about['source'] == 'kugou' and words_of(found)


def test_a_failing_source_never_breaks_the_lyrics(monkeypatch):
    song, asked = install(
        monkeypatch, 'calm_down',
        fail={'lrcred': lyrics_more.Trouble('lrc.red down'), 'kugou': ValueError('odd answer'), 'qq': RuntimeError('boom')},
    )
    found = lyrics.fetch(song, ['lrclib'])
    assert found.about['source'] == 'ytm'


def test_nothing_found_while_a_source_was_unreachable_is_not_remembered(monkeypatch):
    song, asked = install(monkeypatch, 'achii', sources=(), fail={'lrcred': lyrics_more.Trouble('offline')})
    assert lyrics.fetch(song, ['lrclib']) is None
    first = len(asked)
    assert lyrics.fetch(song, ['lrclib']) is None
    assert len(asked) > first, 'asked again, not served a remembered miss'


def test_a_source_that_answers_late_makes_the_lyrics_better_next_time(monkeypatch):
    monkeypatch.setattr(lyrics, '_KUGOU_BY', 0.05)
    monkeypatch.setattr(lyrics, '_OWN', 0.05)
    song, asked = install(monkeypatch, 'calm_down', extras=('kugou',), slow={'kugou': 0.4})
    first = lyrics.fetch(song, ['lrclib'])
    assert first.about['source'] == 'ytm' and not words_of(first)
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        again = lyrics.fetch(song, ['lrclib'])
        if again.about['source'] == 'kugou':
            break
        time.sleep(0.05)
    assert again.about['source'] == 'kugou' and words_of(again)


def test_a_source_that_answers_late_fills_in_where_nothing_was_found(monkeypatch):
    monkeypatch.setattr(lyrics, '_KUGOU_BY', 0.05)
    monkeypatch.setattr(lyrics, '_OWN', 0.05)
    song, asked = install(monkeypatch, 'calm_down', extras=('kugou',), sources=('kugou',), slow={'kugou': 0.4})
    assert lyrics.fetch(song, ['lrclib']) is None
    deadline = time.monotonic() + 3
    again = None
    while time.monotonic() < deadline and again is None:
        again = lyrics.fetch(song, ['lrclib'])
        time.sleep(0.05)
    assert again is not None and again.about['source'] == 'kugou'


def test_the_versions_offer_every_source(monkeypatch):
    monkeypatch.setattr(lyrics, '_gather_candidates', lambda title, artist: [])
    song, asked = install(monkeypatch, 'calm_down')
    sources = [v.about['source'] for v in lyrics.fetch_all_versions(song)]
    assert sources == ['lrcred', 'ytm'], 'what is shown comes first'
    lyrics.clear_cache()
    song, asked = install(monkeypatch, 'huu_mwaka')
    versions = lyrics.fetch_all_versions(song)
    assert [v.about['source'] for v in versions] == ['ytm', 'lrcred']
    assert versions[1].about['credit'] == 'Apple Music'


# --- The credit, the setting, the cache ------------------------------------------

def test_the_credit_says_whose_lyrics_they_are():
    def credit(source):
        return lyrics.source_of(lyrics.Lyrics(synced='[00:01.00]a', about={'source': source}))

    assert credit('lrcred') == {'name': 'lrcred', 'credit': 'Apple Music', 'via': 'lrc.red'}
    assert credit('kugou') == {'name': 'kugou', 'credit': 'KuGou'}
    assert credit('qq') == {'name': 'qq', 'credit': 'QQ Music'}
    assert credit('lrclib') == {'name': 'lrclib', 'credit': ''}


def test_the_credit_survives_a_restart(tmp_path, monkeypatch):
    monkeypatch.setattr(lyrics, '_cache_path', tmp_path / 'lyrics_cache.json')
    kept = lyrics._kept(lyrics.Lyrics(synced='[00:01.00]a', about={'source': 'lrcred', 'credit': 'Apple Music'}))
    (tmp_path / 'lyrics_cache.json').write_text(json.dumps({'someone|a song': kept}), encoding='utf-8')
    lyrics.init_cache(tmp_path)
    back = lyrics._lyrics_cache['someone|a song']
    assert lyrics.source_of(back)['via'] == 'lrc.red'


def test_only_sources_there_are_can_be_switched_on(monkeypatch):
    monkeypatch.setattr(lyrics, '_extras', ())
    assert lyrics.set_extra_sources(['qq', 'netease', 'lrcred', 'qq']) == ('lrcred', 'qq')
    assert lyrics.set_extra_sources('lrcred') == ()
    assert lyrics.set_extra_sources(None) == ()


def test_all_extra_sources_are_on_by_default_and_saved_as_switched(monkeypatch, tmp_path):
    from dannify.routes import settings as settings_routes
    from dannify.routes.common import DEFAULT_SETTINGS, state

    assert DEFAULT_SETTINGS['lyrics_extra_sources'] == ['lrcred', 'kugou', 'qq']
    monkeypatch.setattr(lyrics, '_extras', ())
    monkeypatch.setattr(state, 'settings', dict(DEFAULT_SETTINGS))
    monkeypatch.setattr(state, 'settings_path', None)
    monkeypatch.setattr(state, 'downloader', None)

    class Req:
        async def json(self):
            return {'lyrics_extra_sources': ['kugou', 'bogus']}

    out = asyncio.run(settings_routes.update_settings_endpoint(Req()))
    assert out['lyrics_extra_sources'] == ['kugou']
    assert lyrics.extra_sources() == ('kugou',)


def test_switching_sources_looks_the_song_up_again(monkeypatch):
    song, asked = install(monkeypatch, 'calm_down', extras=())
    lyrics.fetch(song, ['lrclib'])
    lyrics.fetch(song, ['lrclib'])
    assert asked.count('lrclib') == 1, 'kept'
    monkeypatch.setattr(lyrics, '_extras', ('lrcred',))
    found = lyrics.fetch(song, ['lrclib'])
    assert asked.count('lrclib') == 2 and found.about['source'] == 'lrcred'


def test_a_music_video_is_known_from_youtube_music_or_by_having_no_album(monkeypatch):
    monkeypatch.setattr(lyrics_ytm, 'video_type', lambda v: 'MUSIC_VIDEO_TYPE_OMV')
    assert lyrics._is_video({'album_name': 'An Album'}, 'abcdefghijk')
    monkeypatch.setattr(lyrics_ytm, 'video_type', lambda v: 'MUSIC_VIDEO_TYPE_ATV')
    assert not lyrics._is_video({'album_name': ''}, 'abcdefghijk')
    monkeypatch.setattr(lyrics_ytm, 'video_type', lambda v: '')
    assert lyrics._is_video({'album_name': ''}, 'abcdefghijk')
    assert not lyrics._is_video({'album_name': 'An Album'}, 'abcdefghijk')
    assert not lyrics._is_video({'album_name': ''}, '')


# --- LRCLIB: one request, not five -------------------------------------------------

class _Reply:
    def __init__(self, status, body=None, headers=None):
        self.status_code = status
        self._body = body
        self.headers = headers or {}

    def json(self):
        return self._body


SONG = {'name': 'A Song', 'artists': ['Someone'], 'duration': 200}
ROW = {'id': 1, 'trackName': 'A Song', 'artistName': 'Someone', 'albumName': '', 'duration': 200,
       'syncedLyrics': '[00:01.00]one\n[00:02.00]two\n[00:03.00]three', 'plainLyrics': 'one'}


def test_lrclib_s_exact_match_is_asked_first_and_its_search_only_on_a_miss(monkeypatch):
    calls = []

    def hit(url, params=None, timeout=None):
        calls.append(url)
        return _Reply(200, dict(ROW)) if url.endswith('/get') else _Reply(200, [dict(ROW)])

    monkeypatch.setattr(lyrics._session, 'get', hit)
    found, strong = lyrics._fetch_lrclib_ranked(dict(SONG))
    assert strong and found.about['length'] == 200 and found.about['title'] == 'A Song'
    assert calls == [lyrics.LRCLIB_BASE + '/get']

    calls.clear()

    def miss(url, params=None, timeout=None):
        calls.append(url)
        return _Reply(404) if url.endswith('/get') else _Reply(200, [dict(ROW)])

    monkeypatch.setattr(lyrics._session, 'get', miss)
    found, strong = lyrics._fetch_lrclib_ranked(dict(SONG))
    assert found.synced and calls[0].endswith('/get') and len(calls) > 1


def test_lrclib_is_not_searched_when_its_exact_lookup_could_not_be_reached(monkeypatch):
    calls = []

    def down(url, params=None, timeout=None):
        calls.append(url)
        return _Reply(503)

    monkeypatch.setattr(lyrics._session, 'get', down)
    assert lyrics._fetch_lrclib_ranked(dict(SONG)) == (None, False)
    assert len(calls) == 1


def test_lrclib_s_retry_after_is_honoured(monkeypatch):
    calls = []

    def busy(url, params=None, timeout=None):
        calls.append(url)
        return _Reply(429, headers={'Retry-After': '60'})

    monkeypatch.setattr(lyrics._session, 'get', busy)
    monkeypatch.setattr(lyrics, '_extras', ())
    assert lyrics.fetch(dict(SONG), ['lrclib']) is None
    asked = len(calls)
    assert lyrics.fetch(dict(SONG), ['lrclib']) is None
    assert len(calls) == asked, 'not asked again while it asked to wait'
    assert lyrics._cache_key(SONG) not in lyrics._lyrics_cache, 'a wait is not "no lyrics"'

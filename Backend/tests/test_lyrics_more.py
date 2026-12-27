"""The extra lyrics sources (lyrics_more.py): their formats, read into
Dannify's LRC, and their lookups, against answers shaped as the services
give them (recorded; the words are made up). Nothing here reaches the
network."""

from __future__ import annotations

import base64
import json
import zlib

import pytest

from dannify import lyrics, lyrics_more as more


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def nowhere(*a, **k):
        raise AssertionError('no network in tests')

    monkeypatch.setattr(more._session, 'get', nowhere)
    more._quiet_until.clear()
    yield
    more._quiet_until.clear()


class _Reply:
    def __init__(self, status=200, body='', headers=None):
        self.status_code = status
        self.text = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
        self.headers = headers or {}


def _serve(monkeypatch, routes):
    """Answer each URL (by the first route it starts with) and record it."""

    asked = []

    def get(url, params=None, headers=None, timeout=None):
        asked.append((url, dict(params or {})))
        for prefix, reply in routes:
            if url.startswith(prefix):
                return reply(url, params or {}) if callable(reply) else reply
        raise AssertionError(f'unexpected request {url}')

    monkeypatch.setattr(more._session, 'get', get)
    return asked


# --- Apple Music's TTML (lrc.red) ---------------------------------------------

TTML_WORDS = (
    '<tt xmlns="http://www.w3.org/ns/ttml" xmlns:lrc="http://lrc.red/lyric-ttml-internal" '
    'xmlns:ttm="http://www.w3.org/ns/ttml#metadata" lrc:timing="Word" xml:lang="en"><head><metadata>'
    '<ttm:agent type="person" xml:id="v1"/></metadata></head>'
    '<body dur="3:59.318" ttm:agent="v1"><div begin="8.926" end="53.900" lrc:songPart="Verse">'
    '<p begin="8.926" end="10.067" lrc:key="L1" ttm:agent="v1"><span begin="8.926" end="10.067">Hey</span></p>'
    '<p begin="16.063" end="17.311" lrc:key="L2"><span begin="16.063" end="16.622">Bright</span> '
    '<span begin="16.735" end="17.311">morning</span></p>'
    '<p begin="17.311" end="19.843" lrc:key="L3"><span begin="17.311" end="17.888">Sun&apos;s</span> '
    '<span begin="17.888" end="18.162">up,</span> <span begin="18.162" end="18.686">so</span><span begin="18.686" end="19.0">lo</span> '
    '<span begin="19.030" end="19.843">now</span>'
    '<span ttm:role="x-bg"><span begin="19.1" end="19.5">(ooh</span> <span begin="19.5" end="19.8">ooh)</span></span></p>'
    '</div></body></tt>'
)


def test_word_timed_ttml_becomes_enhanced_lrc_read_back_word_by_word():
    found = more.ttml_lines(TTML_WORDS)
    assert [line['text'] for line in found] == ['Hey', 'Bright morning', "Sun's up, solo now"]
    synced = more.to_lrc(found)
    lines = lyrics.parse_lrc(synced)
    assert lines[1]['time'] == pytest.approx(16.06)
    assert [w['time'] for w in lines[1]['words']] == [pytest.approx(16.06), pytest.approx(16.74)]
    assert lines[1]['end'] == pytest.approx(17.31)
    # A word sung in two parts stays one word on screen; backing vocals are not the line.
    assert ''.join(w['text'] for w in lines[2]['words']) == "Sun's up, solo now"
    assert 'ooh' not in synced
    # One word alone is a line, not word timing.
    assert 'words' not in lines[0]
    assert more.ttml_length(TTML_WORDS) == pytest.approx(239.318)


def test_line_timed_and_untimed_ttml():
    line_timed = (
        '<tt lrc:timing="Line"><body dur="2:01.5"><div>'
        '<p begin="00:01.500" end="00:04.000">First line here</p>'
        '<p begin="00:04.250" end="00:07.000">Second line<br/>goes on</p>'
        '<p begin="00:07.500" end="00:09.000">Third</p></div></body></tt>'
    )
    found = more.ttml_lines(line_timed)
    assert [(line['t'], line['text'], line['words']) for line in found] == [
        (1.5, 'First line here', []), (4.25, 'Second line goes on', []), (7.5, 'Third', []),
    ]
    untimed = '<tt lrc:timing="None"><body><div><p>Just words</p><p>More words</p></div></body></tt>'
    assert more.ttml_lines(untimed) == []
    assert more.ttml_plain(untimed) == 'Just words\nMore words'


# --- KuGou's KRC --------------------------------------------------------------

def _krc(text: str) -> str:
    """Encoded as KuGou sends it: "krc1", then the zlib stream XOR'd with its key."""

    packed = zlib.compress(text.encode('utf-8'))
    key = more._KRC_KEY
    return base64.b64encode(b'krc1' + bytes(b ^ key[i % 16] for i, b in enumerate(packed))).decode()


KRC = (
    '[id:$00000000]\n[ar:Someone]\n[ti:A Song]\n[language:eyJjb250ZW50IjpbXX0=]\n'
    '[0,2400]<0,600,0>A <600,600,0>Song <1200,600,0>- <1800,600,0>Someone\n'
    '[34660,7760]<0,2470,0>Look <2470,180,0>if <2650,170,0>you <2820,1870,0>had\n'
    '[43970,3450]<0,200,0>To <200,90,0>seize <290,450,0>every<740,300,0>thing\n'
    '[48000,1500]<0,1500,0>Oh\n'
)


def test_krc_is_decoded_and_its_word_times_count_from_the_line():
    text = more.krc_decode(_krc(KRC))
    assert text.startswith('[id:')
    lines = more.strip_credits(more.krc_lines(text), 'A Song')
    assert [line['text'] for line in lines] == ['Look if you had', 'To seize everything', 'Oh']
    first = lines[0]
    assert [round(t, 2) for t, _w in first['words']] == [34.66, 37.13, 37.31, 37.48]
    assert first['end'] == pytest.approx(34.66 + 2.82 + 1.87)
    parsed = lyrics.parse_lrc(more.to_lrc(lines))
    assert ''.join(w['text'] for w in parsed[1]['words']) == 'To seize everything'
    assert 'words' not in parsed[2]


# --- QQ Music's LRC and the credits in it ---------------------------------------

QQ_LYRIC = (
    '[ti:A Song]\n[ar:Someone]\n[00:00.00]A Song (Explicit) - Someone\n'
    '[00:01.20]词：Writer One\n[00:02.10]曲：Writer Two\n[00:03.00]Producer: Big Name\n'
    '[00:12.83]Here&apos;s the first line\n[00:16.18]Guest Singer：\n[00:17.00]Then the second &amp; more\n'
    '[00:20.00]And a third\n'
)


def test_qq_lyrics_lose_their_credits_and_who_sings_next():
    lines = more.strip_credits(more.lrc_lines(__import__('html').unescape(QQ_LYRIC)), 'A Song')
    assert [line['text'] for line in lines] == ["Here's the first line", 'Then the second & more', 'And a third']


def test_instrumental_placeholders_are_no_lyrics():
    assert more.placeholder([{'t': 0.0, 'text': '此歌曲为没有填词的纯音乐，请您欣赏', 'words': []}])
    assert not more.placeholder([{'t': 0.0, 'text': 'A real line', 'words': []}] * 3)


# --- Titles and picking the recording -----------------------------------------

def test_a_music_video_title_names_its_artist_first():
    assert more.clean_title('Diamond Platnumz - Jeje (Official Music Video)', ['Tanasha Donna', 'Diamond Platnumz']) == (
        'Jeje', 'Diamond Platnumz',
    )
    assert more.search_title('Melanin (feat. Patoranking)', ['Sauti Sol']) == ('Melanin', 'Sauti Sol')
    # A remix stays a remix: it says which recording.
    assert more.search_title('Old Town Road (Remix) (feat. Billy Ray Cyrus)', ['Lil Nas X'])[0] == 'Old Town Road (Remix)'


def test_the_pick_is_this_recording_closest_in_length():
    cands = [
        {'title': 'Calm Down', 'artist': 'Rema', 'dur': 219.669, 'id': 'original'},
        {'title': 'Calm Down', 'artist': 'Rema, Selena Gomez', 'dur': 239.318, 'id': 'remix'},
        {'title': 'Calm Down (Mixed)', 'artist': 'Rema', 'dur': 240.0, 'id': 'dj mix'},
        {'title': 'Calm Down', 'artist': 'Somebody Else', 'dur': 240.0, 'id': 'cover'},
    ]
    assert more.pick(cands, 'Calm Down', ['Rema', 'Selena Gomez'], 240, tol=3)['id'] == 'remix'
    assert more.pick(cands, 'Calm Down', ['Rema'], 229, tol=3) is None, 'nothing within 3 s'
    assert more.pick(cands, 'Calm Down (Remix)', ['Rema'], 240, tol=3) is None, 'not the same kind'
    # A short title is a word of the other, not a few letters of it.
    near = [{'title': 'Sex on Fire', 'artist': 'Nikita', 'dur': 204}, {'title': 'Ex (Acoustic)', 'artist': 'Nikita', 'dur': 204}]
    assert more.pick(near, 'Ex', ['Nikita'], 204, tol=3) is None
    assert more.pick(near + [{'title': 'Ex', 'artist': 'Nikita', 'dur': 205}], 'Ex', ['Nikita'], 204, tol=3)['dur'] == 205


# --- The lookups, against recorded answers --------------------------------------

LRCRED_SEARCH = {'hits': [
    {'isrc': 'NGA3B2214004', 'title': 'Calm Down', 'artist': 'Rema', 'album': 'Rave & Roses', 'year': 2022, 'duration': 219.669},
    {'isrc': 'NGA3B2214021', 'title': 'Calm Down', 'artist': 'Rema, Selena Gomez', 'album': 'Rave & Roses Ultra', 'year': 2022,
     'duration': 239.318},
    {'isrc': 'US23A8018204', 'title': 'Calm Down (Mixed)', 'artist': 'Rema', 'duration': 40.641},
]}


def test_lrcred_reads_apple_music_s_lyrics_of_the_recording_by_its_isrc(monkeypatch):
    asked = _serve(monkeypatch, [
        ('https://lrc.red/search.json', _Reply(200, LRCRED_SEARCH)),
        ('https://lrc.red/s/NGA3B2214021.ttml', _Reply(200, TTML_WORDS)),
    ])
    found = more.lrcred({'name': 'Calm Down', 'artists': ['Rema', 'Selena Gomez'], 'duration': 240})
    assert asked[0][1] == {'q': 'Calm Down Rema'}
    assert found.source == 'lrcred' and found.words
    assert found.length == pytest.approx(239.318)
    assert found.title == 'Calm Down'
    assert '<00:16.74>morning' in found.synced
    assert found.plain.splitlines()[0] == 'Hey'


def test_lrcred_takes_nothing_of_another_length_and_never_puts_a_strange_id_in_a_path(monkeypatch):
    _serve(monkeypatch, [('https://lrc.red/search.json', _Reply(200, LRCRED_SEARCH))])
    assert more.lrcred({'name': 'Calm Down', 'artists': ['Rema'], 'duration': 230}) is None
    bad = {'hits': [{'isrc': '../../etc', 'title': 'Calm Down', 'artist': 'Rema', 'duration': 230}]}
    _serve(monkeypatch, [('https://lrc.red/search.json', _Reply(200, bad))])
    assert more.lrcred({'name': 'Calm Down', 'artists': ['Rema'], 'duration': 230}) is None


KUGOU_SONGS = {'status': 1, 'errcode': 0, 'data': {'info': [
    {'songname': 'A Song (Explicit)', 'singername': 'Someone', 'duration': 322, 'hash': 'A' * 32},
    {'songname': 'A Song (Live)', 'singername': 'Someone', 'duration': 330, 'hash': 'B' * 32},
]}}
KUGOU_LYRICS = {'status': 200, 'candidates': [{'id': '123456', 'accesskey': 'KEY0123', 'song': 'A Song', 'singer': 'Someone', 'duration': 322000}]}


def test_kugou_finds_the_song_then_its_word_timed_krc(monkeypatch):
    asked = _serve(monkeypatch, [
        ('https://mobileservice.kugou.com/api/v3/search/song', _Reply(200, KUGOU_SONGS)),
        ('https://lyrics.kugou.com/search', _Reply(200, KUGOU_LYRICS)),
        ('https://lyrics.kugou.com/download', _Reply(200, {'status': 200, 'fmt': 'krc', 'content': _krc(KRC)})),
    ])
    found = more.kugou({'name': 'A Song', 'artists': ['Someone'], 'duration': 321})
    assert found.source == 'kugou' and found.words
    assert found.length == 322
    assert lyrics.parse_lrc(found.synced)[0]['text'] == 'Look if you had'
    assert asked[1][1]['hash'] == 'A' * 32, 'the album take, not the live one'
    assert asked[2][1]['id'] == '123456' and asked[2][1]['fmt'] == 'krc'


def test_qq_finds_the_song_then_its_lrc(monkeypatch):
    search = {'code': 0, 'data': {'song': {'list': [
        {'songname': 'A Song', 'singer': [{'name': 'Someone'}], 'interval': 200, 'songmid': '003iSM293LlBW2'},
    ]}}}
    _serve(monkeypatch, [
        ('https://c.y.qq.com/soso/fcgi-bin/client_search_cp', _Reply(200, search)),
        ('https://c.y.qq.com/lyric/fcgi-bin/fcg_query_lyric_new.fcg', _Reply(200, {'retcode': 0, 'lyric': QQ_LYRIC})),
    ])
    found = more.qq({'name': 'A Song', 'artists': ['Someone'], 'duration': 199})
    assert found.source == 'qq' and not found.words
    assert found.length == 200
    assert [line['text'] for line in lyrics.parse_lrc(found.synced) if line['text']][0] == "Here's the first line"


def test_a_source_that_says_too_many_is_left_alone_as_long_as_it_asked(monkeypatch):
    asked = _serve(monkeypatch, [('https://lrc.red/', _Reply(429, 'slow down', {'Retry-After': '120'}))])
    song = {'name': 'Calm Down', 'artists': ['Rema'], 'duration': 240}
    with pytest.raises(more.Trouble):
        more.lrcred(song)
    with pytest.raises(more.Trouble):
        more.lrcred(song)
    assert len(asked) == 1, 'not asked again while it asked for quiet'
    assert more.quiet('lrc.red')


def test_garbage_from_a_source_is_no_lyrics_not_a_crash(monkeypatch):
    _serve(monkeypatch, [
        ('https://lrc.red/', _Reply(200, '<html>not json</html>')),
        ('https://mobileservice.kugou.com/', _Reply(200, '[1, 2, 3]')),
        ('https://lyrics.kugou.com/', _Reply(200, '{"candidates": "nope"}')),
        ('https://c.y.qq.com/', _Reply(200, '{"data": null}')),
    ])
    song = {'name': 'A Song', 'artists': ['Someone'], 'duration': 200}
    assert more.lrcred(song) is None
    assert more.kugou(song) is None
    assert more.qq(song) is None


def test_retry_after_in_seconds_or_as_a_date():
    assert more.retry_after('30') == 30
    assert more.retry_after('') == more._QUIET_DEFAULT
    assert more.retry_after('soon') == more._QUIET_DEFAULT
    assert more.retry_after('999999') == more._QUIET_MAX
    assert more.retry_after('Wed, 21 Oct 2015 07:28:00 GMT') == 1.0, 'a date gone by: ask again soon'

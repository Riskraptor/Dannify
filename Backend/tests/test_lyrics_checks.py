"""The checks that pick which lyrics to show when several sources answered
(lyrics_checks.py): each one on made-up lines, then on what the sources
really answered for the songs that went wrong (tests/fixtures/
lyrics_cases.json: recorded timings, lengths and titles, the words replaced
by stand-ins). Nothing here reaches the network."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from dannify import lyrics, lyrics_checks as checks
from dannify.lyrics_checks import Candidate

CASES = json.loads((Path(__file__).parent / 'fixtures' / 'lyrics_cases.json').read_text(encoding='utf-8'))
SONG = {'name': 'Morning Song', 'artists': ['Someone'], 'duration': 240}


def _stamp(t: float) -> str:
    return f'{int(t // 60):02d}:{t % 60:05.2f}'


def lrc(n: int = 20, start: float = 10.0, step: float = 8.0, shift: float = 0.0, words: bool = False, vocab: str = 'w') -> str:
    """*n* lines of three words each, made up and distinct, *step* apart."""

    rows = []
    for i in range(n):
        t = start + i * step + shift
        a, b, c = f'{vocab}{i}a', f'{vocab}{i}b', f'{vocab}{i}c'
        if words:
            rows.append(f'[{_stamp(t)}]<{_stamp(t)}>{a} <{_stamp(t + 0.5)}>{b} <{_stamp(t + 1.0)}>{c}<{_stamp(t + 1.6)}>')
        else:
            rows.append(f'[{_stamp(t)}]{a} {b} {c}')
    return '\n'.join(rows)


def judge(*cands, song=SONG, video=False):
    return checks.judge(list(cands), song, video)


def by(verdict, source):
    return next(c for c in verdict.candidates if c.source == source)


def from_case(name: str, skip=()):
    case = CASES[name]
    out = []
    for source, s in case['sources'].items():
        if source in skip:
            continue
        real = 'lrcred' if source == 'lrcred_album' else source
        out.append(Candidate(
            real, s.get('synced'), s.get('plain'), length=float(s.get('length') or (case['song']['duration'] if real == 'ytm' else 0)),
            title=s.get('title') or '', exact=bool(s.get('strong')) or real == 'ytm', credit=s.get('credit') or '',
        ))
    return out, case


# --- Each check on its own ------------------------------------------------------

def test_a_recording_more_than_3_s_off_the_track_is_another_cut():
    v = judge(Candidate('ytm', lrc(), length=240), Candidate('lrcred', lrc(words=True), length=236.5))
    assert 'length' in by(v, 'lrcred').flags
    v = judge(Candidate('ytm', lrc(), length=240), Candidate('lrcred', lrc(words=True), length=237.0))
    assert not by(v, 'lrcred').flags


def test_timing_that_runs_past_the_end_is_another_cut():
    v = judge(Candidate('lrclib', lrc(n=40, step=8.0)))  # last line at 322 s, the song is 240
    assert 'past_end' in by(v, 'lrclib').flags


def test_a_live_take_or_a_remix_is_another_kind():
    v = judge(Candidate('qq', lrc(), title='Morning Song (Live)', length=240))
    assert 'kind' in by(v, 'qq').flags
    v = judge(Candidate('qq', lrc(), title='Morning Song (Explicit)', length=240))
    assert 'kind' not in by(v, 'qq').flags


def test_look_alike_letters_in_many_words_mark_a_doctored_text():
    assert checks.doctored('Сhu сhu chu Аchu аchu achu aсhu chu chu')
    assert not checks.doctored('I get anothеr one ' + 'and more words here ' * 30), 'a stray few is not doctoring'
    achii, _ = from_case('achii')
    v = checks.judge(achii, CASES['achii']['song'])
    assert 'look_alike' in by(v, 'lrclib').flags
    lonely, _ = from_case('lonely_at_the_top')
    v = checks.judge(lonely, CASES['lonely_at_the_top']['song'])
    assert 'look_alike' not in by(v, 'lrcred').flags, "Apple's own text has four, and is fine"


def test_too_few_words_in_common_with_the_majority_is_another_song():
    v = judge(
        Candidate('ytm', lrc(), length=240),
        Candidate('lrcred', lrc(shift=0.2), length=240),
        Candidate('lrclib', lrc(vocab='x'), length=240),
    )
    assert by(v, 'lrclib').flags == {'other_song'}
    assert v.chosen.source != 'lrclib'


def test_copies_count_once_and_the_title_breaks_a_tie():
    # Jeje: YouTube Music's tab carries another song, and LRCLIB copied it.
    cands, case = from_case('jeje', skip=('qq',))
    v = checks.judge(cands, case['song'], case['video'])
    assert 'other_song' in by(v, 'ytm').flags and 'other_song' in by(v, 'lrclib').flags
    assert v.chosen.source == 'lrcred'
    # Its word timing has nothing to vouch for it yet: shown line by line,
    # and QQ Music is worth asking.
    assert not v.chosen.words_ok and v.wants_check


def test_line_starts_that_disagree_are_another_cut():
    # Calm Down: LRCLIB's exact match is the original's words and timing.
    cands, case = from_case('calm_down')
    v = checks.judge(cands, case['song'], case['video'])
    assert 'disagrees' in by(v, 'lrclib').flags
    assert v.chosen.source == 'lrcred' and v.chosen.words_ok


def test_a_steady_offset_loses_to_the_majority():
    # Last Last: YouTube Music 3.3 s late against LRCLIB and Apple's.
    cands, case = from_case('last_last', skip=('qq',))
    v = checks.judge(cands, case['song'], case['video'])
    ytm = by(v, 'ytm')
    assert ytm.flags == {'offset'} and ytm.shifted == pytest.approx(-3.3, abs=0.2)
    assert v.chosen.source == 'lrcred' and v.chosen.words_ok


def test_one_against_one_the_recording_closer_in_length_wins():
    # Ninanoki: LRCLIB matched a cut 3 s shorter, its lines 2 s early.
    cands, case = from_case('ninanoki')
    v = checks.judge(cands, case['song'], case['video'])
    assert by(v, 'lrclib').flags == {'offset'}
    assert v.chosen.source == 'lrcred'


def test_a_word_timed_version_only_late_is_moved_by_the_consensus_offset():
    v = judge(
        Candidate('ytm', lrc(), length=240),
        Candidate('lrclib', lrc(shift=0.3), length=240),
        Candidate('kugou', lrc(shift=1.6, words=True), length=240),
    )
    assert v.chosen.source == 'kugou' and v.chosen.words_ok
    assert v.chosen.shifted == pytest.approx(-1.45, abs=0.2)
    first = lyrics.parse_lrc(v.chosen.shown())[0]
    assert first['time'] == pytest.approx(10.15, abs=0.2)
    assert first['words'][0]['time'] == pytest.approx(first['time'])


def test_on_a_music_video_timing_tied_to_the_video_wins():
    # In Da Club: LRCLIB is timed to the video; Apple's lyrics of the album
    # take run 40 s off its long intro.
    cands, case = from_case('in_da_club')
    v = checks.judge(cands, case['song'], video=True)
    assert 'album_timing' in by(v, 'lrcred').flags
    assert v.chosen.source == 'lrclib'
    # Album timing that agrees within a second with the video's is fine.
    v = judge(Candidate('lrclib', lrc(), length=240), Candidate('lrcred', lrc(shift=0.2, words=True), length=240), video=True)
    assert not by(v, 'lrcred').flags and v.chosen.source == 'lrcred' and v.chosen.words_ok


def test_word_timing_needs_its_recording_within_3_s_and_a_second_source_close_by():
    alone = judge(Candidate('lrcred', lrc(words=True), length=240))
    assert alone.chosen.source == 'lrcred' and not alone.chosen.words_ok
    assert '<' not in alone.chosen.shown(), 'shown line by line'
    near = judge(Candidate('ytm', lrc(), length=240), Candidate('lrcred', lrc(shift=0.3, words=True), length=240))
    assert near.chosen.source == 'lrcred' and near.chosen.words_ok
    loose = judge(Candidate('ytm', lrc(), length=240), Candidate('lrcred', lrc(shift=0.8, words=True), length=240))
    assert not by(loose, 'lrcred').words_ok, 'the same cut, but 0.8 s off'
    unknown = judge(Candidate('ytm', lrc(), length=240), Candidate('lrcred', lrc(shift=0.3, words=True), length=0))
    assert not by(unknown, 'lrcred').words_ok, 'no length, no word timing'


def test_kugou_and_qq_share_their_timing_so_one_cannot_vouch_for_the_other():
    v = judge(Candidate('kugou', lrc(words=True), length=240), Candidate('qq', lrc(), length=240))
    assert not by(v, 'kugou').words_ok
    assert not v.wants_check, 'QQ Music would only repeat KuGou'


def test_what_is_worth_asking_next():
    lines_only = judge(Candidate('ytm', lrc(), length=240), Candidate('lrclib', lrc(shift=0.2), length=240))
    assert lines_only.wants_words and not lines_only.wants_check
    vouched = judge(Candidate('ytm', lrc(), length=240), Candidate('lrcred', lrc(shift=0.2, words=True), length=240))
    assert not vouched.wants_words and not vouched.wants_check
    nothing = judge(Candidate('lrclib', lrc(), length=200))
    assert nothing.wants_words and nothing.wants_check


def test_when_nothing_passes_timed_beats_words_alone_but_never_another_song():
    v = judge(Candidate('ytm', None, 'plain words\n' * 5, length=240), Candidate('lrclib', lrc(), length=250))
    assert v.chosen.source == 'lrclib', 'timed, if for a longer cut, as before'
    v = judge(
        Candidate('ytm', None, '\n'.join(f'w{i}a w{i}b w{i}c' for i in range(20)), length=240),
        Candidate('lrcred', None, '\n'.join(f'w{i}a w{i}b w{i}c' for i in range(20))),
        Candidate('lrclib', lrc(vocab='x'), length=240),
    )
    assert v.chosen.source != 'lrclib'


# --- Helpers --------------------------------------------------------------------

def test_moving_and_unwording_lrc():
    text = '[00:10.00]<00:10.00>Hey <00:10.50>you<00:11.00>'
    assert checks.shift_lrc(text, -1.25) == '[00:08.75]<00:08.75>Hey <00:09.25>you<00:09.75>'
    assert checks.shift_lrc('[00:00.50]a', -2) == '[00:00.00]a'
    assert checks.strip_words(text) == '[00:10.00]Hey you'


def test_two_timings_compared_line_by_line():
    a = lyrics.parse_lrc(lrc())
    assert checks.compare(a, lyrics.parse_lrc(lrc(shift=0.3))).relation == 'same'
    late = checks.compare(a, lyrics.parse_lrc(lrc(shift=2.5)))
    assert late.relation == 'offset' and late.offset == pytest.approx(-2.5)
    scrambled = lyrics.parse_lrc('\n'.join(f'[{_stamp(10 + ((i * 7) % 20) * 8)}]w{i}a w{i}b w{i}c' for i in range(20)))
    assert checks.compare(a, scrambled).relation == 'cut'
    assert checks.compare(a, lyrics.parse_lrc(lrc(vocab='x'))) is None

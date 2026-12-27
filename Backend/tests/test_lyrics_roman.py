"""Romanised lyrics (lyrics_roman.py): the line in Latin letters under a line
in another script, and the route the window asks it of."""

from __future__ import annotations

import asyncio
import json

import pytest
from fastapi import HTTPException

from dannify import lyrics_roman
from dannify.lyrics_roman import romanize


def one(line, song=None):
    lines = (song or []) + [line]
    return romanize(lines)[-1]


@pytest.mark.parametrize(('line', 'want'), [
    ('Hello world', None),
    ('Café, déjà vu', None),
    ('', None),
    ('♪', None),
    ('1, 2, 3!', None),
])
def test_a_line_already_in_latin_letters_has_none(line, want):
    assert one(line) is want


# --- Japanese --------------------------------------------------------------------


@pytest.mark.parametrize(('line', 'want'), [
    ('ありがとう', 'arigatou'),
    ('ラブソング', 'rabusongu'),
    ('きゃりーぱみゅぱみゅ', 'kyarii pamyupamyu'.replace(' ', '')),
    ('ちょっと待って', 'chotto matte'),
    ('君の名前を呼ぶよ', 'kimi no namae o yobuyo'),
    ('今日も明日も', 'kyou mo ashita mo'),
    ('学校へ行く', 'gakkou e iku'),
    ('愛してる', 'aishiteru'),
    ('二人だけの空が広がる夜に', 'futari dake no sora ga hirogaru yoru ni'),
    ('夜に駆ける', 'yoru ni kakeru'),
    ('僕らはきっと', 'bokura wa kitto'),
    ('会話が好き', 'kaiwa ga suki'),
])
def test_japanese_is_read_as_romaji_lyrics_are_written(line, want):
    assert one(line) == want


def test_kana_details():
    assert lyrics_roman.kana_romaji('ファイト') == 'faito'
    assert lyrics_roman.kana_romaji('パーティー') == 'paatii'
    assert lyrics_roman.kana_romaji('こんや') == 'kon\'ya'
    assert lyrics_roman.kana_romaji('まっちゃ') == 'matcha'
    assert lyrics_roman.kana_romaji('ｱｲ') == 'ai', 'half-width katakana'


def test_han_characters_of_a_japanese_song_are_read_as_japanese_even_without_kana():
    song = ['夜に駆ける', '世界']
    assert romanize(song)[1] == 'sekai'
    assert romanize(['世界'])[0] == 'shì jiè', 'alone, Han is Chinese'


def test_look_alike_characters_are_read_as_what_they_look_like():
    # Some sources write 二人 with the Kangxi radicals ⼆⼈.
    assert one('⼆⼈だけの空') == 'futari dake no sora'
    assert one('ＡＢＣの歌') == 'ABC no uta'


# --- Chinese, Korean -------------------------------------------------------------


@pytest.mark.parametrize(('line', 'want'), [
    ('我爱你', 'wǒ ài nǐ'),
    ('故事的小黄花', 'gù shì de xiǎo huáng huā'),
    ('刮风这天 我试过握着你手', 'guā fēng zhè tiān wǒ shì guò wò zhe nǐ shǒu'),
    ('大地', 'dà dì'),
    ('Baby 我爱你', 'Baby wǒ ài nǐ'),
])
def test_chinese_is_pinyin_with_its_tones(line, want):
    assert one(line) == want


@pytest.mark.parametrize(('line', 'want'), [
    ('사랑해요', 'saranghaeyo'),
    ('보고 싶다', 'bogo sipda'),
    ('감사합니다', 'gamsahamnida'),
    ('좋아해', 'joahae'),
    ('있어도', 'isseodo'),
    ('봄날', 'bomnal'),
    ('BTS 봄날', 'BTS bomnal'),
])
def test_korean_is_revised_romanization_with_its_sound_changes(line, want):
    assert one(line) == want


# --- Alphabets -------------------------------------------------------------------


@pytest.mark.parametrize(('line', 'want', 'song'), [
    ('Кукла колдуна', 'Kukla kolduna', None),
    ('Тёмный, мрачный коридор', 'Tyomnyy, mrachnyy koridor', None),
    ('Я тебе кохаю', 'Ya tebe kokhayu', ['Ще не вмерла України і слава']),
    ('Ще не вмерла', 'Shche ne vmerla', ['України']),
    ('Љубав', 'Ljubav', None),
    ('Σ\'αγαπώ', 'S\'agapo', None),
    ('Μπορώ να σε δω', 'Boro na se do', None),
    ('حَبِيبِي', 'habibi', None),
    ('שָׁלוֹם', 'shalom', None),
    ('तुम ही हो', 'tum hi ho', None),
    ('प्यार किया तो डरना क्या', 'pyaar kiya to darna kya', None),
    ('समझना', 'samajhna', None),
    ('আমি তোমায় ভালোবাসি', 'aami tomaay bhaalobaasi', None),
    ('Բարեւ', 'Barev', None),
    ('გამარჯობა', 'gamarjoba', None),
])
def test_alphabets_letter_by_letter(line, want, song):
    assert one(line, song) == want


def test_a_mixed_line_keeps_its_latin_words():
    assert one('Oh 君を愛してる yeah') == 'Oh kimi o aishiteru yeah'


def test_punctuation_is_written_the_latin_way():
    assert one('ねえ、どうして？') == 'nee, doushite?'
    assert one('「さよなら」') == '"sayonara"'


def test_one_answer_per_line_in_order():
    lines = ['Hello', 'こんにちは', '', '안녕']
    assert romanize(lines) == [None, 'konnichiwa', None, 'annyeong']


def test_an_odd_line_never_costs_the_song(monkeypatch):
    def broken(text, *_a):
        raise ValueError('odd')

    monkeypatch.setattr(lyrics_roman, 'korean', broken)
    lyrics_roman._romanize.cache_clear()
    assert romanize(['안녕', 'ありがとう']) == [None, 'arigatou']
    lyrics_roman._romanize.cache_clear()


def test_the_readings_are_unihan_s_and_open_only_when_wanted():
    from dannify import lyrics_roman_data

    for name in ('PINYIN', 'JAPANESE', 'JAPANESE_ON'):
        assert isinstance(getattr(lyrics_roman_data, name), str)
    assert lyrics_roman._table('PINYIN')['爱'] == 'ài'
    on, _, kun = lyrics_roman._table('JAPANESE')['空'].partition(';')
    assert on == 'クウ' and 'そら' in kun.split(',')


# --- The route -------------------------------------------------------------------


class Req:
    def __init__(self, body):
        self._body = body

    async def json(self):
        return json.loads(json.dumps(self._body))


def ask(body):
    from dannify.routes import lyrics as routes

    return asyncio.run(routes.lyrics_romanize_endpoint(Req(body)))


def test_the_route_answers_a_line_for_a_line():
    assert ask({'lines': ['君を', 'Hello', 7]}) == {'roman': ['kimi o', None, None]}


@pytest.mark.parametrize('body', [{}, {'lines': 'あ'}, {'lines': ['あ'] * 601}])
def test_the_route_refuses_what_is_not_a_song(body):
    with pytest.raises(HTTPException) as refused:
        ask(body)
    assert refused.value.status_code == 400


def test_the_route_cuts_a_line_too_long():
    out = ask({'lines': ['あ' * 1000]})
    assert out['roman'][0] == 'a' * 400

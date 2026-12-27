"""Romanised lyrics: under a line in another script, the same line in Latin
letters, so a song in Japanese, Korean, Chinese, Russian, Greek, Arabic,
Hindi and so on can be sung along by someone who cannot read it (as
OpenTune does).

``romanize(lines) -> [str | None]``: one answer per line, None for a line
that is already in Latin letters (or has no letters at all). The whole song
is passed at once: whether its Han characters are Japanese or Chinese, and
which language its Cyrillic is, is decided by the song, not line by line.

All of it is Dannify's own code. The only data from elsewhere is the
readings of Han characters, from the Unicode Character Database's Unihan
files (lyrics_roman_data.py, made by packaging/make_lyrics_roman.py; Unicode
License V3). No dictionary under a copyleft licence is used.

How each script is read:

* Japanese: kana by Hepburn, as people write romaji lyrics (``arigatou``,
  ``kyou``: long vowels as written, no macrons). Kanji by a short list of
  words common in songs, and otherwise by the character: one kanji with
  kana after it by its native reading, the kana after it matched against
  the endings of that reading; two or more together by their Sino-Japanese
  readings. Good enough to sing along, not a dictionary: a reading is now
  and then the wrong one.
* Chinese: Hanyu Pinyin with tone marks, a syllable at a time.
* Korean: Revised Romanization, with the sound changes between syllables
  that matter most when it is sung (a final consonant carried over to the
  next syllable, and the common assimilations).
* Cyrillic (Russian, Ukrainian, Belarusian, Bulgarian, Serbian,
  Macedonian, Kazakh), Greek, Armenian, Georgian: letter by letter, the
  usual simplified systems.
* Arabic, Persian, Urdu, Hebrew: by the letters (short vowels are mostly
  not written, so neither are they here, unless the text marks them).
* Devanagari and the other Indian scripts laid out like it (Bengali,
  Gurmukhi, Gujarati, Odia, Tamil, Telugu, Kannada, Malayalam): the way
  Hindi lyrics are usually typed in Latin letters (``pyaar``, ``dil``).
"""

from __future__ import annotations

import base64
import re
import threading
import unicodedata
import zlib
from functools import lru_cache
from typing import Optional

# --------------------------------------------------------------------------
# Scripts
# --------------------------------------------------------------------------


def _is_han(c: str) -> bool:
    o = ord(c)
    return 0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF or 0xF900 <= o <= 0xFAFF or c == '々'


def _is_hira(c: str) -> bool:
    return '\u3041' <= c <= '\u309f'


def _is_kata(c: str) -> bool:
    return '\u30a1' <= c <= '\u30fa' or c in '\u30fc\u30fd\u30fe' or '\u31f0' <= c <= '\u31ff' or '\uff66' <= c <= '\uff9f'


def _is_kana(c: str) -> bool:
    return _is_hira(c) or _is_kata(c)


def _is_hangul(c: str) -> bool:
    o = ord(c)
    return 0xAC00 <= o <= 0xD7A3 or 0x1100 <= o <= 0x11FF or 0x3130 <= o <= 0x318F


# What is not read in Latin letters: anything here makes a line worth a
# romanised one.
_OTHER = re.compile(
    '[\u0370-\u03ff\u1f00-\u1fff\u2e80-\u2fdf\u0400-\u052f\u0530-\u058f\u0590-\u05ff\u0600-\u06ff\u0750-\u077f'
    '\u08a0-\u08ff\u0900-\u0d7f\u10a0-\u10ff\u1100-\u11ff\u3040-\u30ff\u3130-\u318f\u3400-\u4dbf'
    '\u4e00-\u9fff\uac00-\ud7a3\uf900-\ufaff\ufb1d-\ufdff\ufe70-\ufeff\uff66-\uff9f]'
)


def needs(text: str) -> bool:
    """Whether *text* has letters of a script read in another alphabet."""

    return bool(text) and bool(_OTHER.search(text))


# Full-width and CJK punctuation, as it is written in Latin text.
_PUNCT = {
    '、': ', ', '。': '. ', '，': ', ', '．': '. ', '！': '! ', '？': '? ', '：': ': ', '；': '; ',
    '「': '\x01', '」': '\x02', '『': '\x01', '』': '\x02', '（': ' (', '）': ') ', '【': ' [', '】': '] ',
    '〜': '~', '～': '~', '…': '... ', '・': ' ', '\u3000': ' ', '“': '"', '”': '"', '‘': "'", '’': "'",
    '♪': '♪', '〈': '<', '〉': '>', '《': '"', '》': '"', '·': ' ', '؟': '?', '،': ',', '؛': ';',
    '।': '.', '॥': '.', '״': '"', '׳': "'",
}

# --------------------------------------------------------------------------
# The Han readings (lyrics_roman_data.py), opened when first wanted
# --------------------------------------------------------------------------

_tables: dict[str, dict[str, str]] = {}
_tables_lock = threading.Lock()


def _table(name: str) -> dict[str, str]:
    got = _tables.get(name)
    if got is not None:
        return got
    with _tables_lock:
        if name not in _tables:
            from . import lyrics_roman_data

            raw = zlib.decompress(base64.b85decode(getattr(lyrics_roman_data, name))).decode('utf-8')
            _tables[name] = {line[0]: line[1:] for line in raw.split('\n') if len(line) > 1}
        return _tables[name]


# --------------------------------------------------------------------------
# Kana
# --------------------------------------------------------------------------

_KANA = dict(zip(
    'あいうえおかきくけこさしすせそたちつてとなにぬねのはひふへほまみむめもやゆよらりるれろわゐゑをん'
    'がぎぐげござじずぜぞだぢづでどばびぶべぼぱぴぷぺぽゔぁぃぅぇぉゃゅょゎ',
    ['a', 'i', 'u', 'e', 'o', 'ka', 'ki', 'ku', 'ke', 'ko', 'sa', 'shi', 'su', 'se', 'so',
     'ta', 'chi', 'tsu', 'te', 'to', 'na', 'ni', 'nu', 'ne', 'no', 'ha', 'hi', 'fu', 'he', 'ho',
     'ma', 'mi', 'mu', 'me', 'mo', 'ya', 'yu', 'yo', 'ra', 'ri', 'ru', 're', 'ro', 'wa', 'i', 'e', 'o', 'n',
     'ga', 'gi', 'gu', 'ge', 'go', 'za', 'ji', 'zu', 'ze', 'zo', 'da', 'ji', 'zu', 'de', 'do',
     'ba', 'bi', 'bu', 'be', 'bo', 'pa', 'pi', 'pu', 'pe', 'po', 'vu',
     'a', 'i', 'u', 'e', 'o', 'ya', 'yu', 'yo', 'wa'],
))
_SMALL_Y = 'ゃゅょ'
_SMALL_V = 'ぁぃぅぇぉ'


def _hira(c: str) -> str:
    """Katakana as hiragana (half-width first made full)."""

    if '\uff66' <= c <= '\uff9f':
        c = unicodedata.normalize('NFKC', c)
    o = ord(c)
    if 0x30A1 <= o <= 0x30F6:
        return chr(o - 0x60)
    if c == 'ヷ':
        return 'わ'
    return c


def kana_romaji(text: str) -> str:
    """Kana as Hepburn romaji, the way lyrics are written out."""

    chars = [_hira(c) for c in text]
    out: list[str] = []
    double = False
    i = 0
    while i < len(chars):
        c = chars[i]
        nxt = chars[i + 1] if i + 1 < len(chars) else ''
        if c in 'っッ':
            double = True
            i += 1
            continue
        if c == 'ー':
            last = next((ch for ch in reversed(''.join(out)) if ch in 'aeiou'), '')
            out.append(last)
            i += 1
            continue
        rom = _KANA.get(c)
        if rom is None:
            out.append(c)
            i += 1
            continue
        step = 1
        if nxt and nxt in _SMALL_Y and rom.endswith('i') and len(rom) > 1:
            base = rom[:-1]
            vowel = _KANA[nxt][1]
            rom = base + vowel if base in ('sh', 'ch', 'j') else base + 'y' + vowel
            step = 2
        elif nxt and nxt in _SMALL_V and c not in _SMALL_V:
            vowel = _KANA[nxt]
            if rom == 'u':
                rom = 'w' + vowel
            elif rom in ('shi', 'chi', 'ji'):
                rom = rom[:-1] + vowel
            else:
                rom = rom[:-1] + vowel
            step = 2
        if c == 'ん':
            rom = "n'" if nxt and (_KANA.get(nxt, 'x')[0] in 'aeiouy') else 'n'
        if double:
            double = False
            rom = ('t' + rom) if rom.startswith('ch') else (rom[0] + rom if rom[0] not in 'aeioun' else rom)
        out.append(rom)
        i += step
    return ''.join(out)


# --------------------------------------------------------------------------
# Japanese
# --------------------------------------------------------------------------

# Words common in songs, read as a whole (their readings in kana). A reading
# ending in "-" is the stem of a verb or adjective: the kana after it belong
# to the word.
_WORDS = {
    '今日': 'きょう', '明日': 'あした', '昨日': 'きのう', '今夜': 'こんや', '今年': 'ことし', '一人': 'ひとり',
    '二人': 'ふたり', '大人': 'おとな', '日本': 'にほん', '世界': 'せかい', '未来': 'みらい', '永遠': 'えいえん',
    '言葉': 'ことば', '気持ち': 'きもち', '笑顔': 'えがお', '名前': 'なまえ', '景色': 'けしき', '部屋': 'へや',
    '一緒': 'いっしょ', '一番': 'いちばん', '本当': 'ほんとう', '毎日': 'まいにち', '時間': 'じかん', '最後': 'さいご',
    '最初': 'さいしょ', '何度': 'なんど', '夜空': 'よぞら', '星空': 'ほしぞら', '青空': 'あおぞら', '夕日': 'ゆうひ',
    '朝日': 'あさひ', '季節': 'きせつ', '約束': 'やくそく', '運命': 'うんめい', '奇跡': 'きせき', '瞬間': 'しゅんかん',
    '記憶': 'きおく', '想い': 'おもい', '思い': 'おもい', '思い出': 'おもいで', '大切': 'たいせつ', '大丈夫': 'だいじょうぶ',
    '大好き': 'だいすき',
    '一言': 'ひとこと', '一人きり': 'ひとりきり', '本気': 'ほんき', '素敵': 'すてき', '僕ら': 'ぼくら', '君ら': 'きみら',
    '僕たち': 'ぼくたち', '君たち': 'きみたち', '私たち': 'わたしたち', '俺たち': 'おれたち', '彼ら': 'かれら', '度': 'たび',
    '怒': 'おこ-', '誰か': 'だれか', '何か': 'なにか', '何故': 'なぜ', '大人しい': 'おとなしい', '一緒に': 'いっしょに', '一瞬': 'いっしゅん', '自分': 'じぶん', '秘密': 'ひみつ', '手紙': 'てがみ', '涙': 'なみだ',
    '心': 'こころ', '夢': 'ゆめ', '空': 'そら', '君': 'きみ', '僕': 'ぼく', '俺': 'おれ', '私': 'わたし',
    '貴方': 'あなた', '彼女': 'かのじょ', '彼': 'かれ', '誰': 'だれ', '何': 'なに', '何処': 'どこ', '今': 'いま',
    '愛': 'あい', '恋': 'こい', '夜': 'よる', '朝': 'あさ', '昼': 'ひる', '星': 'ほし', '月': 'つき', '光': 'ひかり',
    '声': 'こえ', '風': 'かぜ', '花': 'はな', '雨': 'あめ', '雪': 'ゆき', '海': 'うみ', '空気': 'くうき', '手': 'て',
    '目': 'め', '胸': 'むね', '歌': 'うた', '時': 'とき', '人': 'ひと', '日': 'ひ', '道': 'みち', '影': 'かげ',
    '色': 'いろ', '音': 'おと', '春': 'はる', '夏': 'なつ', '秋': 'あき', '冬': 'ふゆ', '命': 'いのち', '嘘': 'うそ',
    '炎': 'ほのお', '翼': 'つばさ', '扉': 'とびら', '鍵': 'かぎ', '街': 'まち', '町': 'まち', '家': 'いえ', '傍': 'そば',
    '側': 'そば', '前': 'まえ', '後': 'あと', '上': 'うえ', '下': 'した', '中': 'なか', '外': 'そと', '先': 'さき',
    '明': 'あか-', '人々': 'ひとびと', '時々': 'ときどき', '色々': 'いろいろ', '日々': 'ひび', '我々': 'われわれ',
    '一つ': 'ひとつ', '二つ': 'ふたつ', '一度': 'いちど', '二度': 'にど', '全部': 'ぜんぶ', '全て': 'すべて',
    '他人': 'たにん', '真実': 'しんじつ', '物語': 'ものがたり', '宇宙': 'うちゅう', '地球': 'ちきゅう', '太陽': 'たいよう',
    '世の中': 'よのなか', '心臓': 'しんぞう', '鼓動': 'こどう', '孤独': 'こどく', '希望': 'きぼう', '絶望': 'ぜつぼう',
    '勇気': 'ゆうき', '自由': 'じゆう', '幸せ': 'しあわせ', '笑': 'わら-', '泣': 'な-', '愛し': 'あいし-',
    '恋し': 'こいし-', '信じ': 'しんじ-', '感じ': 'かんじ-', '出会': 'であ-', '抱きしめ': 'だきしめ-', '抱き締め': 'だきしめ-',
    '見つめ': 'みつめ-', '見上げ': 'みあげ-', '振り返': 'ふりかえ-', '生き': 'いき-', '行': 'い-', '来': 'き-',
    '帰': 'かえ-', '会': 'あ-', '逢': 'あ-', '言': 'い-', '知': 'し-', '待': 'ま-', '歩': 'ある-', '走': 'はし-',
    '叫': 'さけ-', '消': 'き-', '忘': 'わす-', '思': 'おも-', '想': 'おも-', '届': 'とど-', '始': 'はじ-',
    '終': 'お-', '飛': 'と-', '探': 'さが-', '描': 'えが-', '響': 'ひび-', '輝': 'かがや-', '揺': 'ゆ-',
    '震': 'ふる-', '咲': 'さ-', '散': 'ち-', '溢': 'あふ-', '願': 'ねが-', '祈': 'いの-', '守': 'まも-',
    '戻': 'もど-', '離': 'はな-', '触': 'ふ-', '聞': 'き-', '聴': 'き-', '見': 'み-', '駆': 'か-',
    '優し': 'やさし-', '悲し': 'かなし-', '寂し': 'さびし-', '淋し': 'さびし-', '美し': 'うつくし-', '嬉し': 'うれし-',
    '楽し': 'たのし-', '苦し': 'くるし-', '愛おし': 'いとおし-', '眩し': 'まぶし-', '恋しい': 'こいしい',
    '強': 'つよ-', '弱': 'よわ-', '遠': 'とお-', '近': 'ちか-', '長': 'なが-', '短': 'みじか-', '深': 'ふか-',
    '高': 'たか-', '低': 'ひく-', '早': 'はや-', '速': 'はや-', '暗': 'くら-', '甘': 'あま-', '痛': 'いた-',
    '冷': 'つめ-', '熱': 'あつ-', '暖': 'あたた-', '温': 'あたた-', '白': 'しろ', '黒': 'くろ', '赤': 'あか',
    '青': 'あお', '新': 'あたら-', '古': 'ふる-', '若': 'わか-', '良': 'よ-', '悪': 'わる-', '好': 'す-',
}
_WORD_MAX = max(len(w) for w in _WORDS)

# What follows a word's last kana as it is conjugated.
_CONJ = {
    'う': 'わいうえおっ', 'く': 'かきくけこい', 'ぐ': 'がぎぐげごい', 'す': 'さしすせそ', 'つ': 'たちつてとっ',
    'ぬ': 'なにぬねのん', 'ぶ': 'ばびぶべぼん', 'む': 'まみむめもん', 'る': 'らりるれろっ', 'い': 'かくけさきい',
}
_E_I_ROW = set('いきぎしじちぢにひびぴみりえけげせぜてでねへべぺめれ')
_PARTICLES = ('から', 'まで', 'より', 'だけ', 'は', 'が', 'を', 'に', 'で', 'と', 'へ', 'の', 'も', 'や')
_PARTICLE_SAY = {'は': 'wa', 'へ': 'e', 'を': 'o'}
# Greetings whose は is said wa, as everyone writes them.
_KANA_WORDS = {'こんにちは': 'konnichiwa', 'こんばんは': 'konbanwa'}


def _on(ch: str) -> str:
    """A kanji's Sino-Japanese reading, as kana when known, else romaji."""

    entry = _table('JAPANESE').get(ch)
    if entry:
        on, _, kun = entry.partition(';')
        if on:
            return on
        if kun:
            return kun.split(',')[0]
    return _table('JAPANESE_ON').get(ch, '')


def _kuns(ch: str) -> list[str]:
    entry = _table('JAPANESE').get(ch)
    if not entry:
        return []
    return [k for k in entry.partition(';')[2].split(',') if k]


def _as_romaji(reading: str) -> str:
    return reading if reading.isascii() else kana_romaji(reading)


def _join_on(readings: list[str]) -> str:
    """Sino-Japanese readings run together, with the doubled consonant where
    one ends in ku, ki, chi or tsu before k, s, t or h (gakkou, issho)."""

    out = ''
    for i, r in enumerate(readings):
        rom = _as_romaji(r)
        nxt = _as_romaji(readings[i + 1]) if i + 1 < len(readings) else ''
        if nxt and len(rom) > 2 and rom[-2:] in ('ku', 'ki') and nxt[0] == 'k':
            rom = rom[:-2] + 'k'
        elif nxt and len(rom) > 3 and rom[-3:] in ('chi', 'tsu') and nxt[0] in 'kst':
            rom = rom[:-3] + ('t' if nxt.startswith('ch') else nxt[0])
        elif nxt and len(rom) > 3 and rom[-3:] in ('chi', 'tsu') and nxt[0] == 'h':
            rom = rom[:-3] + 'p'
            readings[i + 1] = 'p' + nxt[1:]
        out += rom
    return out


def _one_kanji(ch: str, after: str) -> tuple[str, bool]:
    """One kanji with the kana *after* it: its reading, and whether those
    kana belong to it (a verb or an adjective) rather than following it."""

    kuns = _kuns(ch)
    best, best_score = '', 0.0
    for r in kuns:
        base = r[:-1] if r[-1] in _CONJ else r
        score, stem = 0.0, ''
        if after:
            for s in range(len(base) - 1, 0, -1):
                if after.startswith(base[-s:]):
                    score, stem = s + 1.0, base[:-s]
                    break
            if not score and r[-1] in _CONJ and base != r and after[0] in _CONJ[r[-1]]:
                score, stem = 1.0, base
            if not score and r[-1] == 'る' and len(base) > 0 and base[-1] in _E_I_ROW:
                score, stem = 0.5, base
        if score > best_score and stem:
            best, best_score = stem, score
    if best_score >= 0.5:
        return best, True
    on = _on(ch)
    if after and after[0] in 'しすさせ' and on and not after.startswith(_PARTICLES):
        return on, True  # 感謝する and the like
    noun = next((r for r in kuns if r[-1] not in _CONJ), '')
    return (noun or on or (kuns[0] if kuns else '')), False


def _word_at(text: str, i: int) -> Optional[str]:
    """The longest word of _WORDS that starts at *i*. A verb's or an
    adjective's stem only counts with kana after it: 会 alone, in 会話, is
    not 会う."""

    if not _is_han(text[i]):
        return None
    for k in range(min(_WORD_MAX, len(text) - i), 0, -1):
        word = text[i:i + k]
        reading = _WORDS.get(word)
        if reading is None:
            continue
        if reading.endswith('-') and not (i + k < len(text) and _is_hira(text[i + k])):
            continue
        return word
    return None


def japanese(text: str) -> str:
    tokens: list[str] = []
    noun_before = False
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        hit = _word_at(text, i)
        if hit:
            reading = _WORDS[hit]
            i += len(hit)
            if reading.endswith('-'):
                j = i
                while j < n and _is_hira(text[j]):
                    j += 1
                tokens.append(kana_romaji(reading[:-1] + text[i:j]))
                i = j
                noun_before = False
            else:
                tokens.append(kana_romaji(reading))
                noun_before = True
            continue
        if _is_han(c):
            j = i
            while j < n and _is_han(text[j]) and (j == i or not _word_at(text, j)):
                j += 1
            j = max(j, i + 1)
            run = text[i:j]
            k = j
            while k < n and _is_hira(text[k]):
                k += 1
            after = text[j:k]
            if len(run) == 1 and run != '々':
                reading, owns = _one_kanji(run, after)
            else:
                readings = []
                for ch in run:
                    readings.append(readings[-1] if ch == '々' and readings else _on(ch))
                reading = _join_on(readings)
                owns = bool(after) and after[0] in 'しすさせ' and not after.startswith(_PARTICLES)
            if owns:
                tokens.append(_as_romaji(reading) + kana_romaji(after))
                i = k
                noun_before = False
            else:
                tokens.append(_as_romaji(reading))
                i = j
                noun_before = True
            continue
        if _is_kata(c):
            j = i
            while j < n and _is_kata(text[j]):
                j += 1
            tokens.append(kana_romaji(text[i:j]))
            i = j
            noun_before = True
            continue
        if _is_hira(c):
            if noun_before:
                p = next((p for p in _PARTICLES if text.startswith(p, i)), None)
                if p:
                    tokens.append(_PARTICLE_SAY.get(p, kana_romaji(p)))
                    i += len(p)
                    continue
            j = i
            while j < n and (_is_hira(text[j]) or text[j] == 'ー'):
                j += 1
            word = text[i:j]
            tokens.append(_KANA_WORDS.get(word) or kana_romaji(word.replace('を', 'お')))
            i = j
            noun_before = False
            continue
        tokens.append(c)
        i += 1
        noun_before = False
    return ' '.join(t for t in tokens if t)


# --------------------------------------------------------------------------
# Chinese
# --------------------------------------------------------------------------

# Where the most customary reading is not the one songs mostly need.
_PINYIN_FIX = {'地': 'dì', '长': 'cháng', '長': 'cháng', '还': 'hái', '還': 'hái', '么': 'me', '麼': 'me'}


def chinese(text: str) -> str:
    table = _table('PINYIN')
    out: list[str] = []
    for c in text:
        if _is_han(c):
            out.append(_PINYIN_FIX.get(c) or table.get(c, c))
        else:
            out.append(c)
    return ' '.join(out)


# --------------------------------------------------------------------------
# Korean
# --------------------------------------------------------------------------

_KO_INITIAL = ['g', 'kk', 'n', 'd', 'tt', 'r', 'm', 'b', 'pp', 's', 'ss', '', 'j', 'jj', 'ch', 'k', 't', 'p', 'h']
_KO_VOWEL = ['a', 'ae', 'ya', 'yae', 'eo', 'e', 'yeo', 'ye', 'o', 'wa', 'wae', 'oe', 'yo', 'u', 'wo', 'we', 'wi',
             'yu', 'eu', 'ui', 'i']
# Each final as it sounds at the end of a syllable, and (when a vowel comes
# next) what is left behind and what is carried over to the next.
_KO_FINAL = ['', 'k', 'k', 'k', 'n', 'n', 'n', 't', 'l', 'k', 'm', 'p', 'l', 'l', 'p', 'l', 'm', 'p', 'p', 't',
             't', 'ng', 't', 't', 'k', 't', 'p', 't']
_KO_CARRY = [('', ''), ('', 'g'), ('', 'kk'), ('k', 's'), ('', 'n'), ('n', 'j'), ('', 'n'), ('', 'd'), ('', 'r'),
             ('l', 'g'), ('l', 'm'), ('l', 'b'), ('l', 's'), ('l', 't'), ('l', 'p'), ('', 'r'), ('', 'm'), ('', 'b'),
             ('p', 's'), ('', 's'), ('', 'ss'), ('ng', ''), ('', 'j'), ('', 'ch'), ('', 'k'), ('', 't'), ('', 'p'),
             ('', '')]


def korean(text: str) -> str:
    syl = []
    for c in text:
        o = ord(c)
        if 0xAC00 <= o <= 0xD7A3:
            s = o - 0xAC00
            syl.append([s // 588, (s % 588) // 28, s % 28])
        else:
            syl.append(c)
    out: list[str] = []
    for idx, item in enumerate(syl):
        if isinstance(item, str):
            out.append(item)
            continue
        lead, vowel, final = item
        prev = syl[idx - 1] if idx > 0 else None
        nxt = syl[idx + 1] if idx + 1 < len(syl) else None
        start = _KO_INITIAL[lead]
        # The start as the syllable before leaves it.
        if isinstance(prev, list) and prev[2]:
            pf = prev[2]
            if lead == 11:  # ㅇ: the final comes over
                start = _KO_CARRY[pf][1]
            elif lead == 18 and pf in (1, 7, 17, 22):  # final + ㅎ: aspirated
                start = {1: 'k', 7: 't', 17: 'p', 22: 'ch'}[pf]
            elif pf in (6, 15, 27) and lead in (0, 3, 12):  # ㅎ + ㄱ/ㄷ/ㅈ
                start = {0: 'k', 3: 't', 12: 'ch'}[lead]
            elif lead == 5 and pf in (4, 8):  # ㄴ/ㄹ + ㄹ
                start = 'l'
            elif lead == 2 and pf == 8:  # ㄹ + ㄴ
                start = 'l'
        end = _KO_FINAL[final]
        if final and isinstance(nxt, list):
            nl = nxt[0]
            if nl == 11:
                end = _KO_CARRY[final][0]
            elif nl in (2, 6):  # before ㄴ, ㅁ: the stops turn nasal
                end = {'k': 'ng', 't': 'n', 'p': 'm'}.get(end, end)
                if end == 'l' and nl == 2:
                    end = 'l'
            elif nl == 5 and end in ('n',):
                end = 'l'
            elif nl == 18 and final in (1, 7, 17, 22):
                end = ''
            elif final in (6, 15, 27):  # ㅎ finals, silent before what follows
                end = 'n' if final == 6 else ('l' if final == 15 else '')
        out.append(start + _KO_VOWEL[vowel] + end)
    text_out = ''.join(out)
    return text_out


# --------------------------------------------------------------------------
# Alphabets
# --------------------------------------------------------------------------

_CYR = {
    'а': 'a', 'б': 'b', 'в': 'v', 'г': 'g', 'д': 'd', 'е': 'e', 'ё': 'yo', 'ж': 'zh', 'з': 'z', 'и': 'i',
    'й': 'y', 'к': 'k', 'л': 'l', 'м': 'm', 'н': 'n', 'о': 'o', 'п': 'p', 'р': 'r', 'с': 's', 'т': 't',
    'у': 'u', 'ф': 'f', 'х': 'kh', 'ц': 'ts', 'ч': 'ch', 'ш': 'sh', 'щ': 'shch', 'ъ': '', 'ы': 'y', 'ь': '',
    'э': 'e', 'ю': 'yu', 'я': 'ya', 'і': 'i', 'ї': 'yi', 'є': 'ye', 'ґ': 'g', 'ў': 'w', 'ђ': 'đ', 'ј': 'j',
    'љ': 'lj', 'њ': 'nj', 'ћ': 'ć', 'џ': 'dž', 'ѓ': 'gj', 'ќ': 'kj', 'ѕ': 'dz', 'ә': 'ä', 'ғ': 'ğ', 'қ': 'q',
    'ң': 'ng', 'ө': 'ö', 'ұ': 'u', 'ү': 'ü', 'һ': 'h',
}
_CYR_UK = {'г': 'h', 'и': 'y', 'е': 'e', 'х': 'kh', "'": "'"}
_CYR_BE = {'г': 'h', 'е': 'ye'}
_CYR_BG = {'щ': 'sht', 'ъ': 'a', 'ю': 'yu', 'я': 'ya', 'х': 'h', 'ж': 'zh'}
_CYR_SR = {'ж': 'ž', 'ч': 'č', 'ш': 'š', 'ц': 'c', 'х': 'h', 'й': 'j'}


def _cyrillic_kind(song: str) -> str:
    low = song.lower()
    if re.search('[ђјљњћџѓќѕ]', low):
        return 'sr'
    if re.search('[ґєї]', low) or (re.search('і', low) and not re.search('ў', low)):
        return 'uk'
    if re.search('ў', low):
        return 'be'
    if 'ы' not in low and 'э' not in low and len(re.findall('ъ(?![еёюя])', low)) >= 2:
        return 'bg'
    return 'ru'


def cyrillic(text: str, kind: str = 'ru') -> str:
    extra = {'uk': _CYR_UK, 'be': _CYR_BE, 'bg': _CYR_BG, 'sr': _CYR_SR}.get(kind, {})
    out = []
    for c in text:
        low = c.lower()
        rom = extra.get(low, _CYR.get(low))
        if rom is None:
            out.append(c)
            continue
        out.append(rom[:1].upper() + rom[1:] if c != low and rom else rom)
    return ''.join(out)


_GREEK = {
    'α': 'a', 'β': 'v', 'γ': 'g', 'δ': 'd', 'ε': 'e', 'ζ': 'z', 'η': 'i', 'θ': 'th', 'ι': 'i', 'κ': 'k',
    'λ': 'l', 'μ': 'm', 'ν': 'n', 'ξ': 'x', 'ο': 'o', 'π': 'p', 'ρ': 'r', 'σ': 's', 'ς': 's', 'τ': 't',
    'υ': 'y', 'φ': 'f', 'χ': 'ch', 'ψ': 'ps', 'ω': 'o',
}
_GREEK_PAIRS = {'ου': 'ou', 'αι': 'ai', 'ει': 'ei', 'οι': 'oi', 'αυ': 'av', 'ευ': 'ev', 'γγ': 'ng', 'γκ': 'gk',
                'μπ': 'mp', 'ντ': 'nt'}


def greek(text: str) -> str:
    bare = ''.join(c for c in unicodedata.normalize('NFD', text) if unicodedata.category(c) != 'Mn')
    out = []
    i = 0
    while i < len(bare):
        pair = bare[i:i + 2]
        low = pair.lower()
        if low in _GREEK_PAIRS:
            rom = _GREEK_PAIRS[low]
            # At the start of a word mp and nt are b and d.
            if low in ('μπ', 'ντ') and (i == 0 or not bare[i - 1].isalpha()):
                rom = 'b' if low == 'μπ' else 'd'
            out.append(rom.capitalize() if pair[0] != pair[0].lower() else rom)
            i += 2
            continue
        c = bare[i]
        rom = _GREEK.get(c.lower())
        out.append(c if rom is None else (rom.capitalize() if c != c.lower() else rom))
        i += 1
    return ''.join(out)


_ARMENIAN = dict(zip(
    'աբգդեզէըթժիլխծկհձղճմյնշոչպջռսվտրցւփքօֆ',
    ['a', 'b', 'g', 'd', 'e', 'z', 'e', 'ə', 't', 'zh', 'i', 'l', 'kh', 'ts', 'k', 'h', 'dz', 'gh', 'ch', 'm',
     'y', 'n', 'sh', 'o', 'ch', 'p', 'j', 'r', 's', 'v', 't', 'r', 'ts', 'w', 'p', 'k', 'o', 'f'],
))
_GEORGIAN = dict(zip(
    'აბგდევზთიკლმნოპჟრსტუფქღყშჩცძწჭხჯჰ',
    ['a', 'b', 'g', 'd', 'e', 'v', 'z', 't', 'i', 'k', 'l', 'm', 'n', 'o', 'p', 'zh', 'r', 's', 't', 'u', 'p',
     'k', 'gh', 'q', 'sh', 'ch', 'ts', 'dz', 'ts', 'ch', 'kh', 'j', 'h'],
))


def _letters(table: dict[str, str], text: str) -> str:
    out = []
    for c in text:
        low = c.lower()
        if low == 'ու':
            out.append('u')
            continue
        rom = table.get(low)
        out.append(c if rom is None else (rom.capitalize() if c != low else rom))
    # ու is u, and եւ is ev.
    return ''.join(out).replace('ow', 'u').replace('ew', 'ev')


# Arabic, Persian and Urdu. A long-vowel letter is a vowel between
# consonants and a consonant beside a vowel.
_ARABIC = {
    'ا': 'a', 'أ': 'a', 'إ': 'i', 'آ': 'aa', 'ٱ': 'a', 'ب': 'b', 'ت': 't', 'ث': 'th', 'ج': 'j', 'ح': 'h',
    'خ': 'kh', 'د': 'd', 'ذ': 'dh', 'ر': 'r', 'ز': 'z', 'س': 's', 'ش': 'sh', 'ص': 's', 'ض': 'd', 'ط': 't',
    'ظ': 'z', 'ع': "'", 'غ': 'gh', 'ف': 'f', 'ق': 'q', 'ك': 'k', 'ل': 'l', 'م': 'm', 'ن': 'n', 'ه': 'h',
    'ة': 'a', 'ء': "'", 'ؤ': "'", 'ئ': "'", 'ى': 'a', 'پ': 'p', 'چ': 'ch', 'ژ': 'zh', 'گ': 'g', 'ک': 'k',
    'ٹ': 't', 'ڈ': 'd', 'ڑ': 'r', 'ں': 'n', 'ھ': 'h', 'ہ': 'h', 'ے': 'e', 'ۓ': 'e',
}
_ARABIC_MARKS = {'\u064e': 'a', '\u064f': 'u', '\u0650': 'i', '\u064b': 'an', '\u064c': 'un', '\u064d': 'in',
                 '\u0652': '', '\u0670': 'a'}


def arabic(text: str) -> str:
    out: list[str] = []
    chars = list(text)
    for i, c in enumerate(chars):
        prev = chars[i - 1] if i else ''
        nxt = chars[i + 1] if i + 1 < len(chars) else ''
        start = not prev or not ('\u0600' <= prev <= '\u06ff')
        if c == 'ل' and prev == 'ا' and (i < 2 or not ('\u0600' <= chars[i - 2] <= 'ۿ')):
            out.append('l-')
            continue
        # A long vowel written out after its short mark: said once (habibi).
        if (c in '\u064a\u06cc' and prev == '\u0650') or (c == '\u0648' and prev == '\u064f') or (c == '\u0627' and prev == '\u064e'):
            continue
        if c in 'وي' or c in 'ی':
            vowel_near = nxt in 'اويی' or nxt in _ARABIC_MARKS
            if start or vowel_near:
                out.append('w' if c == 'و' else 'y')
            else:
                out.append('u' if c == 'و' else 'i')
            continue
        if c == '\u0651':  # shadda: the consonant twice
            last = next((s for s in reversed(out) if s and s.isalpha()), '')
            out.append(last[-1:] if last else '')
            continue
        if c in _ARABIC_MARKS:
            out.append(_ARABIC_MARKS[c])
            continue
        out.append(_ARABIC.get(c, c))
    return ''.join(out).replace("l-'", "l-").replace('aa', 'aa')


_HEBREW = {
    'א': '', 'ב': 'v', 'ג': 'g', 'ד': 'd', 'ה': 'h', 'ו': 'v', 'ז': 'z', 'ח': 'ch', 'ט': 't', 'י': 'y',
    'כ': 'kh', 'ך': 'kh', 'ל': 'l', 'מ': 'm', 'ם': 'm', 'נ': 'n', 'ן': 'n', 'ס': 's', 'ע': '', 'פ': 'f',
    'ף': 'f', 'צ': 'ts', 'ץ': 'ts', 'ק': 'k', 'ר': 'r', 'ש': 'sh', 'ת': 't',
}
_HEBREW_MARKS = {'\u05b7': 'a', '\u05b8': 'a', '\u05b6': 'e', '\u05b5': 'e', '\u05b4': 'i', '\u05b9': 'o',
                 '\u05bb': 'u', '\u05b0': 'e', '\u05b2': 'a', '\u05b1': 'e', '\u05b3': 'o'}


def hebrew(text: str) -> str:
    out = []
    chars = list(text)
    for i, c in enumerate(chars):
        nxt = chars[i + 1] if i + 1 < len(chars) else ''
        prev = chars[i - 1] if i else ''
        letter_before = '\u05d0' <= prev <= '\u05ea'
        if c == '\u05bc' and out:  # dagesh: b, k, p are hard
            out[-1] = {'v': 'b', 'kh': 'k', 'f': 'p'}.get(out[-1], out[-1])
            continue
        if c == '\u05d5' and letter_before and not ('\u05d0' <= nxt <= '\u05ea' and nxt == '\u05d5'):
            out.append('o' if nxt != '\u05bc' else 'u')
            continue
        if c == '\u05d9' and letter_before and not ('\u05b0' <= nxt <= '\u05bc'):
            out.append('i')
            continue
        if c in _HEBREW_MARKS:
            if not (c == '\u05b9' and prev == 'ו'):  # the o of a vav is said once
                out.append(_HEBREW_MARKS[c])
            continue
        if '\u0591' <= c <= '\u05c7':
            continue
        if c in 'אע' and not letter_before and nxt not in 'וי':
            out.append('a')  # a word that starts with a vowel
            continue
        out.append(_HEBREW.get(c, c))
    return ''.join(out)


# Devanagari, and the scripts laid out on the same plan, read through it.
_INDIC_BASES = {0x0900: 'deva', 0x0980: 'beng', 0x0A00: 'guru', 0x0A80: 'gujr', 0x0B00: 'orya', 0x0B80: 'taml',
                0x0C00: 'telu', 0x0C80: 'knda', 0x0D00: 'mlym'}
_DEVA_VOWELS = {'अ': 'a', 'आ': 'aa', 'इ': 'i', 'ई': 'ee', 'उ': 'u', 'ऊ': 'oo', 'ऋ': 'ri', 'ए': 'e', 'ऐ': 'ai',
                'ओ': 'o', 'औ': 'au', 'ऑ': 'o', 'ऍ': 'e', 'ऎ': 'e', 'ऒ': 'o'}
_DEVA_SIGNS = {'\u093e': 'aa', '\u093f': 'i', '\u0940': 'ee', '\u0941': 'u', '\u0942': 'oo', '\u0943': 'ri', '\u0947': 'e', '\u0948': 'ai', '\u094b': 'o',
               '\u094c': 'au', '\u0949': 'o', '\u0945': 'e', '\u0946': 'e', '\u094a': 'o'}
_DEVA_CONS = {
    'क': 'k', 'ख': 'kh', 'ग': 'g', 'घ': 'gh', 'ङ': 'n', 'च': 'ch', 'छ': 'chh', 'ज': 'j', 'झ': 'jh', 'ञ': 'n',
    'ट': 't', 'ठ': 'th', 'ड': 'd', 'ढ': 'dh', 'ण': 'n', 'त': 't', 'थ': 'th', 'द': 'd', 'ध': 'dh', 'न': 'n',
    'ऩ': 'n', 'प': 'p', 'फ': 'ph', 'ब': 'b', 'भ': 'bh', 'म': 'm', 'य': 'y', 'र': 'r', 'ऱ': 'r', 'ल': 'l',
    'ळ': 'l', 'ऴ': 'zh', 'व': 'v', 'श': 'sh', 'ष': 'sh', 'स': 's', 'ह': 'h', 'क\u093c': 'q', 'ख\u093c': 'kh', 'ग\u093c': 'gh',
    'ज\u093c': 'z', 'ड\u093c': 'r', 'ढ\u093c': 'rh', 'फ\u093c': 'f', 'य\u093c': 'y',
}
_NUKTA = {'क': 'q', 'ख': 'kh', 'ग': 'gh', 'ज': 'z', 'ड': 'r', 'ढ': 'rh', 'फ': 'f'}


def indic(text: str) -> str:
    # Read every Indian script as Devanagari, letter for letter.
    deva = []
    for c in text:
        o = ord(c)
        base = o & ~0x7F
        deva.append(chr(o - base + 0x0900) if base in _INDIC_BASES and base != 0x0900 else c)
    words = re.split(r'(\s+)', ''.join(deva))
    return ''.join(word if not word or word.isspace() else _indic_word(word) for word in words)


def _indic_word(word: str) -> str:
    """One word: its syllables (a consonant cluster and its vowel), the
    unspoken "a" dropped at the end and between syllables the way Hindi
    drops it (dil, darna, samajhna)."""

    # [consonants, vowel, after, ends in a virama]; vowel 'a' is the
    # consonant's own, '' none.
    units: list[list] = []
    other = []
    for i, c in enumerate(word):
        if c in _DEVA_CONS:
            if units and units[-1][1] == '' and units[-1][3]:
                units[-1][0] += _DEVA_CONS[c]  # after a virama: a cluster
                units[-1][1] = 'a'
                units[-1][3] = False
            else:
                units.append([_DEVA_CONS[c], 'a', '', False])
        elif c == '\u093c' and units and i and word[i - 1] in _NUKTA:
            units[-1][0] = units[-1][0][: -len(_DEVA_CONS[word[i - 1]])] + _NUKTA[word[i - 1]]
        elif c in _DEVA_SIGNS and units:
            units[-1][1] = _DEVA_SIGNS[c]
        elif c == '\u094d' and units:
            units[-1][1] = ''
            units[-1][3] = True
        elif c in _DEVA_VOWELS:
            units.append(['', _DEVA_VOWELS[c], '', False])
        elif c in '\u0902\u0901' and units:
            units[-1][2] += 'n'
        elif c == '\u0903' and units:
            units[-1][2] += 'h'
        elif not ('\u0900' <= c <= '\u097f'):
            other.append((len(units), c))
    if len(units) > 1:
        last = units[-1]
        if last[1] == 'a' and last[0] and not last[2]:
            last[1] = ''
        for k in range(1, len(units) - 1):
            here, before, after = units[k], units[k - 1], units[k + 1]
            if (here[1] == 'a' and here[0] and not here[2] and before[1] and after[0]
                    and after[1] not in ('a', '')):
                here[1] = ''
    # Long i and u at a word's end are written short (hi, teri, tu).
    if units and units[-1][1] in ('ee', 'oo'):
        units[-1][1] = {'ee': 'i', 'oo': 'u'}[units[-1][1]]
    text = ''
    at = 0
    for k, u in enumerate(units):
        while at < len(other) and other[at][0] == k:
            text += other[at][1]
            at += 1
        text += u[0] + u[1] + u[2]
    text += ''.join(c for _, c in other[at:])
    # A word ending in a long "aa" is written with one a (mera, tera).
    if text.endswith('aa') and len(text) > 3:
        text = text[:-1]
    return text


# --------------------------------------------------------------------------
# A line, and a song
# --------------------------------------------------------------------------


def _kind(c: str) -> str:
    if _is_han(c) or _is_kana(c) or c == 'ー':
        return 'cjk'
    if _is_hangul(c):
        return 'ko'
    o = ord(c)
    if 0x0400 <= o <= 0x052F:
        return 'cyr'
    if 0x0370 <= o <= 0x03FF or 0x1F00 <= o <= 0x1FFF:
        return 'el'
    if 0x0530 <= o <= 0x058F:
        return 'hy'
    if 0x10A0 <= o <= 0x10FF:
        return 'ka'
    if 0x0600 <= o <= 0x06FF or 0x0750 <= o <= 0x077F or 0x08A0 <= o <= 0x08FF or 0xFB50 <= o <= 0xFEFF:
        return 'ar'
    if 0x0590 <= o <= 0x05FF or 0xFB1D <= o <= 0xFB4F:
        return 'he'
    if 0x0900 <= o <= 0x0D7F:
        return 'in'
    return ''


def _segments(text: str) -> list[tuple[str, str]]:
    """The line in runs of one script. Marks, spaces inside a word and the
    punctuation of a script stay with its run."""

    out: list[tuple[str, str]] = []
    for c in text:
        kind = _kind(c)
        if not kind and out and out[-1][0] in ('ar', 'he', 'in') and unicodedata.category(c) == 'Mn':
            kind = out[-1][0]
        if out and out[-1][0] == kind:
            out[-1] = (kind, out[-1][1] + c)
        else:
            out.append((kind, c))
    return out


def _line(text: str, han_is_japanese: bool, cyr_kind: str) -> Optional[str]:
    if not needs(text):
        return None
    parts: list[str] = []
    for kind, run in _segments(text):
        if kind == 'cjk':
            words = japanese(run) if (han_is_japanese or any(_is_kana(c) for c in run)) else chinese(run)
            parts.append(f' {words} ')
        elif kind == 'ko':
            parts.append(korean(run))
        elif kind == 'cyr':
            parts.append(cyrillic(run, cyr_kind))
        elif kind == 'el':
            parts.append(greek(run))
        elif kind == 'hy':
            parts.append(_letters(_ARMENIAN, run))
        elif kind == 'ka':
            parts.append(_letters(_GEORGIAN, run))
        elif kind == 'ar':
            parts.append(arabic(run))
        elif kind == 'he':
            parts.append(hebrew(run))
        elif kind == 'in':
            parts.append(indic(run))
        else:
            parts.append(''.join(_PUNCT.get(c, c) for c in run))
    joined = ''.join(parts)
    for mark, said in _PUNCT.items():
        joined = joined.replace(mark, said)
    # Japanese quotes, opened and closed, as Latin ones hugging their words.
    joined = re.sub(r'\x01\s*', ' "', re.sub(r'\s*\x02', '" ', joined))
    out = re.sub(r'\s+', ' ', joined).strip()
    out = re.sub(r'\s+([,.!?;:)\]"]\s)', r'\1', out + ' ').strip()
    out = re.sub(r' ([,.!?;:])', r'\1', out)
    if not out or out == text.strip():
        return None
    return out


def romanize(lines: list[str]) -> list[Optional[str]]:
    """Every line of a song in Latin letters, or None where it already is."""

    # NFKC first: some sources write Han characters with their look-alikes
    # from the Kangxi radicals block (⼆⼈ for 二人), and full-width letters.
    lines = [unicodedata.normalize('NFKC', str(x or '')) for x in lines]
    return list(_romanize(tuple(lines)))


@lru_cache(maxsize=64)
def _romanize(lines: tuple[str, ...]) -> tuple[Optional[str], ...]:
    song = '\n'.join(lines)
    han_is_japanese = any(_is_kana(c) for c in song)
    cyr_kind = _cyrillic_kind(song) if re.search('[Ѐ-ԯ]', song) else 'ru'
    out = []
    for line in lines:
        try:
            out.append(_line(line, han_is_japanese, cyr_kind))
        except Exception:  # noqa: BLE001 - one odd line never costs the song its romanisation
            out.append(None)
    return tuple(out)

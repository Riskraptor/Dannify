"""Make Backend/dannify/lyrics_roman_data.py: the readings of Han characters
that romanised lyrics need (lyrics_roman.py), from the Unicode Character
Database's Unihan files.

    python packaging/make_lyrics_roman.py <folder with Unihan_Readings.txt
                                           and Unihan_OtherMappings.txt>

Unihan is https://www.unicode.org/Public/UCD/latest/ucd/Unihan.zip, under the
Unicode License V3 (permissive; the notice is in THIRD-PARTY-NOTICES.md).
Nothing else is read: no dictionary under a copyleft licence.

What is kept:

* Mandarin (kMandarin, the first value: the customary reading in the
  mainland), with its tone mark, for every character that has one in the
  Basic Multilingual Plane.
* Japanese for the kanji in everyday use (kJoyoKanji, kJinmeiyoKanji): the
  first on reading and up to four kun readings, in kana, in Unihan's order
  (kJapanese), which puts the usual ones first.
* For other kanji, the first on reading only (kJapaneseOn), in romaji.

Each table is compressed (zlib, base85) and opened the first time a song
needs it.
"""

from __future__ import annotations

import base64
import sys
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / 'Backend' / 'dannify' / 'lyrics_roman_data.py'


def read(path: Path) -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    for line in path.read_text(encoding='utf-8').splitlines():
        if not line or line.startswith('#'):
            continue
        cp, field, value = line.split('\t', 2)
        out.setdefault(cp, {})[field] = value
    return out


def is_kata(text: str) -> bool:
    return all('゠' <= c <= 'ヿ' for c in text)


def is_hira(text: str) -> bool:
    return all('぀' <= c <= 'ゟ' for c in text)


def pack(text: str) -> str:
    return base64.b85encode(zlib.compress(text.encode('utf-8'), 9)).decode('ascii')


def main(folder: Path) -> None:
    readings = read(folder / 'Unihan_Readings.txt')
    other = read(folder / 'Unihan_OtherMappings.txt')
    everyday = {cp for cp, f in other.items() if 'kJoyoKanji' in f or 'kJinmeiyoKanji' in f}

    pinyin: list[str] = []
    japanese: list[str] = []
    on_only: list[str] = []
    for cp, f in sorted(readings.items(), key=lambda kv: int(kv[0][2:], 16)):
        code = int(cp[2:], 16)
        if code > 0xFFFF:
            continue
        ch = chr(code)
        if 'kMandarin' in f:
            pinyin.append(ch + f['kMandarin'].split()[0])
        kana = f.get('kJapanese', '').split()
        if cp in everyday and kana:
            on = next((k for k in kana if is_kata(k)), '')
            kun = [k for k in kana if is_hira(k)][:4]
            japanese.append(ch + on + ';' + ','.join(kun))
        elif 'kJapaneseOn' in f:
            on_only.append(ch + f['kJapaneseOn'].split()[0].lower())

    body = (
        '"""Readings of Han characters for romanised lyrics (lyrics_roman.py), made\n'
        'by packaging/make_lyrics_roman.py from the Unicode Character Database\'s\n'
        'Unihan files (Unicode License V3; see THIRD-PARTY-NOTICES.md). Do not edit\n'
        'by hand.\n\n'
        'Each is zlib-compressed and base85-encoded text, one entry per line:\n'
        'PINYIN "<character><pinyin>", JAPANESE "<kanji><on in katakana>;<kun,...\n'
        'in hiragana>", JAPANESE_ON "<kanji><on in romaji>".\n'
        '"""\n\n'
        f'PINYIN = {pack(chr(10).join(pinyin))!r}\n\n'
        f'JAPANESE = {pack(chr(10).join(japanese))!r}\n\n'
        f'JAPANESE_ON = {pack(chr(10).join(on_only))!r}\n'
    )
    OUT.write_text(body, encoding='utf-8')
    print(f'{OUT.name}: {len(pinyin)} pinyin, {len(japanese)} kanji in everyday use, '
          f'{len(on_only)} more by their on reading; {len(body) // 1024} KB')


if __name__ == '__main__':
    main(Path(sys.argv[1]))

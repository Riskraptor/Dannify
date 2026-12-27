"""What the catalogue says of itself, in Dannify's own words.

Charts and lists come back signed by whoever made them, and with a line about
where a ranking comes from. In Dannify they are Dannify's. Only those words: the
title of a song or of someone's playlist is theirs, and stays as it is.
"""

from __future__ import annotations

import re

_MAKER = re.compile(r'\byou ?tube charts\b', re.I)
_NAME = re.compile(r'\byou ?tube( music)?\b', re.I)
_WHERE = re.compile(r'\s+(?:on|from) you ?tube( music)?\b', re.I)


def ours(text: object) -> str:
    """*text* (the maker of a list, or its description) in Dannify's name."""

    said = str(text or '')
    said = _WHERE.sub('', said)
    said = _MAKER.sub('Dannify Charts', said)
    return _NAME.sub('Dannify', said)


def about(text: object) -> str:
    """What an artist's or a channel's page says of them, without the sentences
    that name YouTube. Their own words, so left out, not reworded: "the official
    Dannify channel of Nyashinski" would simply be untrue."""

    said = str(text or '').strip()
    if not _NAME.search(said):
        return said
    kept = [part for part in re.split(r'(?<=[.!?\n])\s+', said) if not _NAME.search(part)]
    return ' '.join(kept).strip()


def marked(text: object) -> bool:
    """Whether a list is signed by the catalogue itself: its picture then carries
    the catalogue's mark, and is not shown."""

    return bool(_NAME.search(str(text or '')))


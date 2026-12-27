"""Telling an artist's name from what YouTube Music puts in its place.

For a video (rather than a song) YouTube Music's lists put what it knows of
it where the artists go: when it went up and how often it was watched,
"Apr 16, 2025" or "1.2M views". Kept as artists, those topped Your listening
and Your Soundtrack ("with Apr 16, 2025 on top"). A real artist from
YouTube Music has a page (an id); a name with none that reads as a date or
a count is not one.
"""

from __future__ import annotations

import re

# A date: a year, and a day beside it, in a short line of words and figures
# ("Apr 16, 2025", "16 avr. 2025", "16. Apr. 2025", "16/04/2025").
_DATE = re.compile(r'^(?=.*\b(?:19|20)\d{2}\b)(?=.*(?<!\d)\d{1,2}(?!\d))[\w.,/ -]{6,30}$')
_ISO_DATE = re.compile(r'^\d{4}-\d{2}-\d{2}$')
# A count of watches or plays, in the languages YouTube Music answers in.
_COUNT = re.compile(
    r'^[\d.,\s]+\s*[KMBkmb]?\s*'
    r'(?:views?|plays?|vues|visualizaciones|vistas|visualizações|aufrufe|watazamaji)\b',
    re.IGNORECASE,
)


def not_an_artist(name: str) -> bool:
    """Whether *name* (one with no artist page) is a date or a count."""

    text = str(name or '').strip()
    if not text:
        return True
    return bool(_ISO_DATE.match(text) or _COUNT.match(text) or _DATE.match(text))

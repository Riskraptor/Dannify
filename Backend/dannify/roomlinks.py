"""A listening room's invite, as the system hands it to Dannify.

Clicking an invite opens Dannify on the room: the website's room page asks
for ``dannify://join/ABC234``, and the system starts Dannify with that link
(or hands it to the copy already running). Every form an invite has taken is
read here:

* ``dannify://join/ABC234`` and ``dannify://join?code=ABC234``;
* the website's ``https://<site>/r/ABC234``;
* the old page's ``https://riskraptor.github.io/Dannify/join/?c=ABC234``
  (and ``#ABC234``), which apps up to 5.0 share.

Only the code is taken from a link: nothing else in it is acted on.

A link for adding a device to one's own devices (devices.py) is read here
too: ``dannify://pair/<code>`` and the website's ``https://<site>/pair/#<code>``
(the code after ``#`` never reaches a server), with a 16-letter code.
"""

from __future__ import annotations

import re

# As the relay makes them (rooms/server.py): no 0 or O, no 1 or I.
ALPHABET = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
_WHOLE = re.compile(rf'^[{ALPHABET}]{{6}}$')
_FORMS = (
    re.compile(r'^dannify://join/?(?:\?(?:code|c)=)?([A-Za-z0-9]{6})(?![A-Za-z0-9])', re.I),
    re.compile(r'^https://[A-Za-z0-9.-]+/r/([A-Za-z0-9]{6})(?![A-Za-z0-9])', re.I),
    re.compile(r'^https://[A-Za-z0-9.-]+/Dannify/join/?(?:\?c=|#)([A-Za-z0-9]{6})(?![A-Za-z0-9])', re.I),
)
# A pairing code (household.py): 16 letters, shown as ABCD-EFGH-JKLM-NPQR.
_PAIR_WHOLE = re.compile(rf'^[{ALPHABET}]{{16}}$')
_PAIR_FORMS = (
    re.compile(r'^dannify://pair/?([A-Za-z0-9-]{16,19})(?![A-Za-z0-9-])', re.I),
    re.compile(r'^https://[A-Za-z0-9.-]+/pair/?#([A-Za-z0-9-]{16,19})(?![A-Za-z0-9-])', re.I),
)


def is_link(text: str) -> bool:
    """Whether a program argument is an invite link (not a file to open)."""

    return str(text or '').strip().lower().startswith('dannify:')


def room_code(link: str) -> str:
    """The room's code in *link*, upper case, or '' when it has none."""

    text = str(link or '').strip()[:300]
    for form in _FORMS:
        found = form.match(text)
        if found:
            code = found.group(1).upper()
            return code if _WHOLE.match(code) else ''
    return ''


def pair_code(link: str) -> str:
    """The pairing code in a pair link, upper case without dashes, or ''
    when *link* is not one."""

    text = str(link or '').strip()[:300]
    for form in _PAIR_FORMS:
        found = form.match(text)
        if found:
            code = found.group(1).replace('-', '').upper()
            return code if _PAIR_WHOLE.match(code) else ''
    return ''

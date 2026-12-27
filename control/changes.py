"""What the owner's forms ask for, turned into the next control state.

Each function takes the state in force now (livefile.in_force) and the form,
and returns the whole next state: what changes and everything else as it
was. Nothing typed is trusted: every value is checked and cut to what the
app reads.

Times: a pause, a part switched off, a notice and the welcome back can start
later ('from') and end by themselves ('until'). Copies before 4.18 ignore
'from' and act at once, so a change set for later is, by default, limited
to copies from 4.18 (their 'versions' start there); the owner can instead
let every copy have it (older ones at once) or keep it as a plan and
publish it at its time.
"""

from __future__ import annotations

import copy
import math
import re
import time
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional
from urllib.parse import urlsplit

from . import timefmt
from .livefile import (
    DEFAULT_LEASE_DAYS, FEATURES, FROM_SINCE, INSTALL_ID, LANGUAGES, LIMITS, LIMITS_SINCE, MAX_DEVICES, PLATFORMS,
    STATE_FIELDS, TARGET_SINCE,
)
from .words import DEFAULT_WELCOME

Form = Mapping[str, list[str]]

MAX_WORDS = 500
_VERSION = re.compile(r'^\d{1,6}(\.\d{1,6}){0,3}(-[0-9A-Za-z.]{1,20})?$')
_ID = re.compile(r'^[A-Za-z0-9._-]{1,40}$')
# Control characters (newlines kept) and the marks that turn text around.
_UNSEEN = re.compile(r'[\x00-\x09\x0b-\x1f\x7f​-‏‪-‮⁦-⁩﻿]')
OLDER = ('limit', 'everyone', 'plan')
WELCOME_DAYS = (1, 3, 7)
# A share of copies: the ready-made ones (100 is every copy).
SHARES = (1, 5, 10, 25, 50, 100)
# A host name as a link may give it: letters, digits and hyphens, with dots.
_HOST = re.compile(r'^(?=.{4,253}\Z)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,62}\Z')
_LINK_BAD = re.compile(r'[\s<>"\'`\\{}|^]')
MAX_LINK = 300
MAX_LINK_WORDS = 40


class FormError(ValueError):
    """What is wrong with the form, said to the owner."""


@dataclass
class Change:
    kind: str
    state: dict[str, Any]
    message: str
    warnings: list[str] = field(default_factory=list)
    # When it starts, for a change set for later (and whether to keep it as
    # a plan instead of publishing it now).
    starts: Optional[int] = None
    plan: bool = False


def clean(value: str) -> str:
    text = str(value or '').replace('\r\n', '\n').replace('\r', '\n')
    text = _UNSEEN.sub('', text)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()


def one(form: Form, name: str, limit: int = 200) -> str:
    values = form.get(name) or ['']
    text = clean(values[0])
    if len(text) > limit:
        raise FormError(f'That is too long (at most {limit} characters).')
    return text


def checked(form: Form, name: str) -> bool:
    return one(form, name) in ('1', 'on', 'yes', 'true')


def words(form: Form, prefix: str, required: bool = False, what: str = 'words') -> dict[str, str]:
    """``{"en": ..., "sw": ...}`` from the fields ``<prefix>_<language>``."""

    out = {}
    for lang in LANGUAGES:
        text = one(form, f'{prefix}_{lang}', MAX_WORDS)
        if text:
            out[lang] = text
    if required and 'en' not in out:
        raise FormError(f'Write the {what} in English (other languages are optional).')
    if out and 'en' not in out:
        raise FormError('Write the words in English too: it is what everyone else sees.')
    return out


def version(form: Form, name: str, label: str, required: bool = False) -> str:
    text = one(form, name, 40).lstrip('vV')
    if not text:
        if required:
            raise FormError(f'Say the {label}, like 4.16.0.')
        return ''
    if not _VERSION.match(text):
        raise FormError(f'“{text}” is not a version like 4.16.0.')
    return text


def version_key(text: str) -> tuple:
    """For comparing versions as the app does: numbers, then a pre-release
    ('-beta') below the same numbers without one."""

    main, _, pre = str(text or '').lstrip('vV').partition('-')
    numbers = [int(p) if p.isdigit() else 0 for p in main.split('.')]
    while len(numbers) < 4:
        numbers.append(0)
    return (*numbers[:4], 0 if pre else 1, pre)


def is_newer(a: str, b: str) -> bool:
    return version_key(a) > version_key(b)


def platforms(form: Form) -> Optional[list[str]]:
    named = []
    for value in form.get('platforms') or []:
        name = clean(value).lower()
        if name not in PLATFORMS:
            raise FormError('Unknown platform.')
        if name not in named:
            named.append(name)
    # None, or all of them, is everyone.
    if not named or len(named) == len(PLATFORMS):
        return None
    return [p for p in PLATFORMS if p in named]


# ---------------------------------------------------------------------------
# Times
# ---------------------------------------------------------------------------


@dataclass
class Timing:
    start: Optional[int] = None  # None: now
    end: Optional[int] = None  # None: until undone
    older: str = 'limit'
    duration: Optional[int] = None  # when the end was given as a length


def _when(form: Form, name: str, tz: str, what: str) -> int:
    text = one(form, name, 40)
    if not text:
        raise FormError(f'Say {what}: a date and a time.')
    try:
        return timefmt.parse_local(text, tz)
    except ValueError:
        raise FormError(f'“{text}” is not a date and time.') from None


def timing(form: Form, now: float, tz: str = 'UTC', *, allow_start: bool = True) -> Timing:
    """When a pause, a switch or a notice starts and ends, from the form:
    ``start`` (now, at), ``start_at``; ``end`` (none, for, at), ``for``
    (a ready-made length or custom: ``for_n`` ``for_unit``), ``end_at``;
    ``older`` (limit, everyone, plan). An older form's ``hours`` still works."""

    out = Timing()
    hours = one(form, 'hours', 20).replace(',', '.')
    start_mode = one(form, 'start', 10) or 'now'
    end_mode = one(form, 'end', 10) or ('hours' if hours else 'none')
    if start_mode not in ('now', 'at') or end_mode not in ('none', 'for', 'at', 'hours'):
        raise FormError('Unknown choice of time.')
    if start_mode == 'at':
        if not allow_start:
            raise FormError('This cannot be set for later.')
        out.start = _when(form, 'start_at', tz, 'when it starts')
        if out.start <= now + 30:
            raise FormError('That start time has passed: choose “now”, or a time to come.')
        if out.start > now + timefmt.MAX_AHEAD:
            raise FormError('At most a year ahead.')
        older = one(form, 'older', 10) or 'limit'
        if older not in OLDER:
            raise FormError('Unknown choice for older apps.')
        out.older = older
    base = out.start or now
    if end_mode == 'hours':
        try:
            value = float(hours)
        except ValueError:
            raise FormError('Hours have to be a number, like 6 or 0.5.') from None
        if not (0 < value <= 24 * 366):
            raise FormError('Hours have to be more than 0 and at most a year.')
        out.duration = int(value * 3600)
        out.end = int(base + out.duration)
    elif end_mode == 'for':
        try:
            out.duration = timefmt.duration(one(form, 'for', 10), one(form, 'for_n', 12), one(form, 'for_unit', 6))
        except ValueError:
            raise FormError('Choose how long: one of the lengths, or a number of minutes, hours or days (up to a year).') from None
        out.end = int(base + out.duration)
    elif end_mode == 'at':
        out.end = _when(form, 'end_at', tz, 'when it ends')
        if out.end <= base + 60:
            raise FormError('The end has to come after the start (and after now).')
        if out.end > now + timefmt.MAX_AHEAD + 86400:
            raise FormError('At most a year ahead.')
    return out


def _at_least(entry: dict[str, Any], low: str, why: str = '') -> None:
    versions = dict(entry.get('versions') or {})
    current = str(versions.get('from') or '')
    high = str(versions.get('to') or '')
    if high and is_newer(low, high):
        raise FormError(why or (
            f'Only apps from {low} wait for a start time, and this is only for versions up to {high}: '
            'let every app have it, plan it, or start it now.'
        ))
    if not current or is_newer(low, current):
        current = low
    entry['versions'] = {'from': current, 'to': high}


def _floor(entry: dict[str, Any]) -> str:
    """The oldest version *entry* is for ('' when every version)."""

    versions = entry.get('versions')
    return str(versions.get('from') or '') if isinstance(versions, dict) else ''


def timed(entry: dict[str, Any], t: Timing, kind: str, tz: str, now: float) -> list[str]:
    """Put the times on *entry*; what the owner should know about them."""

    warnings = []
    if t.end:
        entry['until'] = t.end
    if not t.start:
        return warnings
    entry['from'] = t.start
    since = FROM_SINCE.get(kind)
    when = timefmt.both(t.start, tz, now)
    if t.older == 'plan':
        return warnings
    if since is None:
        if t.older != 'everyone':
            raise FormError('Apps show a notice as soon as they get it: none waits for its start time yet. '
                            'Plan it instead (publish it at its time), or show it now.')
        warnings.append(f'Apps show this notice as soon as they get it, not at {when}: none waits for a notice’s start time yet.')
    elif t.older == 'limit' and kind == 'notice':
        raise FormError(f'Apps older than {since} show a notice as soon as they get it, whatever its versions: '
                        'choose Every app, or Plan it.')
    elif _floor(entry) and not is_newer(since, _floor(entry)):
        # Already only for copies that wait for it (some copies only, say).
        warnings.append(f'Set for {when}: the apps it is for wait for that time.')
    elif t.older == 'limit':
        _at_least(entry, since)
        warnings.append(f'Set for {when}: only apps from {since} have it, and they wait for that time. '
                        f'Older apps are left out entirely.')
    else:
        warnings.append(f'Set for {when}. Apps older than {since} do not wait for the start time: '
                        'they act on it as soon as they get it (within about 20 minutes).')
    return warnings


def scoped(entry: dict[str, Any], form: Form, now: float) -> dict[str, Any]:
    """Platforms and versions, the optional narrowing of a pause or a switch."""

    named = platforms(form)
    if named:
        entry['platforms'] = named
    low = version(form, 'from', 'oldest version')
    high = version(form, 'to', 'newest version')
    if low and high and is_newer(low, high):
        raise FormError('The oldest version is newer than the newest one.')
    if low or high:
        entry['versions'] = {'from': low, 'to': high}
    return entry


def share(form: Form) -> Optional[int]:
    """A share of copies, 1 to 99 in a hundred; None for every copy.
    ``share`` is a ready-made one (or ``other``: then ``share_n``)."""

    picked = one(form, 'share', 10) or '100'
    if picked != 'other' and (not picked.isdigit() or int(picked) not in SHARES):
        raise FormError('Unknown share of apps.')
    text = one(form, 'share_n', 10) if picked == 'other' else picked
    if not text.isdigit() or not 1 <= int(text) <= 100:
        raise FormError('A share of apps is a whole number from 1 to 100.')
    return None if int(text) == 100 else int(text)


def install_ids(form: Form) -> list[str]:
    """``devices``: install ids, one per line (commas and spaces also part
    them), each 32 hex characters. Lower case, as the app makes them; each
    once, in the order given."""

    text = str((form.get('devices') or [''])[0] or '')
    if len(text) > MAX_DEVICES * 80:
        raise FormError(f'At most {MAX_DEVICES} devices at a time.')
    found: list[str] = []
    for number, line in enumerate(text.replace('\r', '\n').split('\n'), start=1):
        for token in re.split(r'[\s,;]+', line.strip()):
            token = token.strip('"\'')
            if not token:
                continue
            if not INSTALL_ID.match(token.lower()):
                shown = clean(token)[:40]
                raise FormError(f'Line {number}: “{shown}” is not an install id (32 characters, 0 to 9 and a to f).')
            if token.lower() not in found:
                found.append(token.lower())
    if len(found) > MAX_DEVICES:
        raise FormError(f'At most {MAX_DEVICES} devices at a time ({len(found)} given).')
    return found


def targeted(entry: dict[str, Any], form: Form) -> list[str]:
    """Some copies only: a steady share of them (``percent``) or the ones
    named by their install ids (``devices``). Both from 5.0, so the entry
    is kept to copies from 5.0. What the owner should know."""

    percent = share(form)
    named = install_ids(form)
    if percent and named:
        raise FormError('Choose a share of apps or a list of devices, not both.')
    if not percent and not named:
        return []
    if named:
        entry['devices'] = named
        who = f'{len(named)} device{"s" if len(named) != 1 else ""}'
    else:
        entry['percent'] = percent
        who = f'{percent}% of apps'
    _at_least(entry, TARGET_SINCE, why=(
        f'Only apps from {TARGET_SINCE} can tell whether they are among some apps, and this is only for older '
        'versions: widen the versions, or leave the share and the devices out.'
    ))
    return [f'For {who}: only apps from {TARGET_SINCE} can tell whether they are among them, so older apps are '
            'left out of it entirely.']


def hours_from_now(form: Form, now: float) -> Optional[int]:
    t = timing(form, now, allow_start=False)
    return t.end


def new_id(form: Form, prefix: str, now: float) -> str:
    typed = one(form, 'id', 40)
    if typed:
        if not _ID.match(typed):
            raise FormError('A name may have letters, digits, dots, dashes and underscores only.')
        return typed
    return f'{prefix}-{time.strftime("%Y%m%d-%H%M", time.gmtime(now))}'


def subject(text: str) -> str:
    line = ' '.join(clean(text).split())
    return line if len(line) <= 72 else line[:71].rstrip() + '…'


def message(text: str) -> str:
    """A commit's first line: what changed, and who did it."""

    return f'{subject(text)} (owner)'


def _next(state: dict[str, Any]) -> dict[str, Any]:
    return copy.deepcopy(state)


def _differs(kind: str, old: dict[str, Any], new: dict[str, Any], text: str, warnings: Optional[list[str]] = None,
             t: Optional[Timing] = None) -> Change:
    if old == new:
        raise FormError('Nothing would change: that is already how it is.')
    return Change(kind=kind, state=new, message=message(text), warnings=warnings or [],
                  starts=t.start if t else None, plan=bool(t and t.start and t.older == 'plan'))


def _later(t: Timing) -> str:
    if not t.start:
        return ''
    return ' from ' + time.strftime('%d %b %H:%M UTC', time.gmtime(t.start)).lstrip('0')


def welcome_entry(form: Form, now: float, start: Optional[float] = None,
                  pause: Optional[dict[str, Any]] = None) -> Optional[dict[str, Any]]:
    """The welcome back, when the form asks for one: its words (or the
    ready ones, in every language), shown for a few days after *start*.
    For the copies *pause* was for: its platforms, versions and devices,
    and for a share of copies its name too (a copy works out whether it is
    in a share from the name), so only copies that were paused celebrate."""

    if not checked(form, 'welcome'):
        return None
    text = words(form, 'welcome') or dict(DEFAULT_WELCOME)
    days_text = one(form, 'welcome_days', 3) or '3'
    if not days_text.isdigit() or int(days_text) not in WELCOME_DAYS:
        raise FormError('Show the welcome for 1, 3 or 7 days.')
    begin = start or now
    entry: dict[str, Any] = {
        'id': f'back-{time.strftime("%Y%m%d-%H%M", time.gmtime(begin))}',
        'text': text,
        'until': int(begin + int(days_text) * 86400),
    }
    if isinstance(pause, dict):
        for name in ('platforms', 'versions', 'devices', 'percent'):
            if pause.get(name):
                entry[name] = copy.deepcopy(pause[name])
        if pause.get('percent') and pause.get('id'):
            entry['id'] = str(pause['id'])[:40]
    return entry


# ---------------------------------------------------------------------------
# The changes
# ---------------------------------------------------------------------------


def pause(state: dict[str, Any], form: Form, now: float, tz: str = 'UTC') -> Change:
    t = timing(form, now, tz)
    entry: dict[str, Any] = {'id': new_id(form, 'pause', now)}
    text = words(form, 'text')
    if text:
        entry['text'] = text
    entry = scoped(entry, form, now)
    warnings = targeted(entry, form)
    warnings += timed(entry, t, 'pause', tz, now)
    new = _next(state)
    new['pause'] = entry
    if not t.start:
        # Paused now: a welcome from an earlier pause is spent.
        new.pop('welcome', None)
    said = text.get('en') or 'with the app’s own words'
    return _differs('pause', state, new, f'Pause {_who(entry) or "all copies"}{_later(t)}: {said}', warnings, t)


def _who(entry: dict[str, Any]) -> str:
    """'10% of copies', '2 devices', or '' for every copy."""

    if entry.get('devices'):
        count = len(entry['devices'])
        return f'{count} device{"s" if count != 1 else ""}'
    if entry.get('percent'):
        return f'{entry["percent"]}% of copies'
    return ''


def pause_end(state: dict[str, Any], form: Form, now: float, tz: str = 'UTC') -> Change:
    """Change when the pause in force ends (or that it ends only when undone),
    and optionally say a welcome back at that time."""

    if 'pause' not in state:
        raise FormError('Nothing is paused.')
    t = timing(form, now, tz, allow_start=False)
    new = _next(state)
    entry = new['pause']
    if t.end:
        entry['until'] = t.end
    else:
        entry.pop('until', None)
    welcome = welcome_entry(form, now, start=t.end, pause=state['pause']) if t.end else None
    if welcome:
        new['welcome'] = welcome
    if t.end:
        text = 'Pause ends ' + time.strftime('%d %b %H:%M UTC', time.gmtime(t.end)).lstrip('0')
    else:
        text = 'Pause holds until undone'
    return _differs('pause', state, new, text)


def pause_extend(state: dict[str, Any], form: Form, now: float) -> Change:
    """Move a timed pause's end later by a ready-made length."""

    pause_now = state.get('pause')
    if not isinstance(pause_now, dict) or not isinstance(pause_now.get('until'), (int, float)):
        raise FormError('Only a pause that ends by itself can be made longer.')
    key = one(form, 'by', 10)
    if key not in timefmt.DURATIONS:
        raise FormError('Unknown length.')
    seconds = timefmt.DURATIONS[key][0]
    new = _next(state)
    new['pause']['until'] = int(max(pause_now['until'], now) + seconds)
    return _differs('pause', state, new, f'Pause made {timefmt.DURATIONS[key][1]} longer')


def resume(state: dict[str, Any], form: Optional[Form] = None, now: Optional[float] = None) -> Change:
    if 'pause' not in state:
        raise FormError('Nothing is paused.')
    now = time.time() if now is None else now
    new = _next(state)
    was = new.pop('pause')
    welcome = welcome_entry(form or {}, now, pause=was if isinstance(was, dict) else None)
    if welcome:
        new['welcome'] = welcome
    said = f' with a welcome back: {welcome["text"].get("en", "")}' if welcome else ''
    return _differs('resume', state, new, f'Resume all copies{said}')


def clear_welcome(state: dict[str, Any]) -> Change:
    if 'welcome' not in state:
        raise FormError('There is no welcome back.')
    new = _next(state)
    new.pop('welcome')
    return _differs('welcome', state, new, 'Take the welcome back down')


def switch_off(state: dict[str, Any], form: Form, now: float, tz: str = 'UTC') -> Change:
    parts = []
    for value in form.get('part') or []:
        part = clean(value)[:40]
        if part not in FEATURES:
            raise FormError('Unknown part.')
        if part not in parts:
            parts.append(part)
    if not parts:
        raise FormError('Choose at least one part.')
    t = timing(form, now, tz)
    entry: dict[str, Any] = {}
    text = words(form, 'text')
    if text:
        entry['text'] = text
    entry = scoped(entry, form, now)
    warnings = targeted(entry, form)
    warnings += timed(entry, t, 'off', tz, now)
    new = _next(state)
    off = new.setdefault('off', {})
    for part in parts:
        off[part] = copy.deepcopy(entry)
    said = f': {text["en"]}' if text.get('en') else ''
    who = f' for {_who(entry)}' if _who(entry) else ''
    return _differs('off', state, new, f'Switch off {", ".join(parts)}{who}{_later(t)}{said}', warnings, t)


def switch_on(state: dict[str, Any], form: Form) -> Change:
    part = one(form, 'part', 40)
    off = state.get('off') or {}
    new = _next(state)
    if part == 'all':
        if not off:
            raise FormError('Nothing is switched off.')
        new.pop('off', None)
        return _differs('on', state, new, 'Switch every part back on')
    if part not in off:
        raise FormError('That part is not switched off.')
    del new['off'][part]
    if not new['off']:
        new.pop('off')
    return _differs('on', state, new, f'Switch {part} back on')


def link(form: Form) -> str:
    """``link``: an https address people can open from the notice, or ''."""

    text = one(form, 'link', MAX_LINK + 1)
    if not text:
        return ''
    if len(text) > MAX_LINK:
        raise FormError(f'The link is too long (at most {MAX_LINK} characters).')
    if _LINK_BAD.search(text) or not text.isascii():
        raise FormError('The link has characters a link cannot have (spaces, quotes or <>). Copy it from the address bar.')
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError:
        raise FormError('That is not a link.') from None
    if parts.scheme.lower() != 'https':
        raise FormError('The link has to start with https:// (a safe link).')
    host = (parts.hostname or '').lower()
    if '@' in parts.netloc or not _HOST.match(host) or (port is not None and not 1 <= port <= 65535):
        raise FormError('The link has to name a website, like https://example.com/news.')
    if host in ('localhost',) or host.endswith(('.local', '.localhost', '.internal')):
        raise FormError('The link has to be a public website.')
    return text


def notice(state: dict[str, Any], form: Form, now: float, tz: str = 'UTC') -> Change:
    text = words(form, 'text', required=True, what='notice')
    t = timing(form, now, tz)
    entry: dict[str, Any] = {'id': new_id(form, 'notice', now), 'text': text}
    address = link(form)
    label = words(form, 'link_text')
    if label and not address:
        raise FormError('Add the link the words on it are for, or leave those words out.')
    if any(len(v) > MAX_LINK_WORDS for v in label.values()):
        raise FormError(f'The words on the link are a few at most ({MAX_LINK_WORDS} characters), like “Read more”.')
    if address:
        entry['link'] = address
        if label:
            entry['link_text'] = label
    warnings = timed(entry, t, 'notice', tz, now)
    if address:
        warnings.append('Apps show the link only once the app knows how: those that do not yet show the words alone.')
    new = _next(state)
    if (state.get('notice') or {}).get('id') == entry['id']:
        warnings.append('This notice keeps the name of the one before: apps that showed that one will not show this.')
    new['notice'] = entry
    host = f' (link to {urlsplit(address).hostname})' if address else ''
    return _differs('notice', state, new, f'Notice{_later(t)}: {text["en"]}{host}', warnings, t)


def clear_notice(state: dict[str, Any]) -> Change:
    if 'notice' not in state:
        raise FormError('There is no notice.')
    new = _next(state)
    new.pop('notice')
    return _differs('notice', state, new, 'Take the notice down')


def release_warnings(target: str, releases: Optional[list[dict[str, Any]]], what: str,
                     wanted: Optional[list[str]] = None) -> list[str]:
    if releases is None:
        return [f'The list of releases could not be read: check that {target} is out before you publish.']
    match = next((r for r in releases if str(r.get('tag_name') or '').lstrip('vV') == target), None)
    if match is None:
        return [f'There is no release {target} on GitHub. {what}']
    out = []
    if match.get('prerelease'):
        out.append(f'{target} is a pre-release: apps on the normal channel may not be offered it.')
    have = {a.get('platform') for a in match.get('assets') or [] if a.get('platform')}
    if have:
        missing = [PLATFORMS[p] for p in (wanted or PLATFORMS) if p not in have]
        if missing:
            out.append(f'Release {target} has no file for {", ".join(missing)}: apps there cannot get it.')
    return out


def require(state: dict[str, Any], form: Form, releases: Optional[list[dict[str, Any]]]) -> Change:
    target = version(form, 'version', 'oldest version allowed', required=True)
    entry: dict[str, Any] = {'version': target}
    named = platforms(form)
    if named:
        entry['platforms'] = named
    notes = words(form, 'notes')
    if notes:
        entry['notes'] = notes
    new = _next(state)
    new['required'] = entry
    warnings = release_warnings(
        target, releases, 'Apps older than it would be told to update to a version they cannot get.', named,
    )
    return _differs('required', state, new, f'Require {target} or newer', warnings)


def clear_required(state: dict[str, Any]) -> Change:
    if 'required' not in state:
        raise FormError('No version is required.')
    new = _next(state)
    new.pop('required')
    return _differs('required', state, new, 'Stop requiring a version')


def emergency(state: dict[str, Any], form: Form, releases: Optional[list[dict[str, Any]]]) -> Change:
    target = version(form, 'version', 'version of the fix', required=True)
    start = version(form, 'from', 'oldest version it is for')
    if start and is_newer(start, target):
        raise FormError('“For apps from” is newer than the fix itself.')
    notes = words(form, 'notes', required=True, what='notes (what the fix puts right)')
    new = _next(state)
    new['emergency'] = {'version': target, 'from': start, 'notes': notes}
    warnings = release_warnings(target, releases, 'Apps would be told to fetch a fix that is not there.')
    if 'updates' in (state.get('off') or {}):
        warnings.append('Updating from inside the app is switched off (Parts): apps cannot fetch this fix until it is on.')
    who = f' for copies from {start}' if start else ''
    return _differs('emergency', state, new, f'Emergency fix {target}{who}: {notes["en"]}', warnings)


def clear_emergency(state: dict[str, Any]) -> Change:
    if 'emergency' not in state:
        raise FormError('There is no emergency fix.')
    new = _next(state)
    new.pop('emergency')
    return _differs('emergency', state, new, 'Take the emergency fix back')


def lease(state: dict[str, Any], form: Form) -> Change:
    text = one(form, 'days', 10).replace(',', '.')
    try:
        days = float(text)
    except ValueError:
        raise FormError('Days have to be a number (0 turns the lease off).') from None
    if not (0 <= days <= 3650):
        raise FormError('Days have to be between 0 and 3650.')
    entry: dict[str, Any] = {'days': int(days) if days.is_integer() else days}
    warnings = []
    if days > 0:
        words_ = words(form, 'text')
        if words_:
            entry['text'] = words_
        if checked(form, 'fresh'):
            entry['fresh'] = True
            warnings.append(
                f'Fresh files only: apps count only a file signed in the last {entry["days"]} days. '
                'This site signs a new file every time you publish; if you publish nothing for that long, '
                'use “Sign again now”, or every app stops until you do.'
            )
        if days < 3:
            warnings.append(f'Apps that are offline for more than {entry["days"]} days will stop until they connect.')
        what = f'Lease: {entry["days"]} days' + (', fresh files only' if entry.get('fresh') else '')
    else:
        what = 'Lease off'
    new = _next(state)
    new['lease'] = entry
    return _differs('lease', state, new, what, warnings)


def lease_built_in(state: dict[str, Any]) -> Change:
    if 'lease' not in state:
        raise FormError('The lease is already the one built in.')
    new = _next(state)
    new.pop('lease')
    return _differs('lease', state, new, f'Lease back to the built-in {DEFAULT_LEASE_DAYS} days')


TIME_UNITS = {'s': 1, 'min': 60, 'h': 3600}
SIZE_UNITS = {'KB': 1000, 'MB': 1_000_000}


def amount_words(name: str, value: float) -> str:
    """A limit's value as people say it: '2 min', '1.5 MB'."""

    from .describe import limit_value

    return limit_value(name, value)


def _limit_value(form: Form, name: str) -> Optional[int]:
    """One limit from the form: None for the built-in one."""

    spec = LIMITS[name]
    picked = one(form, name, 12) or 'default'
    if picked == 'default':
        return None
    if picked == 'custom':
        units = SIZE_UNITS if spec['unit'] == 'bytes' else TIME_UNITS
        unit = one(form, f'{name}_unit', 4)
        number = one(form, f'{name}_n', 12).replace(',', '.')
        if unit not in units:
            raise FormError(f'{spec["label"]}: choose a unit from the list.')
        try:
            amount = float(number)
        except ValueError:
            raise FormError(f'{spec["label"]}: say how much, as a number.') from None
        if not math.isfinite(amount):
            raise FormError(f'{spec["label"]}: say how much, as a number.')
        exact = amount * units[unit]
        if not math.isfinite(exact) or not spec['low'] <= exact <= spec['high']:
            raise FormError(f'{spec["label"]}: between {amount_words(name, spec["low"])} and '
                            f'{amount_words(name, spec["high"])}.')
        value = int(round(exact))
    elif picked.isdigit() and int(picked) in spec['presets']:
        value = int(picked)
    else:
        raise FormError(f'{spec["label"]}: unknown choice.')
    if not spec['low'] <= value <= spec['high']:
        raise FormError(f'{spec["label"]}: between {amount_words(name, spec["low"])} and '
                        f'{amount_words(name, spec["high"])}.')
    return None if value == spec['default'] else value


def limits(state: dict[str, Any], form: Form) -> Change:
    """The owner's limits for rooms (copies from 5.0, and the hub): each
    built in, a ready-made value or a typed one, within sensible bounds.
    A limit this site does not know (a newer app's) is kept as it is."""

    old = state.get('limits') if isinstance(state.get('limits'), dict) else {}
    entry: dict[str, Any] = {k: copy.deepcopy(v) for k, v in old.items() if k not in LIMITS}
    for name in LIMITS:
        value = _limit_value(form, name)
        if value is not None:
            entry[name] = value
    effective = {name: entry.get(name, spec['default']) for name, spec in LIMITS.items()}
    if effective['idle_end'] <= effective['idle_remind']:
        raise FormError('The music has to end after the reminder: make “End a room’s paused music” longer than '
                        '“Remind a room its music is paused”.')
    new = _next(state)
    if entry:
        new['limits'] = {name: entry[name] for name in [*LIMITS, *entry] if name in entry}
    else:
        new.pop('limits', None)
    said = ', '.join(f'{LIMITS[n]["short"]} {amount_words(n, v)}' for n, v in entry.items() if n in LIMITS)
    warnings = [f'Apps from {LIMITS_SINCE} and the rooms relay take these at once; older apps have no such limits.']
    return _differs('limits', state, new, f'Limits: {said}' if said else 'Limits back to the built-in ones', warnings)


def limits_built_in(state: dict[str, Any]) -> Change:
    if not state.get('limits'):
        raise FormError('The limits are already the built-in ones.')
    new = _next(state)
    new.pop('limits')
    return _differs('limits', state, new, 'Limits back to the built-in ones')


def resign(state: dict[str, Any]) -> Change:
    """The same state, signed again: a new version and a new signing time."""

    return Change(kind='resign', state=_next(state), message=message('Sign the control file again'))


def restore(state: dict[str, Any], old: dict[str, Any], old_version: int, gone: list[str]) -> Change:
    """Everything as it was in an earlier file (what has ended since left
    out), signed now as the next version."""

    new = {name: copy.deepcopy(old[name]) for name in STATE_FIELDS if name in old}
    warnings = [f'Left out, because it has ended since: {g}.' for g in gone]
    return _differs('restore', state, new, f'Restore the state of version {old_version}', warnings)

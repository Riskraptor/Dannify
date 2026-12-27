"""The control state in plain words, for the dashboard and for the page
that shows what a change will do before it goes out.

Times are said in the owner's time zone and in UTC, side by side: the zone
is set per request (ZONE), UTC when nothing set it.
"""

from __future__ import annotations

import contextvars
from typing import Any

from . import timefmt
from .livefile import DEFAULT_LEASE_DAYS, FEATURES, LIMITS, PLATFORMS, STATE_FIELDS

ZONE: contextvars.ContextVar[str] = contextvars.ContextVar('zone', default='UTC')


def when(stamp: float, now: float) -> str:
    """'Today 18:00 EAT · 15:00 UTC (in 5 h 20 min)'."""

    text = timefmt.both(stamp, ZONE.get(), now)
    gap = stamp - now
    span = timefmt.span(gap)
    return f'{text} (in {span})' if gap > 0 else f'{text} ({span} ago)'


def _span(seconds: int) -> str:
    return timefmt.span(seconds)


def words(value: Any) -> str:
    """The English words (or the first there are)."""

    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return str(value.get('en') or next((v for v in value.values() if isinstance(v, str)), '') or '')
    return ''


# What a stored change message says (changes.message: the commit's subject,
# kept as it was written) and what the owner reads on screen instead.
_STORED_WORDS = ((' all copies', ' all apps'), ('% of copies', '% of apps'), (' for copies from ', ' for apps from '))


def on_screen(text: str) -> str:
    """A stored change message (history, plans, activity) in the words the
    site uses: "apps", never "copies". Only the phrases the site itself
    wrote are changed; the record stays as it was."""

    for stored, shown in _STORED_WORDS:
        text = text.replace(stored, shown)
    return text


def languages(value: Any) -> str:
    if isinstance(value, dict) and len(value) > 1:
        return ' Also in: ' + ', '.join(sorted(k for k in value if k != 'en')) + '.'
    return ''


def quoted(value: Any, fallback: str = "the app's own words") -> str:
    text = words(value)
    return f'“{text}”' if text else f'({fallback})'


def sentence(text: str) -> str:
    """*text* with a full stop, unless it ends in one already (inside its
    closing quote too)."""

    bare = text.rstrip().rstrip('”')
    return text if bare.endswith(('.', '!', '?', '…')) else text + '.'


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def who(entry: Any) -> str:
    """'for 10% of apps', 'for 2 devices', or '' for every app."""

    if not isinstance(entry, dict):
        return ''
    devices = entry.get('devices')
    if isinstance(devices, list) and devices:
        return f'for {len(devices)} device{"s" if len(devices) != 1 else ""}'
    percent = entry.get('percent')
    if _number(percent) and 0 < percent < 100:
        return f'for {percent:g}% of apps'
    return ''


def scope(entry: Any, now: float) -> str:
    """Who it is for and how long: '' when everyone, now, until undone."""

    if not isinstance(entry, dict):
        return ''
    parts = []
    if who(entry):
        parts.append(who(entry))
    platforms = entry.get('platforms')
    if isinstance(platforms, list) and platforms:
        parts.append('only on ' + ', '.join(PLATFORMS.get(str(p), str(p)) for p in platforms))
    versions = entry.get('versions')
    if isinstance(versions, dict):
        low, high = str(versions.get('from') or ''), str(versions.get('to') or '')
        if low and high:
            parts.append(f'versions {low} to {high}')
        elif low:
            parts.append(f'version {low} and newer')
        elif high:
            parts.append(f'version {high} and older')
    start = entry.get('from')
    if _number(start):
        parts.append(('starts ' if start > now else 'started ') + when(start, now))
    until = entry.get('until')
    if _number(until):
        parts.append(('ended ' if until <= now else 'ends by itself ') + when(until, now))
    return '; '.join(parts)


def _with_scope(text: str, entry: Any, now: float) -> str:
    extra = scope(entry, now)
    return f'{text} ({extra})' if extra else text


def waiting(entry: Any, now: float) -> bool:
    return isinstance(entry, dict) and _number(entry.get('from')) and entry['from'] > now


def pause_line(pause: Any, now: float) -> str:
    if not pause:
        return 'Every app runs.'
    pause = pause if isinstance(pause, dict) else {}
    lead = 'Every app will be paused' if waiting(pause, now) else 'Every app is paused'
    return sentence(_with_scope(f'{lead}, showing {quoted(pause.get("text"))}', pause, now)) + languages(pause.get('text'))


def off_line(name: str, entry: Any, now: float) -> str:
    entry = entry if isinstance(entry, dict) else {}
    label = FEATURES.get(name, f'{name} (a part this site does not know)')
    text = words(entry.get('text'))
    said = f', saying “{text}”' if text else ''
    verb = 'will be switched off' if waiting(entry, now) else 'switched off'
    return sentence(_with_scope(f'{label} {verb}{said}', entry, now))


def link_host(notice: Any) -> str:
    from urllib.parse import urlsplit

    address = notice.get('link') if isinstance(notice, dict) else None
    if not isinstance(address, str) or not address:
        return ''
    try:
        return urlsplit(address).hostname or ''
    except ValueError:
        return ''


def notice_line(notice: Any, now: float) -> str:
    if not isinstance(notice, dict):
        return 'No notice.'
    host = link_host(notice)
    said = words(notice.get('link_text')) or 'a link'
    extra = f' With “{said}” opening {host}.' if host and said != 'a link' else (f' With a link to {host}.' if host else '')
    return (sentence(_with_scope(f'Everyone sees once: {quoted(notice.get("text"), "no words")}', notice, now))
            + extra + languages(notice.get('text')))


def welcome_line(welcome: Any, now: float) -> str:
    if not isinstance(welcome, dict):
        return 'No welcome back.'
    return sentence(_with_scope(
        f'Apps from 4.18 celebrate once, when not paused: {quoted(welcome.get("text"), "no words")}', welcome, now,
    )) + languages(welcome.get('text'))


def required_line(required: Any) -> str:
    if not isinstance(required, dict):
        return 'Any version may be used.'
    platforms = required.get('platforms')
    where = (' on ' + ', '.join(PLATFORMS.get(str(p), str(p)) for p in platforms)) if isinstance(platforms, list) and platforms else ''
    notes = words(required.get('notes'))
    return sentence(f'Apps older than {required.get("version")}{where} must update before they can be used' + (f', told “{notes}”' if notes else ''))


def emergency_line(emergency: Any) -> str:
    if not isinstance(emergency, dict):
        return 'No emergency fix.'
    start = emergency.get('from')
    who = f'apps from {start}' if start else 'every older app'
    return sentence(f'Emergency fix {emergency.get("version")} for {who}: {quoted(emergency.get("notes"), "no notes")}')


def lease_line(lease: Any) -> str:
    if not isinstance(lease, dict):
        return f'{DEFAULT_LEASE_DAYS} days, as built into the app (from 4.17): an app that has not heard from you for that long stops until it connects.'
    days = lease.get('days')
    if not _number(days) or days <= 0:
        return 'Off: apps run offline for as long as they like.'
    fresh = ' Only a file signed within that time counts.' if lease.get('fresh') is True else ''
    return f'{_days(days)} days: an app that has not heard from you for that long stops until it connects.{fresh}'


def limit_value(name: str, value: Any) -> str:
    """'2 min', '1.5 MB'."""

    if not _number(value) or not -1e15 < value < 1e15:
        return str(value)[:40]
    if LIMITS.get(name, {}).get('unit') == 'bytes':
        if value >= 1_000_000:
            return f'{value / 1_000_000:.2f}'.rstrip('0').rstrip('.') + ' MB'
        return f'{value / 1000:.0f} KB'
    return timefmt.span(int(value))


def limits_lines(limits: Any) -> list[str]:
    """Each limit set in the file, in words; the rest are built in."""

    if not isinstance(limits, dict) or not limits:
        return ['Limits: the built-in ones (apps from 5.0).']
    out = []
    for name, value in limits.items():
        spec = LIMITS.get(name)
        if spec is None:
            out.append(f'Limit {name} (one this site does not know): {value}.')
        else:
            out.append(f'{spec["label"]}: {limit_value(name, value)} (built in: {limit_value(name, spec["default"])}).')
    return out


def limits_line(limits: Any) -> str:
    if not isinstance(limits, dict) or not limits:
        return 'The built-in ones, for apps from 5.0 and the rooms relay.'
    said = '; '.join(f'{LIMITS[n]["short"] if n in LIMITS else n} {limit_value(n, v)}' for n, v in limits.items())
    return sentence(said[0].upper() + said[1:]) + ' Everything else as built in.'


def _days(value: Any) -> str:
    return str(int(value)) if float(value).is_integer() else str(value)


LABELS = {
    'pause': 'Pause', 'off': 'Parts switched off', 'notice': 'Notice', 'required': 'Required version',
    'emergency': 'Emergency fix', 'lease': 'Lease', 'welcome': 'Welcome back', 'limits': 'Limits',
}


def field_lines(name: str, value: Any, now: float) -> list[str]:
    if name == 'pause':
        return [pause_line(value, now)]
    if name == 'off':
        if not isinstance(value, dict) or not value:
            return ['Nothing is switched off.']
        return [off_line(part, entry, now) for part, entry in value.items()]
    if name == 'notice':
        return [notice_line(value, now)]
    if name == 'required':
        return [required_line(value)]
    if name == 'emergency':
        return [emergency_line(value)]
    if name == 'lease':
        return [lease_line(value)]
    if name == 'welcome':
        return [welcome_line(value, now)]
    if name == 'limits':
        return limits_lines(value)
    return []


def changes(old: dict[str, Any], new: dict[str, Any], now: float) -> tuple[list[str], list[str]]:
    """(what changes, what stays as it is), in plain words."""

    changed: list[str] = []
    kept: list[str] = []
    for name in STATE_FIELDS:
        before, after = old.get(name), new.get(name)
        if name == 'off':
            before = before if isinstance(before, dict) else {}
            after = after if isinstance(after, dict) else {}
            for part in list(before) + [p for p in after if p not in before]:
                label = FEATURES.get(part, part)
                if part not in after:
                    changed.append(f'{label}: switched back on.')
                elif part not in before:
                    changed.append(off_line(part, after[part], now))
                elif before[part] != after[part]:
                    changed.append('Changed: ' + off_line(part, after[part], now))
                else:
                    kept.append(off_line(part, after[part], now))
            continue
        if name == 'limits':
            before = before if isinstance(before, dict) else {}
            after = after if isinstance(after, dict) else {}
            for key in list(before) + [k for k in after if k not in before]:
                spec = LIMITS.get(key, {'label': key, 'default': None})
                old_v = before.get(key, spec['default'])
                new_v = after.get(key, spec['default'])
                label = spec['label']
                if old_v == new_v:
                    kept.append(f'{label}: {limit_value(key, new_v)}.')
                elif new_v is None:
                    changed.append(f'{label}: no longer set (was {limit_value(key, old_v)}).')
                else:
                    back = ', as built in' if key not in after else ''
                    changed.append(f'{label}: {limit_value(key, old_v)} → {limit_value(key, new_v)}{back}.')
            continue
        if before == after:
            if after is not None:
                kept.extend(field_lines(name, after, now))
            continue
        if name == 'pause':
            changed.append(pause_line(after, now) if after else 'Every app runs again: the pause ends.')
        elif name == 'notice':
            changed.append(notice_line(after, now) if after else 'The notice is taken down.')
        elif name == 'required':
            changed.append(required_line(after) if after else 'No version is required any more.')
        elif name == 'emergency':
            changed.append(emergency_line(after) if after else 'The emergency fix is taken back.')
        elif name == 'lease':
            changed.append('Lease: ' + lease_line(after))
        elif name == 'welcome':
            changed.append(welcome_line(after, now) if after else 'The welcome back is taken down.')
    return changed, kept

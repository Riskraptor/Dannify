"""Times as the owner reads them: in their own time zone and in UTC, side
by side, and times typed in their own zone turned into the Unix seconds
the control file carries.

Nothing here reads the clock: every function takes ``now`` when it needs
it, so tests can move time.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone, tzinfo
from functools import lru_cache
from typing import Optional

DEFAULT_ZONE = 'Africa/Nairobi'

# The zones offered in Settings (any other valid IANA name is taken too).
ZONES = (
    'Africa/Nairobi', 'Africa/Lagos', 'Africa/Cairo', 'Africa/Johannesburg', 'Africa/Accra', 'Africa/Kampala',
    'Africa/Dar_es_Salaam', 'Africa/Addis_Ababa', 'Africa/Kigali', 'Africa/Casablanca',
    'UTC', 'Europe/London', 'Europe/Lisbon', 'Europe/Paris', 'Europe/Berlin', 'Europe/Madrid', 'Europe/Rome',
    'Europe/Istanbul', 'Europe/Moscow', 'Asia/Dubai', 'Asia/Karachi', 'Asia/Kolkata', 'Asia/Dhaka',
    'Asia/Bangkok', 'Asia/Singapore', 'Asia/Shanghai', 'Asia/Tokyo', 'Australia/Sydney', 'Pacific/Auckland',
    'America/Sao_Paulo', 'America/Mexico_City', 'America/New_York', 'America/Chicago', 'America/Denver',
    'America/Los_Angeles', 'America/Toronto',
)
_ZONE = re.compile(r'^(UTC|[A-Z][A-Za-z_]{1,30}(/[A-Za-z0-9_+-]{1,30}){1,2})$')
_LOCAL = re.compile(r'^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2}))?$')
# A year either side of now is all a control file's times need.
MAX_AHEAD = 366 * 86400

# Ready-made lengths for a pause, a switch or a notice.
DURATIONS: dict[str, tuple[int, str]] = {
    '15m': (15 * 60, '15 min'),
    '30m': (30 * 60, '30 min'),
    '1h': (3600, '1 hour'),
    '2h': (2 * 3600, '2 hours'),
    '6h': (6 * 3600, '6 hours'),
    '12h': (12 * 3600, '12 hours'),
    '1d': (86400, '1 day'),
    '3d': (3 * 86400, '3 days'),
    '1w': (7 * 86400, '1 week'),
}
UNITS: dict[str, tuple[int, str]] = {'min': (60, 'minutes'), 'h': (3600, 'hours'), 'd': (86400, 'days')}


@lru_cache(maxsize=64)
def zone(name: str) -> tzinfo:
    """The zone called *name*; ValueError when there is none."""

    if name == 'UTC':
        return timezone.utc
    if not _ZONE.match(name or ''):
        raise ValueError('not a time zone')
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise ValueError('not a time zone') from None


def valid_zone(name: str) -> bool:
    try:
        zone(name)
    except ValueError:
        return False
    return True


def safe_zone(name: Optional[str]) -> str:
    return name if name and valid_zone(name) else DEFAULT_ZONE


def local(ts: float, tz: str) -> datetime:
    return datetime.fromtimestamp(ts, timezone.utc).astimezone(zone(tz))


def offset(ts: float, tz: str) -> str:
    """'UTC+3', 'UTC−5:30', 'UTC'."""

    delta = local(ts, tz).utcoffset() or timedelta(0)
    minutes = int(delta.total_seconds() // 60)
    if not minutes:
        return 'UTC'
    sign = '+' if minutes > 0 else '−'
    hours, rest = divmod(abs(minutes), 60)
    return f'UTC{sign}{hours}' + (f':{rest:02d}' if rest else '')


def abbrev(ts: float, tz: str) -> str:
    """The zone's short name at that time ('EAT'), or its offset when it
    has none of its own ('+03' becomes 'UTC+3')."""

    if tz == 'UTC':
        return 'UTC'
    name = local(ts, tz).tzname() or ''
    if not name or name[0] in '+-' or name.isdigit():
        return offset(ts, tz)
    return name


def clock(ts: float, tz: str, seconds: bool = False) -> str:
    return local(ts, tz).strftime('%H:%M:%S' if seconds else '%H:%M')


def day(ts: float, tz: str, now: float) -> str:
    """'Today', 'Tomorrow', 'Yesterday', 'Mon 26 Oct', or with the year
    when it is not this one."""

    when, today = local(ts, tz).date(), local(now, tz).date()
    gap = (when - today).days
    if gap == 0:
        return 'Today'
    if gap == 1:
        return 'Tomorrow'
    if gap == -1:
        return 'Yesterday'
    found = local(ts, tz)
    text = f'{found:%a} {found.day} {found:%b}'
    return text if when.year == today.year else f'{text} {when.year}'


def stamp(ts: float, tz: str, now: float) -> str:
    """'Today 18:00 EAT'."""

    return f'{day(ts, tz, now)} {clock(ts, tz)} {abbrev(ts, tz)}'


def utc(ts: float, now: Optional[float] = None) -> str:
    """'15:00 UTC', with the day when it is not the same day in UTC."""

    when = datetime.fromtimestamp(ts, timezone.utc)
    if now is not None and when.date() == datetime.fromtimestamp(now, timezone.utc).date():
        return when.strftime('%H:%M UTC')
    return f'{when:%a} {when.day} {when:%b %H:%M} UTC'


def both(ts: float, tz: str, now: float) -> str:
    """'Today 18:00 EAT · 15:00 UTC' (one of them when the zone is UTC)."""

    mine = stamp(ts, tz, now)
    if tz == 'UTC':
        return mine
    return f'{mine} · {utc(ts, now)}'


def iso(ts: float) -> str:
    """For <time datetime>: '2026-10-26T15:00:00Z'."""

    return datetime.fromtimestamp(ts, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def span(seconds: float) -> str:
    """'2 d 4 h', '5 h 20 min', '12 min', '40 s'."""

    seconds = int(abs(seconds))
    days, rest = divmod(seconds, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, secs = divmod(rest, 60)
    if days:
        return f'{days} d {hours} h' if hours else f'{days} d'
    if hours:
        return f'{hours} h {minutes} min' if minutes else f'{hours} h'
    if minutes:
        return f'{minutes} min'
    return f'{max(secs, 1)} s'


def relative(ts: float, now: float) -> str:
    gap = ts - now
    if abs(gap) < 30:
        return 'now'
    return f'in {span(gap)}' if gap > 0 else f'{span(gap)} ago'


def parse_local(text: str, tz: str) -> int:
    """Unix seconds for 'YYYY-MM-DDTHH:MM' read in *tz* (what an
    <input type="datetime-local"> sends). ValueError when it is not one."""

    found = _LOCAL.match(str(text or '').strip())
    if not found:
        raise ValueError('not a date and time')
    year, month, dom, hour, minute = (int(found[i]) for i in range(1, 6))
    second = int(found[6] or 0)
    if not 2000 <= year <= 2200:
        raise ValueError('not a date and time')
    try:
        when = datetime(year, month, dom, hour, minute, second, tzinfo=zone(tz))
    except ValueError:
        raise ValueError('not a date and time') from None
    return int(when.timestamp())


def parse_iso(text: str) -> Optional[float]:
    """Unix seconds for an ISO 8601 time as APIs give it
    ('2026-10-25T10:00:00.123Z'), or None."""

    try:
        found = datetime.fromisoformat(str(text or '').strip().replace('Z', '+00:00'))
    except ValueError:
        return None
    if found.tzinfo is None:
        found = found.replace(tzinfo=timezone.utc)
    return found.timestamp()


def to_input(ts: float, tz: str) -> str:
    """The value an <input type="datetime-local"> shows for *ts*."""

    return local(ts, tz).strftime('%Y-%m-%dT%H:%M')


def duration(key: str, number: str = '', unit: str = '') -> int:
    """Seconds for a ready-made length ('1h') or a typed one ('custom', '90',
    'min'). ValueError when it is neither."""

    if key in DURATIONS:
        return DURATIONS[key][0]
    if key != 'custom':
        raise ValueError('unknown length')
    text = str(number or '').strip().replace(',', '.')
    if unit not in UNITS:
        raise ValueError('unknown unit')
    try:
        value = float(text)
    except ValueError:
        raise ValueError('not a number') from None
    seconds = value * UNITS[unit][0]
    if not (60 <= seconds <= MAX_AHEAD):
        raise ValueError('out of range')
    return int(seconds)


def duration_words(seconds: int) -> str:
    for _key, (length, words) in DURATIONS.items():
        if length == seconds:
            return words
    return span(seconds)

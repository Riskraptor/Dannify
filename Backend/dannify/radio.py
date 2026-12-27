"""Live radio, from Radio Browser (radio-browser.info).

Radio Browser is an open directory of more than 50,000 stations kept by the
people who listen to them; its data is free for anyone to use (CC0). This asks
it what is there: the stations near someone, the most played, a country's, a
genre's, or one by name. Playing a station is radio_stream.py's.

How it asks is how Radio Browser asks to be asked:

* Its servers are found by looking up ``all.api.radio-browser.info`` and the
  name of each address, never one server written in; the list is shuffled and
  the next one is tried when one does not answer.
* Every request says it is Dannify, and which version.
* A station played is reported to it (``/json/url/<uuid>``): that is how it
  knows which stations people listen to, and it asks every app to.

Nothing about the listener is sent. "Near you" is worked out from the country
Dannify already uses for special days and the place the device's time zone is
named after (radio_zones.py): no location is asked for, and no coordinates
leave the device except that city's, rounded, when it asks for stations around
it.

Some stations people listen to most are not in Radio Browser at all; the app
ships its own short list of them (radio_extra.json, see "Stations Radio
Browser does not have" below), and they are put in the lists where they belong.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import math
import pkgutil
import random
import re
import socket
import sys
import threading
import time
import unicodedata
from collections import Counter, OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median
from typing import Any, Callable, Iterable, Optional
from urllib.parse import urlsplit

import requests
from loguru import logger

from . import __version__
from .radio_zones import LINKS, ZONES

USER_AGENT = f'Dannify/{__version__}'
DNS_NAME = 'all.api.radio-browser.info'
# Only when the name above cannot be looked up at all (no DNS where Dannify
# runs): the servers Radio Browser has kept up for years.
FALLBACK_SERVERS = ('de1.api.radio-browser.info', 'de2.api.radio-browser.info', 'fi1.api.radio-browser.info')
SERVERS_FOR = 3600.0  # how long a looked-up list is kept, in seconds
TIMEOUT = (5, 15)
LISTS_FOR = 600.0  # a list asked again within this is the same list
COUNTRIES_FOR = 86400.0

_UUID = re.compile(r'^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$')
_CODE = re.compile(r'^[A-Z]{2}$')


class RadioError(Exception):
    """Radio Browser could not be asked. ``reason`` is ``offline`` when no
    server could even be reached, ``unavailable`` when they answered badly."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


# ---------------------------------------------------------------------------
# Servers
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_servers: list[str] = []
_servers_at = 0.0
_http: Optional[requests.Session] = None


def _session() -> requests.Session:
    global _http
    with _lock:
        if _http is None:
            made = requests.Session()
            made.headers['User-Agent'] = USER_AGENT
            made.headers['Accept'] = 'application/json'
            _http = made
        return _http


def _look_up() -> list[str]:
    """The servers' names, from the addresses ``all.api`` has and the name
    each address gives back."""

    try:
        found = socket.getaddrinfo(DNS_NAME, 443, proto=socket.IPPROTO_TCP)
    except OSError:
        return []
    names: list[str] = []
    for address in sorted({entry[4][0] for entry in found}):
        try:
            name = socket.gethostbyaddr(address)[0].rstrip('.').lower()
        except OSError:
            continue
        if name.endswith('.api.radio-browser.info') and name not in names:
            names.append(name)
    return names


def servers() -> list[str]:
    """Radio Browser's servers, in the order to try them."""

    global _servers, _servers_at
    with _lock:
        if _servers and time.monotonic() - _servers_at < SERVERS_FOR:
            return list(_servers)
    names = _look_up() or list(FALLBACK_SERVERS)
    random.shuffle(names)
    with _lock:
        _servers = names
        _servers_at = time.monotonic()
        return list(_servers)


def _put_last(host: str) -> None:
    """A server that did not answer is tried last from now on."""

    with _lock:
        if host in _servers and _servers[-1] != host:
            _servers.remove(host)
            _servers.append(host)


def ask(path: str, params: Optional[dict[str, Any]] = None) -> Any:
    """*path* on the first server that answers, as JSON."""

    reached = False
    for host in servers():
        try:
            reply = _session().get(f'https://{host}{path}', params=params, timeout=TIMEOUT)
        except (requests.ConnectionError, requests.Timeout) as exc:
            logger.info('Radio Browser: {} did not answer ({})', host, type(exc).__name__)
            _put_last(host)
            continue
        except requests.RequestException as exc:
            logger.info('Radio Browser: {} failed ({})', host, type(exc).__name__)
            _put_last(host)
            continue
        reached = True
        if reply.status_code != 200:
            logger.info('Radio Browser: {} answered {}', host, reply.status_code)
            _put_last(host)
            continue
        try:
            return reply.json()
        except ValueError:
            _put_last(host)
            continue
    raise RadioError('unavailable' if reached else 'offline')


# ---------------------------------------------------------------------------
# Stations
# ---------------------------------------------------------------------------

# Every station handed to the window, by uuid: what the stream and the logo
# are looked up in, so neither ever fetches an address the window made up.
_known: 'OrderedDict[str, dict[str, Any]]' = OrderedDict()
KNOWN_MOST = 4000


def _remember(station: dict[str, Any]) -> None:
    with _lock:
        _known.pop(station['uuid'], None)
        _known[station['uuid']] = station
        while len(_known) > KNOWN_MOST:
            _known.popitem(last=False)


def _number(value: Any) -> Optional[float]:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    return n if math.isfinite(n) else None


def _web(value: Any, most: int = 2048) -> str:
    text = str(value or '').strip()
    return text if text.lower().startswith(('http://', 'https://')) and len(text) <= most and ' ' not in text else ''


def station_of(raw: Any) -> Optional[dict[str, Any]]:
    """One station from Radio Browser's answer, as the window gets it, or None
    for one that cannot be played (no name, no address)."""

    if not isinstance(raw, dict):
        return None
    uuid = str(raw.get('stationuuid') or '').lower()
    if not _UUID.match(uuid):
        return None
    # Its last check failed: not working now, whatever else is listed for it.
    if raw.get('lastcheckok') in (0, '0', False):
        return None
    station = _fields(raw, uuid)
    if station:
        _remember(station)
    return station


def _fields(raw: dict[str, Any], uuid: str) -> Optional[dict[str, Any]]:
    """A station's fields, from a listing in Radio Browser's shape (its own,
    or one of radio_extra.json's put in it), or None with no name or address."""

    name = ' '.join(str(raw.get('name') or '').split())[:120]
    if not name:
        return None
    urls: list[str] = []
    more = raw.get('urls') if isinstance(raw.get('urls'), list) else []
    for value in (raw.get('url_resolved'), raw.get('url'), *more):
        url = _web(value)
        if url and url not in urls:
            urls.append(url)
    urls = urls[:4]
    if not urls:
        return None
    lat, lon = _number(raw.get('geo_lat')), _number(raw.get('geo_long'))
    # (0, 0) is where a missing place lands, in the sea off Africa.
    if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
        lat = lon = None
    code = str(raw.get('countrycode') or '').upper()
    tags = []
    for tag in str(raw.get('tags') or '').split(','):
        tag = ' '.join(tag.split())[:30]
        if tag and tag.lower() not in (t.lower() for t in tags):
            tags.append(tag)
    codec = str(raw.get('codec') or '').upper()[:12]
    try:
        bitrate = max(0, int(raw.get('bitrate') or 0))
    except (TypeError, ValueError):
        bitrate = 0
    def count(key: str) -> int:
        try:
            return max(0, int(raw.get(key) or 0))
        except (TypeError, ValueError):
            return 0

    clicks = count('clickcount')
    language = str(raw.get('language') or '').split(',')[0].strip()
    # Only a language's name: some listings have an address run into it.
    if not re.fullmatch(r"[^\W\d_][^\W\d_ '-]*(?:[ '-][^\W\d_]+){0,2}", language) or len(language) > 24:
        language = ''
    return {
        'uuid': uuid,
        'name': name,
        'urls': urls,
        'favicon': _web(raw.get('favicon'), 1024),
        'homepage': _web(raw.get('homepage'), 1024),
        'tags': tags[:6],
        'countrycode': code if _CODE.match(code) else '',
        'state': ' '.join(str(raw.get('state') or '').split())[:60],
        'codec': '' if codec == 'UNKNOWN' else codec,
        'bitrate': bitrate if bitrate < 10000 else 0,
        'hls': raw.get('hls') in (1, '1', True) or any('.m3u8' in u.lower() for u in urls),
        'lat': lat,
        'lon': lon,
        'clicks': clicks,
        'votes': count('votes'),
        'language': language,
    }


def _same_key(station: dict[str, Any]) -> str:
    """What makes two listings the same station: the name, and the stream
    (its server and path; the scheme and any ticket in the query aside)."""

    stream = urlsplit(station['urls'][0])
    return f"{station['name'].casefold()}|{(stream.hostname or '').lower()}{stream.path.rstrip('/')}"


def stations_of(answer: Any) -> list[dict[str, Any]]:
    """Radio Browser's answer as stations, each once: one listed several
    times (the same name and the same stream) is kept as its most played."""

    out: list[dict[str, Any]] = []
    by_uuid: set[str] = set()
    by_key: dict[str, int] = {}
    for raw in answer if isinstance(answer, list) else []:
        station = station_of(raw)
        if not station or station['uuid'] in by_uuid:
            continue
        by_uuid.add(station['uuid'])
        key = _same_key(station)
        if key in by_key:
            at = by_key[key]
            if station['clicks'] > out[at]['clicks']:
                out[at] = station
            continue
        by_key[key] = len(out)
        out.append(station)
    return out


def dedupe(stations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Stations from several answers, each once (as stations_of has it)."""

    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for station in stations:
        keys = (station['uuid'], _same_key(station))
        if keys[0] in seen or keys[1] in seen:
            continue
        seen.update(keys)
        out.append(station)
    return out


# ---------------------------------------------------------------------------
# Stations Radio Browser does not have
# ---------------------------------------------------------------------------

# Some of the stations most listened to in a country are not in Radio Browser
# at all (in Kenya: NRG, Milele, Kass FM, Radio Maisha...). radio_extra.json,
# shipped with the app, lists them, each with its official stream, checked by
# hand. They go in every list where they belong as Radio Browser's do, under
# ids of their own ("dn-", the country and the name: never a Radio Browser
# uuid), and are played through the same relay with the same care
# (radio_stream.py fetches nothing on this device or its network). A play of
# one is never told to Radio Browser (click): it does not list them.
_SHIPPED_EXTRA = Path(__file__).with_name('radio_extra.json')
EXTRA_FILE = _SHIPPED_EXTRA
EXTRA_PREFIX = 'dn-'
_EXTRA_ID = re.compile(r'^dn-[a-z0-9-]{1,37}$')
# One extra station after every this many of Radio Browser's in a country's
# list, and in a list for the whole world.
EXTRA_EVERY = 2
EXTRA_EVERY_WORLD = 4

_extra_lock = threading.Lock()
_extra: Optional[dict[str, Any]] = None


def _read_extra() -> bytes:
    """radio_extra.json as shipped: beside this file in a checkout (and on a
    phone, where it may be inside the app instead), or in the packed
    resources of a built computer app (dannify.spec). Nothing when missing."""

    try:
        return EXTRA_FILE.read_bytes()
    except OSError:
        pass
    if EXTRA_FILE != _SHIPPED_EXTRA:
        return b''
    try:
        found = pkgutil.get_data(__package__ or 'dannify', _SHIPPED_EXTRA.name)
        if found:
            return found
    except Exception:  # no such file in the package, however it is kept
        pass
    bundled = getattr(sys, '_MEIPASS', None)
    if bundled:
        from . import respack

        return respack.resource(f'dannify/{_SHIPPED_EXTRA.name}', Path(bundled)) or b''
    return b''


def _slug(text: str) -> str:
    plain = unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode('ascii').lower()
    return re.sub(r'[^a-z0-9]+', '-', plain).strip('-')


def _extra_id(station: dict[str, Any], taken: Iterable[str]) -> str:
    """The id of a station of radio_extra.json: the same every time the app
    starts (from its country and name), and never one of Radio Browser's."""

    code = station['countrycode'].lower()
    name = _slug(station['name'])
    made = (EXTRA_PREFIX + '-'.join(p for p in (code, name) if p))[:40].rstrip('-')
    # Two of the same name, or a name with no letters to spell it by: its
    # stream tells it apart.
    if made in taken or not name:
        tail = hashlib.sha1(station['urls'][0].encode('utf-8')).hexdigest()[:6]
        made = f'{made[:33].rstrip("-")}-{tail}'
    return made


def _out_there(url: str) -> bool:
    """An address that is not on this device or its network, as far as it
    says itself (radio_stream checks again where each name leads)."""

    host = (urlsplit(url).hostname or '').lower().rstrip('.')
    if not host or host == 'localhost' or host.endswith(('.localhost', '.local', '.lan', '.internal', '.home.arpa')):
        return False
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return '.' in host


def _name_key(station: dict[str, Any]) -> str:
    words = re.sub(r'[\W_]+', ' ', station['name'].casefold()).strip()
    return f"{station['countrycode']}|{words}"


def _extra_station(row: Any, taken: Iterable[str]) -> Optional[dict[str, Any]]:
    if not isinstance(row, dict):
        return None
    tags, language = row.get('tags'), row.get('language')
    station = _fields(
        {
            'name': row.get('name'),
            'url': row.get('url'),
            'urls': row.get('urls'),
            'favicon': row.get('favicon'),
            'homepage': row.get('homepage'),
            'tags': ','.join(str(t) for t in tags) if isinstance(tags, list) else tags,
            'countrycode': row.get('countrycode'),
            'state': row.get('state'),
            'codec': row.get('codec'),
            'bitrate': row.get('bitrate'),
            'hls': row.get('hls'),
            'geo_lat': row.get('geo_lat'),
            'geo_long': row.get('geo_long'),
            'language': language[0] if isinstance(language, list) and language else language,
        },
        '',
    )
    if not station:
        return None
    station['urls'] = [u for u in station['urls'] if _out_there(u)]
    if not station['urls']:
        return None
    if station['favicon'] and not _out_there(station['favicon']):
        station['favicon'] = ''
    station['uuid'] = _extra_id(station, taken)
    return station


def _load_extra(blob: bytes) -> dict[str, Any]:
    stations: list[dict[str, Any]] = []
    by_id: dict[str, dict[str, Any]] = {}
    keys: set[str] = set()
    names: set[str] = set()
    data: Any = []
    if blob and blob.strip():
        try:
            data = json.loads(blob.decode('utf-8-sig'))
        except (ValueError, UnicodeDecodeError):
            logger.warning('radio: radio_extra.json could not be read; going on without it')
    rows = data.get('stations') if isinstance(data, dict) else data
    for row in rows if isinstance(rows, list) else []:
        station = _extra_station(row, by_id)
        if not station:
            continue
        key = _same_key(station)
        if key in keys:
            continue
        keys.add(key)
        if station['countrycode']:
            names.add(_name_key(station))
        by_id[station['uuid']] = station
        stations.append(station)
    if stations:
        logger.info('radio: {} stations of the app\'s own list', len(stations))
    return {'stations': stations, 'by_id': by_id, 'keys': keys, 'names': names}


def _extras() -> dict[str, Any]:
    """radio_extra.json's stations, read the first time they are needed."""

    global _extra
    if _extra is None:
        with _extra_lock:
            if _extra is None:
                _extra = _load_extra(_read_extra())
    return _extra


def is_extra(station: dict[str, Any]) -> bool:
    return str(station.get('uuid') or '').startswith(EXTRA_PREFIX)


def extra_stations(country: str = '', where: Optional[Callable[[dict[str, Any]], bool]] = None) -> list[dict[str, Any]]:
    """radio_extra.json's stations of *country* (or every country's) that
    *where* says yes to, in the file's order."""

    code = _country(country)
    return [s for s in _extras()['stations'] if (not code or s['countrycode'] == code) and (where is None or where(s))]


def _shadowed(station: dict[str, Any]) -> bool:
    """A Radio Browser listing of a station radio_extra.json has: the same
    name and stream, or the same name in the same country. The file's is
    shown instead (its stream is the one checked by hand), so it is there
    once."""

    extra = _extras()
    if not extra['stations'] or is_extra(station):
        return False
    return _same_key(station) in extra['keys'] or (bool(station['countrycode']) and _name_key(station) in extra['names'])


# ---------------------------------------------------------------------------
# Stations someone added themselves
# ---------------------------------------------------------------------------

# A station added by its stream link ("Add a station") is kept on the device
# that added it, never here and never sent anywhere: the window gives its link
# with every request, and its id is made from that link, so the id and the
# link must agree. It is played through the same relay with the same care as
# any other (radio_stream.py: nothing on this device or its network).
MINE_PREFIX = 'my-'
_MINE_ID = re.compile(r'^my-[0-9a-f]{20}$')


def mine_id(url: str) -> str:
    """The id of a station added by its stream link *url*: the same link,
    the same id."""

    return MINE_PREFIX + hashlib.sha256(str(url or '').strip().encode('utf-8')).hexdigest()[:20]


def mine(uuid: str, url: str, name: str = '') -> Optional[dict[str, Any]]:
    """A station someone added, from the link and name the window gives; None
    when the id is not that link's, or the link is not one to play."""

    uuid = str(uuid or '').strip().lower()
    url = _web(str(url or '').strip())
    if not _MINE_ID.match(uuid) or not url or uuid != mine_id(url) or not _out_there(url):
        return None
    return {
        'uuid': uuid,
        'name': ' '.join(str(name or '').split())[:120] or (urlsplit(url).hostname or ''),
        'urls': [url],
        'favicon': '',
        'homepage': '',
        'tags': [],
        'countrycode': '',
        'state': '',
        'codec': '',
        'bitrate': 0,
        'hls': '.m3u8' in url.lower(),
        'lat': None,
        'lon': None,
        'clicks': 0,
        'votes': 0,
        'language': '',
    }


def known(uuid: str) -> Optional[dict[str, Any]]:
    """A station already handed to the window, or asked of Radio Browser by
    its uuid, or one of radio_extra.json's by its id; None when there is no
    such station."""

    uuid = str(uuid or '').strip().lower()
    if uuid.startswith(EXTRA_PREFIX):
        return _extras()['by_id'].get(uuid) if _EXTRA_ID.match(uuid) else None
    if not _UUID.match(uuid):
        return None
    with _lock:
        found = _known.get(uuid)
    if found:
        return found
    found_list = stations_of(ask(f'/json/stations/byuuid/{uuid}'))
    return found_list[0] if found_list else None


# ---------------------------------------------------------------------------
# Lists
# ---------------------------------------------------------------------------

_lists: 'OrderedDict[str, tuple[float, Any]]' = OrderedDict()


class _Uncached(Exception):
    """What a list is while Radio Browser cannot be asked: the app's own
    stations alone, shown but not kept, so Radio Browser's come back as soon
    as it answers again."""

    def __init__(self, value: Any) -> None:
        super().__init__('uncached')
        self.value = value


def _cached(key: str, keep: float, make):
    now = time.monotonic()
    with _lock:
        hit = _lists.get(key)
        if hit and now - hit[0] < keep:
            return hit[1]
    try:
        value = make()
    except _Uncached as only:
        return only.value
    with _lock:
        _lists[key] = (now, value)
        _lists.move_to_end(key)
        while len(_lists) > 200:
            _lists.popitem(last=False)
    return value


def _country(code: str) -> str:
    code = str(code or '').strip().upper()
    return code if _CODE.match(code) else ''


def _limit(n: Any, most: int = 100) -> int:
    try:
        return max(1, min(most, int(n)))
    except (TypeError, ValueError):
        return 60


def _offset(n: Any) -> int:
    try:
        return max(0, min(5000, int(n)))
    except (TypeError, ValueError):
        return 0


# The orders a list can be asked in: the most played, the ones rising now
# (the change in plays over the last two days), and the best liked.
ORDERS = ('clickcount', 'clicktrend', 'votes')


def _order(order: str) -> str:
    return order if order in ORDERS else 'clickcount'


class Page(list):
    """Stations, and how many Radio Browser answered with before the ones not
    working or listed twice were left out (*asked*): where the next page
    starts, and whether there is one."""

    asked = 0


def _search(**params: Any) -> Page:
    query = {'hidebroken': 'true', 'order': 'clickcount', 'reverse': 'true'}
    query.update({k: v for k, v in params.items() if v not in (None, '') and not (k == 'offset' and not v)})
    answer = ask('/json/stations/search', query)
    page = Page(s for s in stations_of(answer) if not _shadowed(s))
    page.asked = len(answer) if isinstance(answer, list) else 0
    return page


def _mix(found: list[dict[str, Any]], add: list[dict[str, Any]], every: int = EXTRA_EVERY) -> Page:
    """*found* with radio_extra.json's stations in *add* among them, one after
    every *every*, in the file's order. No plays are counted for them to rank
    them by, and they are there because they are among the most listened to:
    near the top, not after everything."""

    page = Page()
    page.asked = getattr(found, 'asked', len(found))
    have = {s['uuid'] for s in found}
    rest = iter([s for s in add if s['uuid'] not in have])
    for at, station in enumerate(found, 1):
        page.append(station)
        if at % every == 0:
            nxt = next(rest, None)
            if nxt is not None:
                page.append(nxt)
    page.extend(rest)
    return page


def _with_extras(find: Callable[[], Page], add: list[dict[str, Any]], every: int = EXTRA_EVERY) -> Page:
    """Radio Browser's page with *add* mixed in; *add* alone (not kept) when
    Radio Browser cannot be asked."""

    try:
        found = find()
    except RadioError:
        if not add:
            raise
        raise _Uncached(_mix(Page(), add)) from None
    return _mix(found, add, every) if add else found


def next_offset(page: Any, offset: int, limit: int) -> Optional[int]:
    """Where the page after *page* starts, or None when it was the last."""

    asked = getattr(page, 'asked', len(page))
    return offset + asked if asked >= _limit(limit) else None


def popular(country: str = '', limit: int = 60, offset: int = 0, order: str = 'clickcount') -> list[dict[str, Any]]:
    """The most played stations (or those rising now, or the best liked):
    in *country*, or anywhere. A page of *limit* from *offset*."""

    code, n, at, by = _country(country), _limit(limit), _offset(offset), _order(order)
    # A country's own stations Radio Browser lacks are among its most played,
    # on the first page.
    add = extra_stations(code) if code and not at and by == 'clickcount' else []
    return _cached(
        f'popular:{code}:{n}:{at}:{by}', LISTS_FOR,
        lambda: _with_extras(lambda: _search(countrycode=code, order=by, limit=n, offset=at), add),
    )


def by_tag(tag: str, country: str = '', limit: int = 60, offset: int = 0) -> list[dict[str, Any]]:
    """Stations with the genre *tag* (exactly), the most played first."""

    tag = ' '.join(str(tag or '').split()).lower()[:40]
    if not tag:
        return []
    code, n, at = _country(country), _limit(limit), _offset(offset)
    add = extra_stations(code, lambda s: any(t.casefold() == tag for t in s['tags'])) if not at else []
    return _cached(
        f'tag:{tag}:{code}:{n}:{at}', LISTS_FOR,
        lambda: _with_extras(
            lambda: _search(tag=tag, tagExact='true', countrycode=code, limit=n, offset=at),
            add, EXTRA_EVERY if code else EXTRA_EVERY_WORLD,
        ),
    )


def by_region(country: str, region: str, limit: int = 60, offset: int = 0) -> list[dict[str, Any]]:
    """The stations of one region or city of *country* (Radio Browser's
    "state", as regions() lists them), the most played first."""

    code, n, at = _country(country), _limit(limit), _offset(offset)
    region = ' '.join(str(region or '').split())[:60]
    if not code or not region:
        return []
    add = extra_stations(code, lambda s: s['state'].casefold() == region.casefold()) if not at else []
    return _cached(
        f'region:{code}:{region.casefold()}:{n}:{at}', LISTS_FOR,
        lambda: _with_extras(lambda: _search(countrycode=code, state=region, stateExact='true', limit=n, offset=at), add),
    )


def regions(country: str) -> list[dict[str, Any]]:
    """The regions and cities of *country* with stations, the most first:
    ``{name, stations}``."""

    code = _country(country)
    if not code:
        return []
    own = Counter(s['state'] for s in extra_stations(code) if s['state'])
    try:
        # (A country only the app's own list has goes by its code: nothing to ask.)
        named = next((c['name'] for c in countries() if c['code'] == code and c['name'] != code), '')
    except RadioError:
        if not own:
            raise
        named = ''
    if not named and not own:
        return []

    def run() -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        seen: dict[str, dict[str, Any]] = {}
        failed = False
        try:
            answer = ask('/json/states', {'country': named, 'order': 'stationcount', 'reverse': 'true', 'hidebroken': 'true'}) if named else []
        except RadioError:
            if not own:
                raise
            answer, failed = [], True
        for row in answer if isinstance(answer, list) else []:
            if not isinstance(row, dict) or str(row.get('country') or '') != named:
                continue
            name = ' '.join(str(row.get('name') or '').split())[:60]
            try:
                count = int(row.get('stationcount') or 0)
            except (TypeError, ValueError):
                count = 0
            if name and count > 0 and name.casefold() not in seen:
                seen[name.casefold()] = {'name': name, 'stations': count}
                out.append(seen[name.casefold()])
        # The app's own stations counted in their towns, which are added
        # when Radio Browser has none there.
        for name, count in own.items():
            if name.casefold() in seen:
                seen[name.casefold()]['stations'] += count
            else:
                seen[name.casefold()] = {'name': name, 'stations': count}
                out.append(seen[name.casefold()])
        out.sort(key=lambda r: -r['stations'])
        if failed or not named:
            raise _Uncached(out)  # only the app's own: Radio Browser's may come later
        return out

    return _cached(f'regions:{code}', COUNTRIES_FOR, run)


# What a search looks in, all at once: names, cities and regions, genres,
# and languages, anywhere in the world (or in one country).
SEARCHED = ('name', 'state', 'tag', 'language')


def search(text: str, country: str = '', limit: int = 60) -> list[dict[str, Any]]:
    """Stations matching *text* by name, city or region, genre or language,
    found in one go: "jazz" finds the jazz stations whatever they are called,
    "Mombasa" the stations there, "swahili" those that speak it."""

    text = ' '.join(str(text or '').split())[:80]
    if len(text) < 2:
        return []
    code, n = _country(country), _limit(limit)
    words = text.casefold()

    def matches(s: dict[str, Any]) -> bool:
        return any(words in part.casefold() for part in (s['name'], s['state'], s['language'], *s['tags']))

    add = extra_stations(code, matches)
    failed: list[str] = []

    def one(field: str) -> list[dict[str, Any]]:
        value = text.lower() if field in ('tag', 'language') else text
        try:
            return _search(**{field: value}, countrycode=code, limit=n)
        except RadioError:
            if field == 'name':
                if not add:
                    raise
                failed.append(field)
            return []

    def run() -> list[dict[str, Any]]:
        with ThreadPoolExecutor(max_workers=len(SEARCHED)) as pool:
            found = list(pool.map(one, SEARCHED))
        merged = dedupe(add + [s for part in found for s in part])
        # The app's own stations have no plays counted: they rank as one of
        # the more played of what was found (a quarter of the way down).
        plays = sorted((s['clicks'] for s in merged if not is_extra(s)), reverse=True)
        weight = plays[len(plays) // 4] if plays else 0

        def rank(s: dict[str, Any]) -> tuple:
            name = s['name'].casefold()
            return (name != words, not name.startswith(words), words not in name, -(weight if is_extra(s) else s['clicks']))

        merged.sort(key=rank)
        if failed:
            raise _Uncached(merged[: n * 2])  # Radio Browser could not be asked: not kept
        return merged[: n * 2]

    return _cached(f'search:{words}:{code}:{n}', LISTS_FOR, run)


def countries() -> list[dict[str, Any]]:
    """Every country with stations: ``{code, name, stations}``, by name.
    The window names them in its own language; *name* is Radio Browser's."""

    def run() -> list[dict[str, Any]]:
        out = []
        try:
            answer = ask('/json/countries', {'hidebroken': 'true', 'order': 'name'}) or []
            failed = False
        except RadioError:
            if not extra_stations():
                raise
            answer, failed = [], True
        for row in answer if isinstance(answer, list) else []:
            if not isinstance(row, dict):
                continue
            code = _country(row.get('iso_3166_1'))
            try:
                count = int(row.get('stationcount') or 0)
            except (TypeError, ValueError):
                count = 0
            if code and count > 0:
                out.append({'code': code, 'name': str(row.get('name') or code)[:60], 'stations': count})
        # The app's own stations counted in their countries.
        own = Counter(s['countrycode'] for s in extra_stations() if s['countrycode'])
        for row in out:
            row['stations'] += own.pop(row['code'], 0)
        out.extend({'code': code, 'name': code, 'stations': count} for code, count in own.items())
        if failed:
            raise _Uncached(out)
        return out

    return _cached('countries', COUNTRIES_FOR, run)


# ---------------------------------------------------------------------------
# Near you
# ---------------------------------------------------------------------------

# How far the search around someone reaches, widening while little turns up.
RADII_KM = (50, 150, 400)
ENOUGH = 8
# Stations listed for the city the time zone is named after, with no place
# on the map, are counted as this near.
IN_TOWN_KM = 5.0


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """The distance between two places on the Earth, in kilometres."""

    p1, p2 = math.radians(lat1), math.radians(lat2)
    d_lat, d_lon = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(d_lat / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(d_lon / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(min(1.0, max(0.0, a))))


def zone_place(zone: str) -> Optional[dict[str, Any]]:
    """The place a time zone is named after: ``{country, lat, lon, city}``."""

    zone = str(zone or '').strip()
    zone = LINKS.get(zone, zone)
    found = ZONES.get(zone)
    if not found:
        return None
    code, lat, lon = found
    return {'country': code, 'lat': lat, 'lon': lon, 'city': zone.rsplit('/', 1)[-1].replace('_', ' ')}


def country_of_zone(zone: str) -> str:
    place = zone_place(zone)
    return place['country'] if place else ''


def _middle(stations: list[dict[str, Any]]) -> Optional[tuple[float, float]]:
    """Where a country's most played stations are, roughly: the middle of the
    first thirty that have a place. Usually its biggest city."""

    placed = [(s['lat'], s['lon']) for s in stations if s['lat'] is not None][:30]
    if len(placed) < 3:
        return None
    return median(p[0] for p in placed), median(p[1] for p in placed)


def near(country: str, zone: str = '', limit: int = 60) -> dict[str, Any]:
    """Stations near someone in *country* whose device is set to *zone*,
    nearest first.

    Returns ``{country, place, near, more}``: *place* is the city searched
    around (``{city, lat, lon}``, the city empty when it is only the middle
    of the country's stations), *near* the stations with a distance
    (``distance_km``), and *more* the rest of the country's, most played
    first, which Radio Browser has no place for.
    """

    code, n = _country(country), _limit(limit)
    place = zone_place(zone)
    if place and code and place['country'] != code:
        place = None  # in another country than the time zone's: its city means nothing there
    if not code and place:
        code = place['country']
    if not code:
        return {'country': '', 'place': None, 'near': [], 'more': popular('', n)}

    key = f'near:{code}:{place["city"] if place else ""}:{n}'

    def run() -> dict[str, Any]:
        own = extra_stations(code)
        failed = False
        try:
            listed = _search(countrycode=code, limit=300)
        except RadioError:
            if not own:
                raise
            listed, failed = Page(), True
        centre = (place['lat'], place['lon']) if place else _middle(listed or own)
        around: list[dict[str, Any]] = []
        if centre and not failed:
            lat, lon = round(centre[0], 2), round(centre[1], 2)
            for km in RADII_KM:
                try:
                    around = _search(geo_lat=lat, geo_long=lon, geo_distance=km * 1000, has_geo_info='true', limit=100)
                except RadioError:
                    break
                if len(around) >= ENOUGH:
                    break
        city = (place['city'] if place else '').casefold()
        close: list[dict[str, Any]] = []
        rest: list[dict[str, Any]] = []
        rest_own: list[dict[str, Any]] = []
        for station in dedupe(around + listed + own):
            km: Optional[float] = None
            in_town = False
            if centre and station['lat'] is not None:
                km = distance_km(centre[0], centre[1], station['lat'], station['lon'])
            elif city and station['state'].casefold() == city:
                km, in_town = IN_TOWN_KM, True
            if km is None:
                if station['countrycode'] == code:
                    (rest_own if is_extra(station) else rest).append(station)
                continue
            # A town's own station has no distance to show: its town is shown.
            close.append({**station, 'distance_km': round(km, 1), 'in_town': in_town})
        # The app's own stations, with no plays counted, rank as one of the
        # more played at the same distance (a quarter of the way down).
        plays = sorted((s['clicks'] for s in close if not is_extra(s)), reverse=True)
        weight = plays[len(plays) // 4] if plays else 0
        close.sort(key=lambda s: (s['distance_km'], -(weight if is_extra(s) else s['clicks'])))
        rest.sort(key=lambda s: -s['clicks'])
        found = {
            'country': code,
            'place': {'city': place['city'] if place else '', 'lat': centre[0], 'lon': centre[1]} if centre else None,
            'near': close[:n],
            'more': list(_mix(rest[:n], rest_own)),
        }
        if failed:
            raise _Uncached(found)
        return found

    return _cached(key, LISTS_FOR, run)


# ---------------------------------------------------------------------------
# Plays
# ---------------------------------------------------------------------------

_clicked: dict[str, float] = {}
CLICK_AGAIN_AFTER = 3600.0


def click(uuid: str) -> bool:
    """Tell Radio Browser the station was played, as it asks every app to
    (it counts one a day from each address). In the background; whether it
    was sent."""

    uuid = str(uuid or '').lower()
    # Only a Radio Browser uuid: never one of the app's own stations ("dn-"),
    # which Radio Browser does not list.
    if not _UUID.match(uuid):
        return False
    now = time.monotonic()
    with _lock:
        if now - _clicked.get(uuid, -CLICK_AGAIN_AFTER) < CLICK_AGAIN_AFTER:
            return False
        _clicked[uuid] = now
        if len(_clicked) > 2000:
            for old in sorted(_clicked, key=_clicked.get)[:1000]:
                _clicked.pop(old, None)

    def send() -> None:
        try:
            ask(f'/json/url/{uuid}')
        except RadioError as exc:
            logger.info('Radio Browser: the play was not counted ({})', exc.reason)

    threading.Thread(target=send, name='radio-click', daemon=True).start()
    return True

"""Live radio: asking Radio Browser (radio.py), with the network faked."""

from __future__ import annotations

import asyncio
import json
import socket

import pytest
import requests
from fastapi import HTTPException

from dannify import radio, radio_stream
from dannify.routes import radio as radio_routes

U1 = '11111111-1111-1111-1111-111111111111'
U2 = '22222222-2222-2222-2222-222222222222'
U3 = '33333333-3333-3333-3333-333333333333'
U4 = '44444444-4444-4444-4444-444444444444'


def raw(uuid, name, **more):
    row = {'stationuuid': uuid, 'name': name, 'url': f'http://s.example/{uuid}', 'url_resolved': '', 'clickcount': 0}
    row.update(more)
    return row


READ_EXTRA = radio._read_extra


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    monkeypatch.setattr(radio, '_servers', [])
    monkeypatch.setattr(radio, '_servers_at', 0.0)
    # Without the app's own list unless a test gives it one (extra below).
    monkeypatch.setattr(radio, '_read_extra', lambda: b'')
    monkeypatch.setattr(radio, '_extra', None)
    radio._lists.clear()
    radio._known.clear()
    radio._clicked.clear()
    yield


class FakeReply:
    def __init__(self, status=200, data=None):
        self.status_code = status
        self._data = data

    def json(self):
        if isinstance(self._data, Exception):
            raise self._data
        return self._data


class FakeSession:
    """Answers by server and path; records what was asked."""

    def __init__(self, answer):
        self.answer = answer
        self.asked = []
        self.headers = {'User-Agent': radio.USER_AGENT}

    def get(self, url, params=None, timeout=None):
        self.asked.append((url, dict(params or {})))
        got = self.answer(url, params or {})
        if isinstance(got, Exception):
            raise got
        return got


def use(monkeypatch, answer, hosts=('a.api.radio-browser.info', 'b.api.radio-browser.info')):
    session = FakeSession(answer)
    monkeypatch.setattr(radio, '_session', lambda: session)
    monkeypatch.setattr(radio, '_look_up', lambda: list(hosts))
    monkeypatch.setattr(radio.random, 'shuffle', lambda names: None)
    return session


# ---------------------------------------------------------------------------
# Servers
# ---------------------------------------------------------------------------

def test_servers_are_looked_up_by_name_and_their_addresses_named(monkeypatch):
    monkeypatch.setattr(socket, 'getaddrinfo', lambda *a, **k: [(0, 0, 0, '', ('10.0.0.1', 443)), (0, 0, 0, '', ('10.0.0.2', 443))])
    names = {'10.0.0.1': 'de1.api.radio-browser.info', '10.0.0.2': 'nl1.api.radio-browser.info'}
    monkeypatch.setattr(socket, 'gethostbyaddr', lambda ip: (names[ip], [], [ip]))
    assert sorted(radio._look_up()) == ['de1.api.radio-browser.info', 'nl1.api.radio-browser.info']


def test_no_dns_falls_back_to_the_long_kept_servers(monkeypatch):
    def fail(*a, **k):
        raise socket.gaierror('no dns')

    monkeypatch.setattr(socket, 'getaddrinfo', fail)
    assert set(radio.servers()) == set(radio.FALLBACK_SERVERS)


def test_a_server_that_does_not_answer_is_skipped_and_tried_last(monkeypatch):
    def answer(url, params):
        if url.startswith('https://a.'):
            return requests.ConnectionError('down')
        return FakeReply(200, [raw(U1, 'One')])

    session = use(monkeypatch, answer)
    assert radio.ask('/json/stations/topclick/1') == [raw(U1, 'One')]
    assert [u.split('/')[2] for u, _ in session.asked] == ['a.api.radio-browser.info', 'b.api.radio-browser.info']
    assert radio.servers() == ['b.api.radio-browser.info', 'a.api.radio-browser.info']


def test_every_request_says_it_is_dannify():
    assert radio.USER_AGENT.startswith('Dannify/')
    session = radio._session()
    assert session.headers['User-Agent'] == radio.USER_AGENT


def test_offline_and_unavailable_are_told_apart(monkeypatch):
    use(monkeypatch, lambda url, params: requests.ConnectionError('down'))
    with pytest.raises(radio.RadioError) as offline:
        radio.ask('/json/stations')
    assert offline.value.reason == 'offline'

    use(monkeypatch, lambda url, params: FakeReply(500, None))
    with pytest.raises(radio.RadioError) as bad:
        radio.ask('/json/stations')
    assert bad.value.reason == 'unavailable'


# ---------------------------------------------------------------------------
# Stations
# ---------------------------------------------------------------------------

def test_a_station_is_what_the_window_needs_and_nothing_unplayable():
    s = radio.station_of({
        'stationuuid': U1.upper(), 'name': '  Kiss   FM ', 'url': 'http://k.example/live.pls',
        'url_resolved': 'https://k.example/live', 'favicon': 'javascript:alert(1)', 'tags': 'pop, hits,Pop,,',
        'countrycode': 'ke', 'codec': 'UNKNOWN', 'bitrate': 128, 'hls': 0, 'geo_lat': 0, 'geo_long': 0,
        'clickcount': '7',
    })
    assert s['uuid'] == U1 and s['name'] == 'Kiss FM'
    assert s['urls'] == ['https://k.example/live', 'http://k.example/live.pls']
    assert s['favicon'] == '' and s['tags'] == ['pop', 'hits'] and s['countrycode'] == 'KE'
    assert s['codec'] == '' and s['bitrate'] == 128 and s['clicks'] == 7
    assert s['lat'] is None and s['lon'] is None  # (0, 0) is a missing place
    assert radio.station_of({'stationuuid': U2, 'name': 'No address', 'url': 'ftp://x'}) is None
    assert radio.station_of({'stationuuid': 'not-a-uuid', 'name': 'x', 'url': 'http://x'}) is None
    assert radio.station_of(raw(U3, 'Pieces', url='https://h.example/live/playlist.m3u8'))['hls'] is True


def test_a_listed_station_is_known_without_asking_again(monkeypatch):
    session = use(monkeypatch, lambda url, params: FakeReply(200, [raw(U1, 'One')]))
    radio.popular('KE', 10)
    asked = len(session.asked)
    assert radio.known(U1)['name'] == 'One'
    assert len(session.asked) == asked
    assert radio.known('../../etc') is None


def test_an_unlisted_station_is_asked_for_by_its_uuid(monkeypatch):
    session = use(monkeypatch, lambda url, params: FakeReply(200, [raw(U2, 'Two')]))
    assert radio.known(U2)['name'] == 'Two'
    assert session.asked[-1][0].endswith(f'/json/stations/byuuid/{U2}')


def test_lists_ask_for_working_stations_most_played_first_and_are_kept_a_while(monkeypatch):
    session = use(monkeypatch, lambda url, params: FakeReply(200, [raw(U1, 'One')]))
    radio.popular('ke', 30)
    radio.popular('KE', 30)
    assert len(session.asked) == 1
    url, params = session.asked[0]
    assert url.endswith('/json/stations/search')
    assert params == {'hidebroken': 'true', 'order': 'clickcount', 'reverse': 'true', 'countrycode': 'KE', 'limit': 30}
    radio.popular('', 5, offset=10, order='clicktrend')
    url, params = session.asked[-1]
    assert url.endswith('/json/stations/search') and 'countrycode' not in params
    assert params['offset'] == 10 and params['order'] == 'clicktrend' and params['limit'] == 5
    radio.popular('', 5, order='anything')
    assert session.asked[-1][1]['order'] == 'clickcount'


def test_a_station_whose_last_check_failed_is_not_listed():
    assert radio.station_of(raw(U1, 'Down', lastcheckok=0)) is None
    assert radio.station_of(raw(U2, 'Up', lastcheckok=1))['name'] == 'Up'
    assert radio.station_of(raw(U3, 'Unknown'))['name'] == 'Unknown'


def test_a_station_listed_twice_is_shown_once():
    rows = [
        raw(U1, 'Capital FM', url='http://stream.example/capital', clickcount=3),
        raw(U2, 'capital fm', url='https://stream.example/capital/?token=1', clickcount=9),
        raw(U3, 'Capital FM', url='http://other.example/capital', clickcount=1),
    ]
    got = radio.stations_of(rows)
    assert [s['uuid'] for s in got] == [U2, U3]  # the same stream once, its most played kept
    assert [s['uuid'] for s in radio.dedupe(got + radio.stations_of(rows[:1]))] == [U2, U3]


def test_a_country_has_regions_and_cities_with_their_stations(monkeypatch):
    def answer(url, params):
        if url.endswith('/json/countries'):
            return FakeReply(200, [{'name': 'Kenya', 'iso_3166_1': 'KE', 'stationcount': 55}])
        assert url.endswith('/json/states') and params['country'] == 'Kenya'
        assert params['order'] == 'stationcount' and params['reverse'] == 'true'
        return FakeReply(200, [
            {'name': 'Nairobi', 'country': 'Kenya', 'stationcount': 20},
            {'name': 'Mombasa', 'country': 'Kenya', 'stationcount': 4},
            {'name': 'nairobi', 'country': 'Kenya', 'stationcount': 2},
            {'name': 'Elsewhere', 'country': 'Somewhere else', 'stationcount': 9},
            {'name': '', 'country': 'Kenya', 'stationcount': 3},
        ])

    use(monkeypatch, answer)
    assert radio.regions('ke') == [{'name': 'Nairobi', 'stations': 20}, {'name': 'Mombasa', 'stations': 4}]
    assert radio.regions('') == []


def test_a_regions_stations_are_asked_for_by_its_name_exactly(monkeypatch):
    session = use(monkeypatch, lambda url, params: FakeReply(200, [raw(U1, 'Pwani FM', state='Mombasa')]))
    assert radio.by_region('KE', ' Mombasa ', 30, 60)[0]['name'] == 'Pwani FM'
    _, params = session.asked[0]
    assert params['state'] == 'Mombasa' and params['stateExact'] == 'true'
    assert params['countrycode'] == 'KE' and params['offset'] == 60 and params['limit'] == 30
    assert radio.by_region('', 'Mombasa') == []


def test_a_genre_is_its_tag_exactly(monkeypatch):
    session = use(monkeypatch, lambda url, params: FakeReply(200, []))
    radio.by_tag(' Jazz ', 'de')
    _, params = session.asked[0]
    assert params['tag'] == 'jazz' and params['tagExact'] == 'true' and params['countrycode'] == 'DE'


def test_search_finds_by_name_and_by_genre(monkeypatch):
    def answer(url, params):
        if 'name' in params:
            return FakeReply(200, [raw(U1, 'Jazz FM', clickcount=5)])
        if 'tag' in params:
            return FakeReply(200, [raw(U2, 'Smooth', clickcount=50), raw(U1, 'Jazz FM', clickcount=5)])
        return FakeReply(200, [])

    use(monkeypatch, answer)
    found = radio.search('jazz')
    assert [s['name'] for s in found] == ['Jazz FM', 'Smooth']
    assert radio.search('j') == []


def test_search_looks_in_names_cities_genres_and_languages_at_once(monkeypatch):
    def answer(url, params):
        if 'state' in params:
            return FakeReply(200, [raw(U2, 'Pwani FM', state='Mombasa', clickcount=8)])
        if 'language' in params:
            assert params['language'] == 'mombasa'
            return FakeReply(200, [raw(U3, 'Lugha', clickcount=99)])
        if 'tag' in params:
            return FakeReply(200, [])
        return FakeReply(200, [raw(U1, 'Mombasa Radio', clickcount=1)])

    session = use(monkeypatch, answer)
    found = radio.search('Mombasa')
    # The name first, then the rest by how much they are played.
    assert [s['name'] for s in found] == ['Mombasa Radio', 'Lugha', 'Pwani FM']
    asked = {k for _, p in session.asked for k in p if k in radio.SEARCHED}
    assert asked == set(radio.SEARCHED)


def test_search_still_answers_when_only_the_names_could_be_asked(monkeypatch):
    def answer(url, params):
        if 'name' in params:
            return FakeReply(200, [raw(U1, 'Kiss FM')])
        return requests.ConnectionError('down')

    use(monkeypatch, answer, hosts=('a.api.radio-browser.info',))
    assert [s['name'] for s in radio.search('kiss')] == ['Kiss FM']


def test_countries_are_those_with_stations(monkeypatch):
    use(monkeypatch, lambda url, params: FakeReply(200, [
        {'name': 'Kenya', 'iso_3166_1': 'KE', 'stationcount': 55},
        {'name': 'Nowhere', 'iso_3166_1': 'XX', 'stationcount': 0},
        {'name': 'Bad', 'iso_3166_1': 'not', 'stationcount': 3},
    ]))
    assert radio.countries() == [{'code': 'KE', 'name': 'Kenya', 'stations': 55}]


# ---------------------------------------------------------------------------
# Near you
# ---------------------------------------------------------------------------

def test_a_time_zone_is_a_city_in_a_country():
    nairobi = radio.zone_place('Africa/Nairobi')
    assert nairobi['country'] == 'KE' and nairobi['city'] == 'Nairobi'
    assert abs(nairobi['lat'] + 1.28) < 0.05 and abs(nairobi['lon'] - 36.82) < 0.05
    assert radio.zone_place('Asia/Calcutta')['country'] == 'IN'  # the older name browsers give
    assert radio.zone_place('Mars/Olympus') is None
    assert radio.country_of_zone('America/New_York') == 'US'


def test_distance_is_measured_on_the_earth():
    assert radio.distance_km(-1.28, 36.82, -1.28, 36.82) == 0
    # Nairobi to Mombasa is about 440 km.
    assert 420 < radio.distance_km(-1.28, 36.82, -4.04, 39.67) < 460


def kenya(url, params):
    if 'geo_lat' in params:
        return FakeReply(200, [
            raw(U1, 'Thika', geo_lat=-1.03, geo_long=37.07, countrycode='KE', clickcount=3),
            raw(U4, 'Arusha', geo_lat=-3.37, geo_long=36.68, countrycode='TZ', clickcount=90),
        ])
    return FakeReply(200, [
        raw(U2, 'Nairobi Talk', state='Nairobi', countrycode='KE', clickcount=10),
        raw(U3, 'Coast', countrycode='KE', clickcount=40),
        raw(U1, 'Thika', geo_lat=-1.03, geo_long=37.07, countrycode='KE', clickcount=3),
    ])


def test_near_you_is_nearest_first_from_the_time_zones_city(monkeypatch):
    session = use(monkeypatch, kenya)
    got = radio.near('KE', 'Africa/Nairobi')
    assert got['country'] == 'KE' and got['place']['city'] == 'Nairobi'
    names = [s['name'] for s in got['near']]
    # The city's own station (no place on the map, but listed for Nairobi),
    # then about 39 km to Thika, then across the border to Arusha.
    assert names == ['Nairobi Talk', 'Thika', 'Arusha']
    assert got['near'][0]['distance_km'] == radio.IN_TOWN_KM
    assert 35 < got['near'][1]['distance_km'] < 42
    assert [s['name'] for s in got['more']] == ['Coast']
    geo = next(p for _, p in session.asked if 'geo_lat' in p)
    # Only the city's place leaves the device, rounded.
    assert geo['geo_lat'] == -1.28 and geo['geo_long'] == 36.82 and geo['has_geo_info'] == 'true'


def test_near_you_widens_the_search_while_little_turns_up(monkeypatch):
    session = use(monkeypatch, lambda url, params: FakeReply(200, []))
    radio.near('KE', 'Africa/Nairobi')
    distances = [p['geo_distance'] for _, p in session.asked if 'geo_distance' in p]
    assert distances == [50_000, 150_000, 400_000]


def test_a_time_zone_in_another_country_is_not_used(monkeypatch):
    use(monkeypatch, lambda url, params: FakeReply(200, [
        raw(U1, 'Berlin 1', geo_lat=52.5, geo_long=13.4, countrycode='DE', clickcount=9),
        raw(U2, 'Berlin 2', geo_lat=52.52, geo_long=13.41, countrycode='DE', clickcount=8),
        raw(U3, 'Munich', geo_lat=48.14, geo_long=11.58, countrycode='DE', clickcount=7),
    ]))
    got = radio.near('DE', 'Africa/Nairobi')
    # The middle of the country's most played stations instead: not Nairobi.
    assert got['place']['city'] == ''
    assert abs(got['place']['lat'] - 52.5) < 0.1
    assert got['near'][0]['name'] in ('Berlin 1', 'Berlin 2')


def test_no_country_at_all_is_the_most_played_anywhere(monkeypatch):
    use(monkeypatch, lambda url, params: FakeReply(200, [raw(U1, 'World')]))
    got = radio.near('', '')
    assert got['near'] == [] and got['more'][0]['name'] == 'World'


# ---------------------------------------------------------------------------
# Plays
# ---------------------------------------------------------------------------

def test_a_play_is_told_to_radio_browser_once_in_a_while(monkeypatch):
    sent = []
    monkeypatch.setattr(radio, 'ask', lambda path, params=None: sent.append(path))

    class Now:
        def __init__(self, target, name, daemon):
            self.target = target

        def start(self):
            self.target()

    monkeypatch.setattr(radio.threading, 'Thread', Now)
    assert radio.click(U1) is True
    assert radio.click(U1) is False
    assert radio.click('nope') is False
    assert sent == [f'/json/url/{U1}']


# ---------------------------------------------------------------------------
# The endpoints
# ---------------------------------------------------------------------------

def test_endpoints_say_offline_and_gone_plainly(monkeypatch):
    def offline(*a, **k):
        raise radio.RadioError('offline')

    monkeypatch.setattr(radio, 'near', offline)
    with pytest.raises(HTTPException) as err:
        asyncio.run(radio_routes.radio_near_endpoint('KE', 'Africa/Nairobi', 60))
    assert err.value.status_code == 503 and err.value.detail == 'offline'

    monkeypatch.setattr(radio, 'known', lambda uuid: None)
    with pytest.raises(HTTPException) as gone:
        asyncio.run(radio_routes.radio_stream_endpoint(U1, 0))
    assert gone.value.status_code == 404


def test_the_lists_live_where_the_owners_switches_reach_them():
    from dannify import control

    paths = {r.path for r in radio_routes.router.routes}
    for path in paths:
        if path.startswith('/api/stream/'):
            assert path.startswith(control.FEATURES['streaming'])
        else:
            assert path.startswith(control.FEATURES['browse'])


def test_a_page_says_where_the_next_one_starts(monkeypatch):
    rows = [raw(U1, 'One'), raw(U2, 'Two', lastcheckok=0), raw(U3, 'Three')]
    use(monkeypatch, lambda url, params: FakeReply(200, rows))
    page = radio.popular('KE', 3, offset=30)
    assert [s['name'] for s in page] == ['One', 'Three']  # the broken one left out...
    assert radio.next_offset(page, 30, 3) == 33  # ...but counted, so nothing is skipped or shown twice
    radio._lists.clear()
    use(monkeypatch, lambda url, params: FakeReply(200, rows[:1]))
    assert radio.next_offset(radio.popular('KE', 3), 0, 3) is None  # fewer than asked: the last page


def test_a_language_is_only_kept_when_it_is_a_name():
    assert radio.station_of(raw(U1, 'A', language='swahili,english'))['language'] == 'swahili'
    assert radio.station_of(raw(U2, 'B', language='frenchhttps://x.example/live'))['language'] == ''
    assert radio.station_of(raw(U3, 'C', language='n/a'))['language'] == ''


# ---------------------------------------------------------------------------
# Stations Radio Browser does not have (radio_extra.json)
# ---------------------------------------------------------------------------

EXTRA_ROWS = [
    {
        'name': 'NRG Radio', 'url': 'https://nrg.example/live', 'homepage': 'https://nrg.example',
        'favicon': 'https://nrg.example/logo.png', 'countrycode': 'KE', 'state': 'Nairobi', 'language': 'english',
        'tags': ['hits', 'urban'], 'codec': 'MP3', 'bitrate': 128, 'hls': False, 'geo_lat': -1.29, 'geo_long': 36.82,
        'checked': '2026-11-11', 'source': 'https://nrg.example',
    },
    {
        'name': 'Milele FM', 'url': 'https://milele.example/stream', 'countrycode': 'KE', 'state': 'Nairobi',
        'language': 'swahili', 'tags': 'gospel,talk', 'geo_lat': None, 'geo_long': None,
    },
    {
        'name': 'Mulembe FM', 'url': 'https://mulembe.example/live/playlist.m3u8', 'countrycode': 'KE',
        'state': 'Kakamega', 'language': 'luhya', 'tags': ['culture'], 'hls': True,
    },
    {'name': 'Kass FM', 'url': 'https://kass.example/live.aac', 'countrycode': 'KE', 'state': 'Eldoret', 'language': 'kalenjin', 'tags': ['gospel']},
    # Never kept: on this device or its network, no name, no web address, not a station.
    {'name': 'At Home', 'url': 'http://192.168.1.10/live', 'countrycode': 'KE'},
    {'name': 'Here', 'url': 'http://localhost:8000/live', 'countrycode': 'KE'},
    {'name': '', 'url': 'https://nameless.example/'},
    {'name': 'Not A Stream', 'url': 'ftp://x.example/a'},
    'not a station',
]
OWN = ['NRG Radio', 'Milele FM', 'Mulembe FM', 'Kass FM']


def extra(monkeypatch, tmp_path, rows=EXTRA_ROWS, text=None):
    """The app's own list, as a file of *rows* (or *text* as it is)."""

    path = tmp_path / 'radio_extra.json'
    path.write_text(json.dumps(rows) if text is None else text, encoding='utf-8')
    monkeypatch.setattr(radio, 'EXTRA_FILE', path)
    monkeypatch.setattr(radio, '_read_extra', READ_EXTRA)
    monkeypatch.setattr(radio, '_extra', None)
    radio._lists.clear()
    return path


def names(stations):
    return [s['name'] for s in stations]


def test_the_apps_own_stations_are_read_once_when_needed_with_ids_of_their_own(monkeypatch, tmp_path):
    extra(monkeypatch, tmp_path)
    reads = []
    monkeypatch.setattr(radio, '_read_extra', lambda: reads.append(1) or READ_EXTRA())
    got = radio.extra_stations('KE')
    radio.extra_stations()
    assert reads == [1]
    assert names(got) == OWN
    nrg, milele, mulembe = got[0], got[1], got[2]
    assert nrg['uuid'] == 'dn-ke-nrg-radio' and not radio._UUID.match(nrg['uuid'])
    assert nrg['urls'] == ['https://nrg.example/live'] and nrg['lat'] == -1.29 and nrg['clicks'] == 0
    assert nrg['tags'] == ['hits', 'urban'] and nrg['codec'] == 'MP3' and nrg['bitrate'] == 128
    assert milele['tags'] == ['gospel', 'talk'] and milele['lat'] is None and milele['language'] == 'swahili'
    assert mulembe['hls'] is True
    assert all(len(s['uuid']) <= 40 and radio._EXTRA_ID.match(s['uuid']) for s in got)
    # The same ids every time the app starts.
    monkeypatch.setattr(radio, '_extra', None)
    assert [s['uuid'] for s in radio.extra_stations()] == [s['uuid'] for s in got]


def test_ids_never_clash(monkeypatch, tmp_path):
    extra(monkeypatch, tmp_path, rows=[
        {'name': 'Radio One', 'url': 'https://one.example/a', 'countrycode': 'KE'},
        {'name': 'Radio One', 'url': 'https://two.example/b', 'countrycode': 'KE'},
        {'name': 'راديو', 'url': 'https://three.example/c', 'countrycode': 'EG'},
        {'name': 'A very long station name that goes on and on and on', 'url': 'https://four.example/d'},
    ])
    ids = [s['uuid'] for s in radio.extra_stations()]
    assert len(set(ids)) == 4 and ids[0] == 'dn-ke-radio-one' and ids[1].startswith('dn-ke-radio-one-')
    assert ids[2].startswith('dn-eg-') and len(ids[2]) > len('dn-eg-')
    assert all(len(i) <= 40 and radio._EXTRA_ID.match(i) for i in ids)


@pytest.mark.parametrize('text', ['', '   ', '{not json', '[]', '{"stations": []}', '{"stations": "x"}', '7'])
def test_an_empty_or_unreadable_list_is_no_stations(monkeypatch, tmp_path, text):
    extra(monkeypatch, tmp_path, text=text)
    use(monkeypatch, lambda url, params: FakeReply(200, [raw(U1, 'Citizen', countrycode='KE')]))
    assert radio.extra_stations() == []
    assert names(radio.popular('KE')) == ['Citizen']


def test_a_missing_list_is_no_stations(monkeypatch, tmp_path):
    monkeypatch.setattr(radio, 'EXTRA_FILE', tmp_path / 'none.json')
    monkeypatch.setattr(radio, '_read_extra', READ_EXTRA)
    assert radio.extra_stations() == []
    assert radio.known('dn-ke-nrg-radio') is None


def test_an_own_station_is_known_without_asking_and_its_plays_are_never_told(monkeypatch, tmp_path):
    extra(monkeypatch, tmp_path)
    sent = []
    monkeypatch.setattr(radio, 'ask', lambda path, params=None: sent.append(path))
    assert radio.known('dn-ke-nrg-radio')['name'] == 'NRG Radio'
    assert radio.known(' DN-KE-NRG-RADIO ')['name'] == 'NRG Radio'
    assert radio.known('dn-ke-nothing') is None
    assert radio.known('dn-../../etc/passwd') is None
    assert radio.click('dn-ke-nrg-radio') is False
    assert asyncio.run(radio_routes.radio_played_endpoint('dn-ke-nrg-radio')) == {'counted': False}
    assert asyncio.run(radio_routes.radio_station_endpoint('dn-ke-milele-fm'))['name'] == 'Milele FM'
    assert sent == []


def test_an_own_station_is_played_with_the_same_care(monkeypatch, tmp_path):
    extra(monkeypatch, tmp_path, rows=[{'name': 'Inside', 'url': 'https://inside.example/live', 'countrycode': 'KE'}])
    station = radio.known('dn-ke-inside')
    # Its name leads somewhere on this network: refused, as any station's.
    monkeypatch.setattr(socket, 'getaddrinfo', lambda host, port, **k: [(0, 0, 0, '', ('10.0.0.8', port))])
    monkeypatch.setattr(radio_stream, '_works_file', None)
    with pytest.raises(radio_stream.StreamError) as err:
        radio_stream.open_station(station)
    assert err.value.reason == 'refused'


KE_TOP = [
    raw(U1, 'Citizen', countrycode='KE', clickcount=90),
    raw(U2, 'Classic', countrycode='KE', clickcount=80),
    raw(U3, 'Capital', countrycode='KE', clickcount=70),
    raw(U4, 'Kiss', countrycode='KE', clickcount=60),
]


def test_a_countrys_own_stations_are_among_its_most_played(monkeypatch, tmp_path):
    extra(monkeypatch, tmp_path)
    use(monkeypatch, lambda url, params: FakeReply(200, KE_TOP))
    page = radio.popular('KE', 4)
    assert names(page) == ['Citizen', 'Classic', 'NRG Radio', 'Capital', 'Kiss', 'Milele FM', 'Mulembe FM', 'Kass FM']
    assert radio.next_offset(page, 0, 4) == 4  # Radio Browser's pages are counted as before
    assert not any(radio.is_extra(s) for s in radio.popular('KE', 4, offset=4))
    assert not any(radio.is_extra(s) for s in radio.popular('', 4))  # the whole world's
    assert not any(radio.is_extra(s) for s in radio.popular('KE', 4, order='clicktrend'))
    assert not any(radio.is_extra(s) for s in radio.popular('TZ', 4))


def test_radio_browsers_listing_of_an_own_station_is_left_out(monkeypatch, tmp_path):
    extra(monkeypatch, tmp_path)
    use(monkeypatch, lambda url, params: FakeReply(200, [
        raw(U1, 'NRG Radio', url='http://nrg.example/live', countrycode='KE', clickcount=5),  # the same name and stream
        raw(U2, 'Milele  fm', url='http://old.example/milele', countrycode='KE'),  # the same name in the same country
        raw(U3, 'Kass FM', url='http://kass.example/x', countrycode='US'),  # another country's
        raw(U4, 'Other', countrycode='KE'),
    ]))
    shown = [s['uuid'] for s in radio.popular('KE', 4)]
    assert U1 not in shown and U2 not in shown and U3 in shown and U4 in shown
    assert shown.count('dn-ke-nrg-radio') == 1 and shown.count('dn-ke-milele-fm') == 1
    assert radio.known(U1)['name'] == 'NRG Radio'  # one saved before still plays


def test_near_you_has_the_own_stations_by_distance_town_or_country(monkeypatch, tmp_path):
    extra(monkeypatch, tmp_path)
    use(monkeypatch, kenya)
    got = radio.near('KE', 'Africa/Nairobi')
    # NRG has a place, about a kilometre from the middle of Nairobi; Milele
    # is listed for Nairobi with none; the other two are elsewhere in Kenya.
    assert names(got['near']) == ['NRG Radio', 'Milele FM', 'Nairobi Talk', 'Thika', 'Arusha']
    assert got['near'][0]['distance_km'] < 3 and got['near'][1]['in_town'] is True
    assert names(got['more']) == ['Coast', 'Mulembe FM', 'Kass FM']


def by_path(url, params):
    if '/json/countries' in url:
        return FakeReply(200, [
            {'iso_3166_1': 'KE', 'name': 'Kenya', 'stationcount': 10},
            {'iso_3166_1': 'TZ', 'name': 'Tanzania', 'stationcount': 5},
        ])
    if '/json/states' in url:
        return FakeReply(200, [
            {'name': 'Nairobi', 'country': 'Kenya', 'stationcount': 6},
            {'name': 'Mombasa', 'country': 'Kenya', 'stationcount': 3},
        ])
    return FakeReply(200, [raw(U1, 'Gospel One', countrycode='KE', tags='gospel')])


def test_genres_towns_and_places_have_the_own_stations(monkeypatch, tmp_path):
    extra(monkeypatch, tmp_path)
    use(monkeypatch, by_path)
    assert names(radio.by_tag('Gospel')) == ['Gospel One', 'Milele FM', 'Kass FM']
    assert names(radio.by_tag('gospel', offset=60)) == ['Gospel One']
    assert names(radio.by_region('KE', 'nairobi')) == ['Gospel One', 'NRG Radio', 'Milele FM']
    assert radio.regions('KE') == [
        {'name': 'Nairobi', 'stations': 8},
        {'name': 'Mombasa', 'stations': 3},
        {'name': 'Kakamega', 'stations': 1},
        {'name': 'Eldoret', 'stations': 1},
    ]
    assert {c['code']: c['stations'] for c in radio.countries()} == {'KE': 14, 'TZ': 5}


def test_search_finds_the_own_stations_by_name_town_genre_and_language(monkeypatch, tmp_path):
    extra(monkeypatch, tmp_path)
    use(monkeypatch, lambda url, params: FakeReply(200, []))
    assert names(radio.search('milele')) == ['Milele FM']
    assert names(radio.search('Kakamega')) == ['Mulembe FM']
    assert set(names(radio.search('gospel'))) == {'Milele FM', 'Kass FM'}
    assert names(radio.search('kalenjin')) == ['Kass FM']
    assert radio.search('kass', 'TZ') == []
    radio._lists.clear()
    use(monkeypatch, lambda url, params: FakeReply(200, [raw(U1, 'Kass FM Fans', clickcount=900)]))
    assert names(radio.search('kass fm')) == ['Kass FM', 'Kass FM Fans']  # the name itself first


def test_the_own_stations_still_show_when_radio_browser_cannot_be_asked(monkeypatch, tmp_path):
    extra(monkeypatch, tmp_path)
    use(monkeypatch, lambda url, params: requests.ConnectionError('down'))
    page = radio.popular('KE')
    assert names(page) == OWN and radio.next_offset(page, 0, 60) is None
    got = radio.near('KE', 'Africa/Nairobi')
    assert names(got['near']) == ['NRG Radio', 'Milele FM'] and names(got['more']) == ['Mulembe FM', 'Kass FM']
    assert names(radio.search('milele')) == ['Milele FM']
    assert [r['name'] for r in radio.regions('KE')] == ['Nairobi', 'Kakamega', 'Eldoret']
    with pytest.raises(radio.RadioError):
        radio.popular('TZ')  # nothing of its own to show: offline, as before
    # Not kept: as soon as Radio Browser answers, its stations are there.
    use(monkeypatch, lambda url, params: FakeReply(200, KE_TOP))
    assert names(radio.popular('KE'))[:3] == ['Citizen', 'Classic', 'NRG Radio']


# ---------------------------------------------------------------------------
# Stations someone added themselves ("my-")
# ---------------------------------------------------------------------------

LINK = 'https://stream.example/live.mp3'


def test_an_added_station_is_known_by_its_link_alone(monkeypatch):
    sent = []
    monkeypatch.setattr(radio, 'ask', lambda path, params=None: sent.append(path))
    sid = radio.mine_id(LINK)
    assert sid == radio.mine_id(f'  {LINK} ') and sid.startswith('my-') and len(sid) == 23
    assert not radio._UUID.match(sid) and not sid.startswith(radio.EXTRA_PREFIX)
    station = radio.mine(sid, LINK, '  Kiss   Mix ')
    assert station['name'] == 'Kiss Mix' and station['urls'] == [LINK] and station['hls'] is False
    assert radio.mine(sid, LINK)['name'] == 'stream.example'  # no name given: its server's
    assert radio.mine(sid, 'https://stream.example/other.mp3') is None  # the id is not that link's
    assert radio.mine('my-' + '0' * 20, LINK) is None
    local = 'http://192.168.1.4:8000/live'
    assert radio.mine(radio.mine_id(local), local) is None  # on this network: never
    assert radio.mine(radio.mine_id('file:///etc/passwd'), 'file:///etc/passwd') is None
    assert radio.known(sid) is None  # never asked of Radio Browser
    assert radio.click(sid) is False and sent == []  # nor told it was played


def test_an_added_station_plays_through_the_relay_by_its_link(monkeypatch):
    opened = []
    monkeypatch.setattr(radio_stream, 'open_station', lambda station, n=0: opened.append(station) or ('audio/mpeg', iter([b'x'])))
    monkeypatch.setattr(radio_stream, 'use_folder', lambda folder: None)
    sid = radio.mine_id(LINK)
    reply = asyncio.run(radio_routes.radio_stream_endpoint(sid, 0, LINK))
    assert reply.media_type == 'audio/mpeg' and opened[0]['urls'] == [LINK]
    with pytest.raises(HTTPException) as wrong:
        asyncio.run(radio_routes.radio_stream_endpoint(sid, 0, 'https://elsewhere.example/x.mp3'))
    assert wrong.value.status_code == 404
    with pytest.raises(HTTPException) as missing:
        asyncio.run(radio_routes.radio_stream_endpoint(sid, 0, ''))
    assert missing.value.status_code == 404


def test_an_added_station_gets_a_picture_drawn_from_its_name(monkeypatch, tmp_path):
    monkeypatch.setattr(radio_routes.state, 'data_dir', str(tmp_path))
    sid = radio.mine_id(LINK)
    reply = asyncio.run(radio_routes.radio_logo_endpoint(sid, 0, LINK, 'Kiss Mix'))
    assert reply.media_type == 'image/svg+xml' and b'>KM<' in reply.body
    assert 'immutable' in reply.headers['cache-control']  # its name is in its address: a new name, a new picture
    png = asyncio.run(radio_routes.radio_logo_endpoint(sid, 1, LINK, 'Kiss Mix'))
    assert png.media_type == 'image/png'


def test_a_link_that_does_not_play_is_said_plainly(monkeypatch):
    def nope(link):
        raise radio_stream.StreamError('not_audio')

    monkeypatch.setattr(radio_stream, 'probe', nope)
    with pytest.raises(HTTPException) as err:
        asyncio.run(radio_routes.radio_probe_endpoint('https://kiss.example/'))
    assert err.value.status_code == 422 and err.value.detail == 'not_audio'
